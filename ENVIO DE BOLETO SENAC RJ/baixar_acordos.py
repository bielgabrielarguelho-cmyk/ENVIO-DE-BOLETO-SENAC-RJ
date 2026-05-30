import csv
import json
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

from config import DOWNLOADS, HISTORICOS_JSON, PRISMA_LOGIN, PRISMA_SENHA, PRISMA_URL, PRISMA_VARBASE


def login_prisma(page, max_tentativas: int = 5) -> bool:
    """
    Realiza login no Prisma com retry automático.

    Args:
        page: Página do Playwright
        max_tentativas: Número máximo de tentativas (padrão: 5)

    Returns:
        True se login bem-sucedido

    Raises:
        RuntimeError: Se falhar após todas as tentativas
    """
    for tentativa in range(1, max_tentativas + 1):
        alerta_texto = []

        def capturar_dialogo(dialog):
            alerta_texto.append(dialog.message)
            dialog.accept()

        page.once("dialog", capturar_dialogo)
        page.goto(PRISMA_URL)
        page.wait_for_selector("#id_sc_field_varbase")
        page.select_option("#id_sc_field_varbase", value=PRISMA_VARBASE)
        page.fill("#id_sc_field_login", PRISMA_LOGIN)
        page.fill("#id_sc_field_pswd", PRISMA_SENHA)
        page.click("#sub_form_b")

        try:
            page.wait_for_selector('#item_43, [name="sc_sai_seg"]', timeout=30000)
        except Exception:
            pass

        # Detectar alerta de erro (sessão expirada, credenciais inválidas, etc.)
        if alerta_texto:
            print(f"[AVISO] Tentativa {tentativa}/{max_tentativas}: '{alerta_texto[0]}' — repetindo login.")
            time.sleep(2)
            continue

        # Detectar usuário não autorizado
        if page.query_selector('[name="sc_sai_seg"]'):
            print(f"[AVISO] Tentativa {tentativa}/{max_tentativas}: Usuário não autorizado — repetindo login.")
            page.click('[name="sc_sai_seg"]')
            time.sleep(2)
            continue

        print(f"[OK] Login realizado (tentativa {tentativa}).")
        return True

    raise RuntimeError(f"Login não autorizado após {max_tentativas} tentativas.")


def ir_carteira(page):
    """
    Navega para o menu Consulta > Carteira.
    """
    # Aguardar o menu estar disponível após o login
    page.wait_for_selector("#css3menu1", state="visible", timeout=30000)

    # Hover no menu Consulta e clicar em Carteira
    page.hover("a.menu__link:has-text('Consulta')")
    page.wait_for_timeout(500)
    page.click("#item_26")

    # Aguardar o iframe carregar
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)

    print("[OK] Navegado para Carteira.")


def obter_frame_carteira(page):
    """
    Obtém o frame da Carteira.
    """
    frame = page.frame(name="Menu00_item_26_iframe")
    if not frame:
        # Tentar buscar por URL
        for f in page.frames:
            if "gcarteira" in (f.url or ""):
                frame = f
                break
    if not frame:
        raise RuntimeError("Frame da Carteira não encontrado")
    return frame


