import json
import re

from playwright.sync_api import sync_playwright

from config import HISTORICOS_JSON, PRISMA_RA_AGENTE, PRISMA_RA_BASE, PRISMA_RA_SENHA, PRISMA_RA_URL

PROCESSADOS_JSON = HISTORICOS_JSON.parent / "processados.json"
from prisma_utils import aguardar_e_clicar, aguardar_e_digitar, aguardar_e_preencher, aguardar_e_selecionar


def carregar_historicos() -> list[dict]:
    """Carrega os registros do arquivo historicos.json."""
    with open(HISTORICOS_JSON, "r", encoding="utf-8") as f:
        return json.load(f)


def salvar_historicos(historicos: list[dict]):
    """Salva os registros no arquivo historicos.json."""
    with open(HISTORICOS_JSON, "w", encoding="utf-8") as f:
        json.dump(historicos, f, ensure_ascii=False, indent=2)


def carregar_processados() -> list[dict]:
    """Carrega os registros já processados do arquivo processados.json."""
    try:
        with open(PROCESSADOS_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def salvar_processados(processados: list[dict]):
    """Salva os registros processados no arquivo processados.json."""
    with open(PROCESSADOS_JSON, "w", encoding="utf-8") as f:
        json.dump(processados, f, ensure_ascii=False, indent=2)


def mover_para_processados(historicos: list[dict], indice: int, processados: list[dict]):
    """Move um cliente de historicos para processados."""
    cliente = historicos.pop(indice)
    processados.append(cliente)
    salvar_historicos(historicos)
    salvar_processados(processados)


def login_prisma_ra(page):
    """Efetua login no Prisma RA."""
    page.goto(PRISMA_RA_URL)
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(1000)

    # Preencher login - usar digitar para campo numérico (mais confiável)
    aguardar_e_digitar(page, "#CobCodi", PRISMA_RA_AGENTE)
    page.wait_for_timeout(300)
    aguardar_e_digitar(page, "input[name='CobSenh']", PRISMA_RA_SENHA)
    page.wait_for_timeout(300)
    aguardar_e_selecionar(page, "#BasCobr", PRISMA_RA_BASE)
    page.wait_for_timeout(300)
    aguardar_e_clicar(page, "button[onclick='enviar();']")

    # Aguardar carregamento do home.php dentro do iframe
    page.wait_for_timeout(3000)


def pesquisar_cpf(page, cpf: str):
    """Pesquisa um CPF no campo de busca."""
    aguardar_e_preencher(page, "#VarCaps", cpf)
    aguardar_e_clicar(page, "button:has(span:text('CONSULTAR'))")


def selecionar_cliente(page, nome: str):
    """
    Clica no nome do cliente para abrir os dados.
    Usa os primeiros 20 caracteres do nome para evitar problemas com nomes truncados.
    """
    # Usar apenas os primeiros 20 caracteres para evitar problemas com nomes truncados
    nome_busca = nome[:20] if len(nome) > 20 else nome
    print(f"  (Debug) Buscando cliente com nome parcial: '{nome_busca}'")
    aguardar_e_clicar(page, f"td:has-text('{nome_busca}')")


def abrir_debitos(page):
    """Clica no botão Débitos para abrir a tela de débitos do cliente."""
    aguardar_e_clicar(page, "button:has-text('Débitos')")


def abrir_historico(page):
    """Clica no botão Histórico para abrir a tela de acionamentos do cliente."""
    aguardar_e_clicar(page, "button:has-text('Histórico')")


def voltar_tela_consulta(page):
    """Clica no link PRISMA para voltar à tela de consulta de CPF."""
    aguardar_e_clicar(page, "a:has(h1:text('PRISMA'))")


def extrair_endereco(page) -> dict | None:
    """
    Extrai o primeiro endereço da tabela em listaendere.php.

    Returns:
        Dicionário com rua, bairro, cep, cidade, estado ou None se não houver endereço.
    """
    from prisma_utils import encontrar_frame

    try:
        # Procurar o frame que contém a tabela de endereços
        frame = encontrar_frame(page, "div.tabela tbody tr", timeout=15000)

        # Localizar a primeira linha de dados da tabela (tbody tr)
        linha = frame.locator("div.tabela tbody tr").first
        linha.wait_for(state="visible", timeout=10000)

        colunas = linha.locator("td").all()
        if len(colunas) >= 5:
            return {
                "rua": colunas[0].inner_text().strip(),
                "bairro": colunas[1].inner_text().strip(),
                "cep": colunas[2].inner_text().strip().replace("-", ""),
                "cidade": colunas[3].inner_text().strip(),
                "estado": colunas[4].inner_text().strip(),
            }
    except Exception as e:
        print(f"  (Debug) Erro ao extrair endereço: {e}")

    return None


def extrair_numero_cliente(page) -> str | None:
    """
    Extrai o número do cliente (código) exibido na tela de dados.
    Este número será usado como 'Seu Número' no TotalBank.

    Returns:
        Número do cliente como string ou None se não encontrado.
    """
    from prisma_utils import encontrar_frame

    try:
        # Procurar em todos os frames pelo elemento h3.info
        # O número do cliente fica após o h3.titulo "CLIENTE"
        frame = encontrar_frame(page, "h3.titulo", timeout=15000)

        # Localizar o h3.info que vem logo após h3.titulo "CLIENTE"
        # Estrutura: div.col > h3.titulo "CLIENTE" > h3.info "6165506"
        numero_elemento = frame.locator("h3.info").first
        numero_elemento.wait_for(state="visible", timeout=10000)

        # Ler o texto do elemento (funciona mesmo se não for selecionável)
        numero = numero_elemento.inner_text().strip()
        return numero
    except Exception as e:
        print(f"  (Debug) Erro ao extrair número: {e}")
        return None


def abrir_gerenciar_enderecos(page):
    """Abre a tela de gerenciamento de endereços (listaendere.php)."""
    from prisma_utils import encontrar_frame

    # Procurar o frame que contém h3.info com ondblclick (campo NOME do cliente)
    frame = encontrar_frame(page, "h3.info[ondblclick]", timeout=30000)

    # Duplo clique no campo NOME - é o SEGUNDO h3.info[ondblclick] (índice 1)
    # Índice 0 = número do cliente, índice 1 = NOME, índice 2 = vazio
    campo_nome = frame.locator("h3.info[ondblclick]").nth(1)
    campo_nome.wait_for(state="visible", timeout=30000)
    campo_nome.dblclick()
    page.wait_for_timeout(2000)

    # Após o duplo clique, o frame navega para inf-dados.php - precisa buscar novamente
    frame = encontrar_frame(page, "button:has(span:text('Gerenciar Endereços'))", timeout=30000)

    # Clicar em "Gerenciar Endereços"
    btn_gerenciar = frame.locator("button:has(span:text('Gerenciar Endereços'))")
    btn_gerenciar.wait_for(state="visible", timeout=30000)
    btn_gerenciar.click()
    page.wait_for_timeout(2000)


def identificar_tipo_acordo(cliente: dict) -> str:
    """
    Identifica se o acordo é à vista ou parcelado.

    Args:
        cliente: Dicionário com dados do cliente (histórico)

    Returns:
        "VISTA" ou "PARCELADO"

    Critérios:
    - Se histórico contém múltiplos CRE/Contratos separados por vírgula = PARCELADO
    - Se campo 'numero_parcelas' > 1 = PARCELADO
    - Se contém palavra "parcela" no histórico = PARCELADO
    - Caso contrário = VISTA
    """
    historico = cliente.get("historico", "")
    numero_parcelas = cliente.get("numero_parcelas", 1)

    # Verificar campo numero_parcelas explícito
    if numero_parcelas and int(numero_parcelas) > 1:
        return "PARCELADO"

    # Normalizar quebras de linha
    texto = historico.replace("<BR>", "\n").replace("<br>", "\n")

    # Verificar se há múltiplos títulos/contratos no histórico
    # Exemplo: "CRE/Contrato: 181I475692, 181I475694, 181I475695"
    match_titulos = re.search(r"(?:TÍTULO|CRE/Contrato):\s*(.+?)(?:\n|$)", texto, re.IGNORECASE)
    if match_titulos:
        titulos_str = match_titulos.group(1).strip()
        # Se contém vírgula, é lista de parcelas
        if "," in titulos_str:
            return "PARCELADO"

    # Verificar palavras-chave de parcelamento
    palavras_parcelamento = ["parcela", "parcelado", "parcelamento"]
    if any(palavra in texto.lower() for palavra in palavras_parcelamento):
        return "PARCELADO"

    return "VISTA"


def verificar_debitos_nov(page) -> tuple[list[dict], list[dict]]:
    """
    Lê a tabela de débitos e retorna:
    - Lista com débitos que têm TC = 'NOV'
    - Lista com débitos que têm outros TC (CONT, etc.) para aviso
    """
    from prisma_utils import encontrar_frame

    frame = encontrar_frame(page, "#minhaTabela", timeout=30000)

    debitos_nov = []
    outros_tc = []
    linhas = frame.locator("#minhaTabela tbody tr").all()

    for linha in linhas:
        colunas = linha.locator("td").all()
        if len(colunas) >= 10:
            tc = colunas[3].inner_text().strip()  # Coluna TC (índice 3)
            dados = {
                "credor": colunas[1].inner_text().strip(),
                "titulo": colunas[4].inner_text().strip(),
                "vencimento": colunas[7].inner_text().strip(),
                "valor": colunas[8].inner_text().strip(),
                "total": colunas[9].inner_text().strip(),
                "tc": tc,
            }
            if tc == "NOV":
                debitos_nov.append(dados)
            elif tc and tc not in ("", "-"):
                outros_tc.append(dados)

    return debitos_nov, outros_tc


def extrair_historico_acordo(page) -> dict | None:
    """
    Abre a tela de Histórico, localiza a linha com AÇÃO = ACD (Acordo),
    faz hover para preencher o textarea e extrai os dados do acordo.

    Returns:
        Dicionário com os dados do acordo ou None se não encontrado.
    """
    from prisma_utils import encontrar_frame

    try:
        # Localizar o frame que contém a tabela de acionamentos
        frame = encontrar_frame(page, "div.tabela tbody tr", timeout=30000)

        # Procurar a linha com AÇÃO = ACD (coluna 3, índice 2)
        linhas = frame.locator("div.tabela tbody tr").all()
        linha_acd = None

        for linha in linhas:
            colunas = linha.locator("td").all()
            if len(colunas) >= 3:
                acao = colunas[2].inner_text().strip()
                if acao == "ACD":
                    linha_acd = linha
                    break

        if not linha_acd:
            print("  (Debug) Nenhuma linha com AÇÃO = ACD encontrada")
            return None

        # Fazer hover na linha para preencher o textarea
        linha_acd.hover()
        page.wait_for_timeout(1000)

        # Ler o conteúdo do textarea #ResHist
        textarea = frame.locator("#ResHist")
        textarea.wait_for(state="visible", timeout=10000)
        conteudo = textarea.input_value()

        if not conteudo:
            print("  (Debug) Textarea vazio após hover")
            return None

        # Parsear o conteúdo do histórico
        return parsear_historico_acordo(conteudo)

    except Exception as e:
        print(f"  (Debug) Erro ao extrair histórico do acordo: {e}")
        return None


def parsear_historico_acordo(texto: str) -> dict:
    """
    Parseia o texto do histórico de acordo e extrai os campos relevantes.

    Formato esperado:
    2026-05-14 07:56:29
    NOME: GABRIEL MAX LEBLON MACHADO DA CRUZ
    CPF: 184.597.917-69
    TÍTULO: 160I523733
    VALOR TOTAL ATUALIZADO: R$ 319,84
    DESCONTO: SEM DESCONTO
    VALOR PROPOSTO:R$ 319,84
    VENCIMENTO: 21/05/2026
    ENVIAR PELO WHATS/E-MAIL: Gabriellebloncruz@gmail.com
    OBS: ...

    Returns:
        Dicionário com os dados extraídos.
    """
    # Normalizar quebras de linha
    texto = texto.replace("\\n", "\n")

    dados = {
        "historico_raw": texto,
    }

    # Extrair campos usando regex
    padroes = {
        "nome_acordo": r"NOME:\s*(.+?)(?:\n|$)",
        "cpf_acordo": r"CPF:\s*(.+?)(?:\n|$)",
        "titulo": r"T[ÍI]TULO:\s*(.+?)(?:\n|$)",
        "valor_total_atualizado": r"VALOR TOTAL ATUALIZADO:\s*(.+?)(?:\n|$)",
        "desconto": r"DESCONTO:\s*(.+?)(?:\n|$)",
        "valor_proposto": r"VALOR PROPOSTO:\s*(.+?)(?:\n|$)",
        "vencimento_acordo": r"VENCIMENTO:\s*(.+?)(?:\n|$)",
        "email_whats": r"ENVIAR PELO WHATS/E-MAIL:\s*(.+?)(?:\n|$)",
        "obs": r"OBS:\s*(.+?)(?:\n|$)",
    }

    for campo, padrao in padroes.items():
        match = re.search(padrao, texto, re.IGNORECASE)
        if match:
            dados[campo] = match.group(1).strip()

    # Extrair data/hora do acordo (primeira linha)
    match_data = re.match(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", texto)
    if match_data:
        dados["data_hora_acordo"] = match_data.group(1)

    return dados


def processar_cliente(page, historicos: list[dict], indice: int) -> bool:
    """
    Processa um cliente: pesquisa CPF, extrai endereço, abre Histórico para ler ACD,
    depois abre Débitos para verificar NOV.
    Retorna True se processou com sucesso, False se houve erro.
    """
    cliente = historicos[indice]
    # Suportar ambos os formatos de JSON (antigo e novo)
    cpf = cliente.get("CPF / CNPJ", cliente.get("cpf", ""))
    nome = cliente.get("Nome", cliente.get("nome", ""))
    codigo_cliente = cliente.get("Cód", "")

    print(f"\n{'='*60}")
    print(f"[{indice + 1}/{len(historicos)}] Processando: {nome}")
    print(f"CPF: {cpf}")
    print("="*60)

    try:
        # Pesquisar CPF
        print("Pesquisando CPF...")
        pesquisar_cpf(page, cpf)
        page.wait_for_timeout(3000)

        # Selecionar cliente
        print("Selecionando cliente...")
        selecionar_cliente(page, nome)
        page.wait_for_timeout(3000)

        # Usar código do cliente que já vem no JSON, ou extrair do Prisma se não existir
        if codigo_cliente:
            print(f"Código do cliente (do JSON): {codigo_cliente}")
            historicos[indice]["numero_cliente"] = codigo_cliente
        else:
            print("Extraindo número do cliente...")
            numero_cliente = extrair_numero_cliente(page)
            if numero_cliente:
                print(f"Número do cliente: {numero_cliente}")
                historicos[indice]["numero_cliente"] = numero_cliente
            else:
                print("Número do cliente não encontrado.")
                historicos[indice]["numero_cliente"] = None

        # Extrair endereço do cliente
        print("Extraindo endereço...")
        abrir_gerenciar_enderecos(page)
        endereco = extrair_endereco(page)

        if endereco:
            print(f"Endereço encontrado: {endereco['rua']}, {endereco['bairro']} - {endereco['cidade']}/{endereco['estado']} - CEP: {endereco['cep']}")
            historicos[indice]["endereco"] = endereco
        else:
            print("Nenhum endereço encontrado.")
            historicos[indice]["endereco"] = None

        # Voltar à tela principal do cliente para abrir Histórico
        print("Voltando à tela do cliente...")
        voltar_tela_consulta(page)
        page.wait_for_timeout(3000)

        # Pesquisar e selecionar novamente para acessar Histórico
        pesquisar_cpf(page, cpf)
        page.wait_for_timeout(3000)
        selecionar_cliente(page, nome)
        page.wait_for_timeout(3000)

        # Abrir Histórico
        print("Abrindo Histórico...")
        abrir_historico(page)
        page.wait_for_timeout(3000)

        # Extrair dados do acordo (linha ACD)
        print("Extraindo dados do acordo (ACD)...")
        dados_acordo = extrair_historico_acordo(page)

        if dados_acordo:
            print(f"Acordo encontrado:")
            print(f"  - Título: {dados_acordo.get('titulo', 'N/A')}")
            print(f"  - Valor Proposto: {dados_acordo.get('valor_proposto', 'N/A')}")
            print(f"  - Vencimento: {dados_acordo.get('vencimento_acordo', 'N/A')}")
            print(f"  - Email/WhatsApp: {dados_acordo.get('email_whats', 'N/A')}")
            historicos[indice]["acordo"] = dados_acordo
        else:
            print("Nenhum acordo (ACD) encontrado no histórico.")
            historicos[indice]["acordo"] = None

        # Voltar à tela do cliente para abrir Débitos
        print("Voltando à tela do cliente...")
        voltar_tela_consulta(page)
        page.wait_for_timeout(3000)

        # Pesquisar e selecionar novamente para acessar Débitos
        pesquisar_cpf(page, cpf)
        page.wait_for_timeout(3000)
        selecionar_cliente(page, nome)
        page.wait_for_timeout(3000)

        # Abrir débitos
        print("Abrindo Débitos...")
        abrir_debitos(page)
        page.wait_for_timeout(3000)

        # Verificar débitos NOV
        print("Verificando débitos NOV...")
        debitos_nov, outros_tc = verificar_debitos_nov(page)

        if debitos_nov:
            print(f"Encontrado(s) {len(debitos_nov)} débito(s) NOV:")
            for d in debitos_nov:
                print(f"  - {d['titulo']} | Venc: {d['vencimento']} | Valor: {d['valor']}")
            historicos[indice]["novacao"] = debitos_nov
        else:
            print("Nenhum débito NOV encontrado.")
            historicos[indice]["novacao"] = []

        # Avisar sobre outros tipos de TC
        if outros_tc:
            print(f"\n⚠️  ATENÇÃO: Encontrado(s) {len(outros_tc)} débito(s) com outro TC:")
            for d in outros_tc:
                print(f"  - [{d['tc']}] {d['titulo']} | Venc: {d['vencimento']} | Valor: {d['valor']}")
            historicos[indice]["outros_tc"] = outros_tc

        # Identificar tipo de acordo (VISTA ou PARCELADO)
        tipo_acordo = identificar_tipo_acordo(historicos[indice])
        historicos[indice]["tipo_acordo"] = tipo_acordo
        print(f"Tipo de acordo identificado: {tipo_acordo}")

        # Salvar após cada cliente
        salvar_historicos(historicos)
        print("Dados salvos.")

        # Voltar à tela de consulta para próximo cliente
        print("Voltando à tela de consulta...")
        voltar_tela_consulta(page)
        page.wait_for_timeout(5000)  # Aguardar carregamento do iframe

        return True

    except Exception as e:
        print(f"ERRO ao processar cliente: {e}")
        historicos[indice]["acordo"] = None
        historicos[indice]["novacao"] = []
        historicos[indice]["erro"] = str(e)
        # Tentar voltar à tela de consulta para recuperar
        try:
            voltar_tela_consulta(page)
            page.wait_for_timeout(3000)
        except Exception:
            pass
        salvar_historicos(historicos)
        return False


if __name__ == "__main__":
    print("="*60)
    print("INICIANDO AUTOMAÇÃO PRISMA RA")
    print("="*60)

    # Carregar históricos pendentes e já processados ANTES de abrir o navegador
    historicos = carregar_historicos()
    processados_lista = carregar_processados()
    total = len(historicos)
    print(f"Arquivo historicos.json carregado: {total} cliente(s)")
    print(f"Arquivo processados.json carregado: {len(processados_lista)} cliente(s)")

    if total == 0:
        print("\n⚠️  Nenhum cliente pendente para processar em historicos.json")
        print("Verifique se o arquivo historicos.json foi preenchido corretamente.")
        input("\nPressione Enter para sair...")
        exit()

    print(f"\nClientes a processar:")
    for i, c in enumerate(historicos[:5]):  # Mostrar os 5 primeiros
        nome = c.get("Nome", c.get("nome", "SEM NOME"))
        cpf = c.get("CPF / CNPJ", c.get("cpf", "SEM CPF"))
        print(f"  {i+1}. {nome} | CPF: {cpf}")
    if total > 5:
        print(f"  ... e mais {total - 5} cliente(s)")

    print("\nAbrindo navegador...")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        print("Navegador aberto com sucesso.")

        contador_sucesso = 0
        contador_erros = 0
        sem_acordo = []  # Lista de clientes sem acordo (ACD)
        sem_novacao = []  # Lista de clientes sem débitos NOV

        # Login apenas uma vez no início
        print("\nEfetuando login no Prisma RA...")
        try:
            login_prisma_ra(page)
            print("✓ Login no Prisma RA efetuado com sucesso.")
        except Exception as e:
            print(f"✗ ERRO no login: {e}")
            input("\nPressione Enter para fechar o navegador...")
            browser.close()
            exit()

        page.wait_for_timeout(4000)

        # Processar sempre o índice 0 (primeiro da lista)
        # pois clientes com sucesso são removidos
        while historicos:
            # Processar cliente (sempre índice 0)
            cliente_atual = historicos[0]
            nome_cliente = cliente_atual.get("Nome", cliente_atual.get("nome", ""))
            cpf_cliente = cliente_atual.get("CPF / CNPJ", cliente_atual.get("cpf", ""))

            if processar_cliente(page, historicos, 0):
                # Verificar se tem acordo
                if not historicos[0].get("acordo"):
                    sem_acordo.append({
                        "nome": nome_cliente,
                        "cpf": cpf_cliente,
                    })

                # Verificar se tem novação
                if not historicos[0].get("novacao"):
                    sem_novacao.append({
                        "nome": nome_cliente,
                        "cpf": cpf_cliente,
                    })

                # Mover para processados (remove do historicos)
                mover_para_processados(historicos, 0, processados_lista)
                contador_sucesso += 1
                print(f"✓ Cliente movido para processados.json")
            else:
                # Erro: manter no historicos mas pular para próximo
                contador_erros += 1
                sem_acordo.append({
                    "nome": nome_cliente,
                    "cpf": cpf_cliente,
                    "erro": True,
                })
                # Remove da lista para não travar no mesmo cliente
                historicos.pop(0)
                salvar_historicos(historicos)

        # Resumo final
        print(f"\n{'='*60}")
        print("PROCESSAMENTO CONCLUÍDO")
        print(f"Total: {total} | Sucesso: {contador_sucesso} | Erros: {contador_erros}")
        print(f"Total em processados.json: {len(processados_lista)}")
        print("="*60)

        # Listar clientes sem acordo para ajuste
        if sem_acordo:
            print(f"\n{'='*60}")
            print("CLIENTES SEM ACORDO (ACD) NO HISTÓRICO")
            print("="*60)
            for c in sem_acordo:
                status = " [ERRO]" if c.get("erro") else ""
                print(f"  - {c['nome']} | CPF: {c['cpf']}{status}")
            print(f"\nTotal sem acordo: {len(sem_acordo)}")

        # Listar clientes sem novação para ajuste
        if sem_novacao:
            print(f"\n{'='*60}")
            print("CLIENTES SEM NOVAÇÃO (NOV) NOS DÉBITOS")
            print("="*60)
            for c in sem_novacao:
                print(f"  - {c['nome']} | CPF: {c['cpf']}")
            print(f"\nTotal sem novação: {len(sem_novacao)}")

        input("\nPressione Enter para fechar o navegador...")
        browser.close()