def filtrar_carteira(page, frame):
    """
    Aplica filtros para fila 901 - ACORDOS e credor SENACR.
    """
    # Aguardar o painel de filtros carregar (div_refin_search ou links de filtro)
    frame.wait_for_selector("#div_refin_search, .scGridRefinedSearchCampoFont", state="visible", timeout=30000)
    frame.wait_for_timeout(2000)

    # Filtrar pela fila 901 - ACORDOS (clicando no link)
    print("[INFO] Buscando link da fila 901...")
    link_fila = frame.locator("a.scGridRefinedSearchCampoFont:has-text('901 - ACORDOS')")
    if link_fila.count() > 0:
        print("[INFO] Clicando no link da fila 901...")
        link_fila.first.click()
    else:
        # Fallback via JavaScript
        print("[INFO] Link não encontrado, usando JavaScript...")
        frame.evaluate("""
            nm_proc_int_search('link', 'nn', 'Fila / Agente', 'cob_codi',
                               '901##@@901 - ACORDOS', 'cob_codi', '', 'N');
        """)

    # Aguardar a página recarregar
    page.wait_for_timeout(4000)
    print("[OK] Filtro fila 901 aplicado.")

    # Atualizar referência do frame após reload
    frame = obter_frame_carteira(page)
    frame.wait_for_timeout(2000)

    # Filtrar pelo credor SENACR RJ (via JavaScript direto)
    print("[INFO] Clicando no credor SENACR RJ via JavaScript...")
    frame.evaluate("""
        nm_proc_int_search('link', 'tx', 'Credor', 'dis_clie',
                           'SENACR##@@SENACR - SERVICO NACIONAL DE APRENDIZAGEM COMERCIAL-SENACRJ',
                           'dis_clie', '', 'N');
    """)

    # Aguardar a página recarregar
    page.wait_for_timeout(4000)
    print("[OK] Filtro credor SENACR aplicado.")


def exportar_csv_carteira(page, frame):
    """
    Exporta os dados da Carteira em CSV.

    Args:
        page: Página principal
        frame: Frame da Carteira

    Returns:
        Caminho do arquivo baixado ou None se falhar
    """
    print("[INFO] Iniciando exportação CSV...")

    # Clicar no botão Exportação
    btn_exportacao = frame.locator("span.btn-label:has-text('Exportação')")
    if btn_exportacao.count() > 0:
        btn_exportacao.first.click()
        page.wait_for_timeout(1000)
    else:
        # Tentar pelo ID do grupo de botões
        frame.click("#sc_btgp_btn_group_1_top, [id*='exporta']")
        page.wait_for_timeout(1000)

    print("[INFO] Menu exportação aberto.")

    # Clicar em CSV
    link_csv = frame.locator("a:has-text('CSV')")
    if link_csv.count() > 0:
        link_csv.first.click()
    else:
        # Tentar via JavaScript
        frame.evaluate("""
            Array.from(document.querySelectorAll('a')).forEach(a => {
                if (a.textContent.trim() === 'CSV') a.click();
            });
        """)

    print("[INFO] Exportação CSV iniciada, aguardando download...")
    page.wait_for_timeout(5000)

    # Aguardar e baixar o arquivo
    return baixar_csv_exportado(page)


def baixar_csv_exportado(page, timeout: int = 60):
    """
    Aguarda e baixa o arquivo CSV exportado.

    Args:
        page: Página principal
        timeout: Tempo máximo de espera em segundos

    Returns:
        Caminho do arquivo baixado ou None se falhar
    """
    import time as t
    tempo_inicio = t.time()

    while (t.time() - tempo_inicio) < timeout:
        # Procurar botão de download em todos os frames
        for f in page.frames:
            try:
                # Verificar se há botão de download
                btn_download = f.locator("#idBtnDown")
                if btn_download.count() > 0 and btn_download.is_visible():
                    print("[INFO] Botão de download encontrado.")

                    # Capturar o download
                    with page.expect_download(timeout=60000) as download_info:
                        f.evaluate("document.Fdown.submit()")

                    download = download_info.value
                    nome_arquivo = download.suggested_filename or "acordos_senacr.csv"
                    caminho = DOWNLOADS / nome_arquivo
                    download.save_as(caminho)
                    print(f"[OK] Arquivo salvo em: {caminho}")
                    return caminho

                # Verificar se há formulário Fdown
                if f.locator("form[name='Fdown']").count() > 0:
                    print("[INFO] Formulário de download encontrado.")

                    with page.expect_download(timeout=60000) as download_info:
                        f.evaluate("document.Fdown.submit()")

                    download = download_info.value
                    nome_arquivo = download.suggested_filename or "acordos_senacr.csv"
                    caminho = DOWNLOADS / nome_arquivo
                    download.save_as(caminho)
                    print(f"[OK] Arquivo salvo em: {caminho}")
                    return caminho

            except Exception:
                continue

        page.wait_for_timeout(1000)

    print("[ERRO] Timeout aguardando download.")
    return None


def csv_para_json(caminho_csv: Path) -> Path:
    """
    Converte o arquivo CSV exportado para JSON e salva em historicos.json.

    Args:
        caminho_csv: Caminho do arquivo CSV

    Returns:
        Caminho do arquivo JSON gerado
    """
    acordos = []

    # Tentar UTF-8 primeiro, depois latin-1
    for encoding in ["utf-8", "latin-1"]:
        try:
            with open(caminho_csv, "r", encoding=encoding) as f:
                # Detectar delimitador (CSV do Prisma usa ; ou ,)
                primeira_linha = f.readline()
                delimitador = ";" if ";" in primeira_linha else ","
                f.seek(0)
                reader = csv.DictReader(f, delimiter=delimitador)
                for linha in reader:
                    acordos.append(dict(linha))
            break
        except UnicodeDecodeError:
            continue

    # Salvar em HISTORICOS_JSON
    with open(HISTORICOS_JSON, "w", encoding="utf-8") as f:
        json.dump(acordos, f, ensure_ascii=False, indent=2)

    print(f"[OK] {len(acordos)} acordos salvos em historicos.json.")
    print(f"[INFO] Arquivo: {HISTORICOS_JSON}")

    return HISTORICOS_JSON


def executar_fluxo(page) -> bool:
    """
    Executa o fluxo completo de coleta de acordos via exportação CSV.

    Args:
        page: Página do Playwright já logada

    Returns:
        True se executou com sucesso
    """
    page.wait_for_load_state("networkidle")

    # 1. Navegar para Carteira
    ir_carteira(page)

    # 2. Obter frame e aplicar filtros
    frame = obter_frame_carteira(page)
    filtrar_carteira(page, frame)

    # 3. Atualizar referência do frame após filtros
    frame = obter_frame_carteira(page)
    frame.wait_for_timeout(2000)

    # 4. Exportar CSV com todos os acordos
    arquivo_csv = exportar_csv_carteira(page, frame)

    if arquivo_csv:
        # 5. Converter CSV para JSON e salvar em historicos.json
        arquivo_json = csv_para_json(arquivo_csv)
        print(f"\n[SUCESSO] Acordos exportados e salvos em historicos.json.")
        return True
    else:
        print("\n[ERRO] Falha ao exportar acordos.")
        return False


def executar_com_reconexao(max_tentativas: int = 3):
    """
    Executa o fluxo completo com reconexão automática em caso de erro de sessão.

    Args:
        max_tentativas: Número máximo de tentativas de reconexão (padrão: 3)
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        for tentativa in range(1, max_tentativas + 1):
            try:
                login_prisma(page)
                print("[OK] Login efetuado com sucesso.")

                executar_fluxo(page)
                print("\n[SUCESSO] Coleta de acordos concluída.")
                break

            except Exception as e:
                print(f"\n[ERRO] Tentativa {tentativa}/{max_tentativas} falhou: {e}")

                if tentativa < max_tentativas:
                    print("[INFO] Tentando reconectar em 5 segundos...")
                    time.sleep(5)

                    # Fechar contexto atual e criar novo para reconexão limpa
                    try:
                        context.close()
                    except Exception:
                        pass

                    context = browser.new_context(accept_downloads=True)
                    page = context.new_page()
                else:
                    print(f"[FALHA] Não foi possível completar após {max_tentativas} tentativas.")
                    raise

        input("\nPressione Enter para fechar o navegador...")
        browser.close()


if __name__ == "__main__":
    executar_com_reconexao()
