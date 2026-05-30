import json
import re

from playwright.sync_api import sync_playwright

from config import (
    BOLETOS_PDF,
    HISTORICOS_JSON,
    TOTALBANK_EMPRESA,
    TOTALBANK_SENHA,
    TOTALBANK_URL,
    TOTALBANK_USUARIO,
)

# Arquivo de clientes processados pelo Prisma RA (com numero_cliente e endereco)
PROCESSADOS_JSON = HISTORICOS_JSON.parent / "processados.json"


def carregar_processados() -> list[dict]:
    """Carrega os registros do arquivo processados.json (clientes já processados no Prisma RA)."""
    try:
        with open(PROCESSADOS_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def identificar_tipo_acordo(cliente: dict) -> str:
    """
    Identifica se o acordo é à vista ou parcelado.

    Args:
        cliente: Dicionário com dados do cliente (do processados.json)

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


def extrair_dados_historico(historico: str) -> dict:
    """
    Extrai título, valor proposto e vencimento do campo historico (ACORDO À VISTA).

    Suporta dois formatos:
    - Formato 1: "TÍTULO: 310I1022638<BR>VALOR PROPOSTO:R$ 258,19<BR>VENCIMENTO: 20/05/2026"
    - Formato 2: "CRE/Contrato: 181I475692<BR>Valor Proposto: R$ 2.442,34<BR>Data de Vencimento: 21/05/2026"

    Returns:
        Dicionário com 'titulo', 'valor', 'vencimento'
    """
    resultado = {
        "titulo": "",
        "valor": "",
        "vencimento": "",
    }

    if not historico:
        return resultado

    # Normalizar quebras de linha
    texto = historico.replace("<BR>", "\n").replace("<br>", "\n")

    # Extrair TÍTULO (formato 1) ou CRE/Contrato (formato 2)
    # Formato 1: TÍTULO: 310I1022638
    # Formato 2: CRE/Contrato: 181I475692 (pegar apenas o primeiro se houver múltiplos)
    match_titulo = re.search(r"(?:TÍTULO|CRE/Contrato):\s*(.+?)(?:\n|$)", texto, re.IGNORECASE)
    if match_titulo:
        titulo_str = match_titulo.group(1).strip()
        # Se tiver vírgula, pegar apenas o primeiro
        if "," in titulo_str:
            titulo_str = titulo_str.split(",")[0].strip()
        resultado["titulo"] = titulo_str

    # Extrair VALOR PROPOSTO
    # Formato 1: VALOR PROPOSTO:R$ 258,19
    # Formato 2: Valor Proposto: R$ 2.442,34
    match_valor = re.search(r"Valor Proposto:\s*R?\$?\s*([\d.,]+)", texto, re.IGNORECASE)
    if match_valor:
        # Limpar valor: remover pontos de milhar e manter vírgula decimal
        valor = match_valor.group(1).strip()
        # Se tem ponto E vírgula, o ponto é milhar (ex: 2.442,34 -> 2442,34)
        if "." in valor and "," in valor:
            valor = valor.replace(".", "")
        resultado["valor"] = valor

    # Extrair VENCIMENTO
    # Formato 1: VENCIMENTO: 20/05/2026
    # Formato 2: Data de Vencimento: 21/05/2026
    match_venc = re.search(r"(?:VENCIMENTO|Data de Vencimento):\s*(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    if match_venc:
        resultado["vencimento"] = match_venc.group(1).strip()

    return resultado


def extrair_dados_parcelado(historico: str) -> list[dict]:
    """
    Extrai dados de ACORDO PARCELADO do campo historico.

    Formato esperado:
    "CRE/Contrato: 181I475692, 181I475694, 181I475695<BR>Valor Proposto: R$ 2.442,34<BR>Data de Vencimento: 21/05/2026"

    Returns:
        Lista de dicionários, um para cada parcela:
        [
            {"titulo": "181I475692", "valor": "814,78", "vencimento": "21/05/2026"},
            {"titulo": "181I475694", "valor": "814,78", "vencimento": "21/06/2026"},
            ...
        ]
    """
    parcelas = []

    if not historico:
        return parcelas

    # Normalizar quebras de linha
    texto = historico.replace("<BR>", "\n").replace("<br>", "\n")

    # Extrair lista de títulos/CREs
    match_titulos = re.search(r"(?:TÍTULO|CRE/Contrato):\s*(.+?)(?:\n|$)", texto, re.IGNORECASE)
    if not match_titulos:
        return parcelas

    titulos_str = match_titulos.group(1).strip()
    lista_titulos = [t.strip() for t in titulos_str.split(",")]

    # Extrair valor total
    match_valor_total = re.search(r"Valor Proposto:\s*R?\$?\s*([\d.,]+)", texto, re.IGNORECASE)
    valor_total = "0"
    if match_valor_total:
        valor_total = match_valor_total.group(1).strip()
        if "." in valor_total and "," in valor_total:
            valor_total = valor_total.replace(".", "")

    # Calcular valor de cada parcela (dividir igualmente)
    num_parcelas = len(lista_titulos)
    if num_parcelas > 0:
        # Converter para float, dividir, converter de volta para string
        valor_total_float = float(valor_total.replace(",", "."))
        valor_parcela_float = valor_total_float / num_parcelas
        valor_parcela = f"{valor_parcela_float:.2f}".replace(".", ",")
    else:
        valor_parcela = valor_total

    # Extrair vencimento da primeira parcela
    match_venc = re.search(r"(?:VENCIMENTO|Data de Vencimento):\s*(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    vencimento_base = match_venc.group(1).strip() if match_venc else ""

    # Criar lista de parcelas
    # TODO: Calcular vencimentos subsequentes (assumindo mensal +30 dias)
    for i, titulo in enumerate(lista_titulos):
        parcela = {
            "titulo": titulo,
            "valor": valor_parcela,
            "vencimento": vencimento_base,  # Por enquanto, usar o mesmo vencimento
            "numero_parcela": i + 1,
        }
        parcelas.append(parcela)

    return parcelas


def login_totalbank(page):
    """Efetua login no TotalBank."""
    page.goto(TOTALBANK_URL)
    page.wait_for_load_state("domcontentloaded")

    # Aguardar carregamento da página de login
    page.wait_for_timeout(3000)

    # Preencher campos de login
    page.fill("#conta", TOTALBANK_EMPRESA)
    page.fill("#usuario", TOTALBANK_USUARIO)
    page.fill("#senha", TOTALBANK_SENHA)

    # Clicar no botão de login
    page.click("button[type='submit'], input[type='submit']")

    # Aguardar redirecionamento após login
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(3000)


def abrir_cadastro_pagadores(page):
    """Navega para Cobrança → Cadastros → Pagadores."""
    # Hover no menu Cobrança para abrir o submenu (texto exato)
    menu_cobranca = page.get_by_role("menuitem", name="Cobrança", exact=True)
    menu_cobranca.hover()
    page.wait_for_timeout(800)

    # Hover no submenu Cadastros para abrir o sub-submenu
    submenu_cadastros = page.locator("ul[aria-label='Cobrança'] span.ui-menuitem-text:text('Cadastros')")
    submenu_cadastros.hover()
    page.wait_for_timeout(800)

    # Clicar em Pagadores (dentro de Cadastros) - primeiro item com texto exato
    pagadores = page.locator("ul[aria-label='Cadastros'] a.ui-menuitem-link").filter(has_text="Pagadores").first
    pagadores.click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)


def clicar_novo_pagador(page):
    """Clica no botão 'Novo pagador' para abrir o formulário de cadastro."""
    page.click("#formScreen\\:btnNovoSaca")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)


def preencher_cpf_pagador(page, cpf: str) -> bool:
    """
    Preenche o CPF do pagador e verifica se já existe cadastro.

    Args:
        page: Página do Playwright
        cpf: CPF ou CNPJ do pagador

    Returns:
        True se o cliente já existe (modo edição), False se é cadastro novo
    """
    # CPF/CNPJ (obrigatório)
    page.fill("#formSacado\\:edtCpfCnpj", cpf)
    page.wait_for_timeout(500)

    # Disparar blur para validação do CPF (dispara verificação no servidor)
    page.locator("#formSacado\\:edtCpfCnpj").blur()
    page.wait_for_timeout(2000)

    # Verificar se apareceu o diálogo "CPF/CNPJ Existente"
    dialogo_existente = page.locator("#dialogInformaInicioEdicao")
    if dialogo_existente.is_visible():
        # Cliente já existe - clicar em OK para editar
        page.click("#j_idt717")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        return True

    return False


def preencher_nome_pagador(page, nome: str):
    """Preenche o nome do pagador (para cadastro novo)."""
    page.fill("#formSacado\\:edtNome", nome)


def preencher_dados_pagador(page, cpf: str, nome: str, email: str = "", telefone: str = ""):
    """
    Preenche os dados do pagador no formulário.

    Args:
        page: Página do Playwright
        cpf: CPF ou CNPJ do pagador
        nome: Nome ou Razão Social do pagador
        email: E-mail do pagador (opcional)
        telefone: Telefone celular do pagador (opcional)

    Returns:
        True se o cliente já existia, False se é cadastro novo
    """
    # Preencher CPF e verificar se já existe
    cliente_existente = preencher_cpf_pagador(page, cpf)

    if not cliente_existente:
        # Cadastro novo - preencher nome
        preencher_nome_pagador(page, nome)

    # E-mail (opcional)
    if email:
        page.fill("#formSacado\\:edtEmail", email)

    # Telefone celular (opcional)
    if telefone:
        page.fill("#formSacado\\:edtTelefone", telefone)

    return cliente_existente


def clicar_incluir_endereco(page):
    """Clica no botão 'Incluir endereço' para abrir o modal de endereço."""
    page.click("#formSacado\\:j_idt618")
    page.wait_for_timeout(1500)


def preencher_endereco(page, cep: str, endereco: str = "", bairro: str = "", cidade: str = "", estado: str = ""):
    """
    Preenche o modal de endereço do pagador.

    Se apenas o CEP for informado, clica no botão de busca para auto-preencher.
    Caso contrário, preenche os campos manualmente.

    Args:
        page: Página do Playwright
        cep: CEP do endereço (obrigatório)
        endereco: Logradouro (opcional se usar busca por CEP)
        bairro: Bairro (opcional se usar busca por CEP)
        cidade: Cidade (opcional se usar busca por CEP)
        estado: Sigla do estado, ex: "RJ" (opcional se usar busca por CEP)
    """
    # Aguardar modal carregar - esperar campo CEP estar visível
    campo_cep = page.locator("#formEndereco\\:edtCepDlg")
    campo_cep.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(500)

    # Preencher CEP - usar type() para campos com máscara (ui-inputmask)
    campo_cep.click()
    campo_cep.fill("")  # Limpar campo
    page.wait_for_timeout(200)
    campo_cep.type(cep, delay=50)  # Digitar tecla a tecla
    page.wait_for_timeout(500)

    # Clicar no botão de busca CEP para auto-preencher endereço
    btn_busca_cep = page.locator("#formEndereco\\:j_idt691")
    btn_busca_cep.wait_for(state="visible", timeout=10000)
    btn_busca_cep.click()
    page.wait_for_timeout(3000)  # Aguardar resposta da API de CEP

    # Fechar qualquer diálogo de loading/confirmação que tenha aparecido após busca de CEP
    try:
        dialogo_ok = page.locator("button.ui-confirmdialog-yes, button:has-text('OK'), .ui-dialog-buttonpane button").first
        if dialogo_ok.is_visible():
            dialogo_ok.click()
            page.wait_for_timeout(500)
    except Exception:
        pass

    # Aguardar campos serem preenchidos pela busca de CEP
    page.wait_for_timeout(1000)

    # Se dados adicionais foram fornecidos, sobrescrever os campos
    if endereco:
        page.locator("#formEndereco\\:edtEnderDlg").fill(endereco)
        page.wait_for_timeout(300)

    if bairro:
        page.locator("#formEndereco\\:edtBairDlg").fill(bairro)
        page.wait_for_timeout(300)

    if cidade:
        page.locator("#formEndereco\\:edtCidade").fill(cidade)
        page.wait_for_timeout(300)

    if estado:
        page.locator("#formEndereco\\:edtEstado").select_option(value=estado)
        page.wait_for_timeout(300)


def confirmar_endereco(page):
    """Clica no botão 'Confirmar' para salvar o endereço."""
    btn_confirmar = page.locator("#formEndereco\\:btnSalvaEndereco")
    btn_confirmar.wait_for(state="visible", timeout=10000)
    btn_confirmar.click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(3000)  # Aguardar processamento do endereço


def cancelar_endereco(page):
    """Clica no botão 'Cancelar' para fechar o modal sem salvar."""
    page.click("#formEndereco\\:btnCancelSalvaEndereco")
    page.wait_for_timeout(1000)


def salvar_pagador(page):
    """Clica no botão 'Salvar e sair' para salvar o pagador."""
    page.click("#formSacado\\:btnConfirmarSairExit")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)


# ══════════════════════════════════════════════════════════════════════════════
# INCLUSÃO DE TÍTULOS
# ══════════════════════════════════════════════════════════════════════════════


def abrir_inclusao_titulos(page):
    """Navega para Cobrança → Inclusão de títulos."""
    # Aguardar página estabilizar após operação anterior
    page.wait_for_timeout(1000)

    # Hover no menu Cobrança para abrir o submenu
    menu_cobranca = page.get_by_role("menuitem", name="Cobrança", exact=True)
    menu_cobranca.wait_for(state="visible", timeout=10000)
    menu_cobranca.hover()
    page.wait_for_timeout(1000)

    # Aguardar submenu aparecer e clicar em "Inclusão de títulos"
    inclusao_titulos = page.locator("ul[aria-label='Cobrança'] a.ui-menuitem-link").filter(has_text="Inclusão de títulos").first
    inclusao_titulos.wait_for(state="visible", timeout=15000)
    inclusao_titulos.click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)


def buscar_pagador_titulo(page, cpf: str):
    """
    Abre o diálogo de busca de pagador e pesquisa pelo CPF.

    Args:
        page: Página do Playwright
        cpf: CPF do pagador a buscar
    """
    # Clicar no botão Buscar
    btn_buscar = page.locator("#formDadosTitulo\\:btnBuscarSacado")
    btn_buscar.wait_for(state="visible", timeout=10000)
    btn_buscar.click()
    page.wait_for_timeout(1500)

    # Aguardar diálogo de busca abrir
    campo_busca = page.locator("#sacadosFrm\\:sacadoDt\\:globalFilter")
    campo_busca.wait_for(state="visible", timeout=10000)
    page.wait_for_timeout(500)

    # Preencher CPF no campo de busca global
    campo_busca.fill(cpf)
    page.wait_for_timeout(500)

    # Clicar no botão de pesquisar (lupa)
    btn_pesquisar = page.locator("#sacadosFrm\\:sacadoDt\\:j_idt805")
    btn_pesquisar.click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)


def selecionar_pagador_resultado(page):
    """Seleciona o primeiro pagador da lista de resultados e confirma."""
    # Aguardar tabela de resultados carregar (pode estar hidden se não houver resultados)
    page.wait_for_timeout(2000)  # Aguardar AJAX completar

    tabela_resultados = page.locator("#sacadosFrm\\:sacadoDt_data")

    # Verificar se a tabela está visível (tem resultados) ou hidden (sem resultados)
    try:
        tabela_resultados.wait_for(state="visible", timeout=5000)
    except Exception:
        # Tabela não visível = nenhum resultado encontrado
        # Verificar se há mensagem de "nenhum registro"
        msg_vazia = page.locator("td.ui-datatable-empty-message, .ui-datatable-empty-message")
        if msg_vazia.count() > 0:
            texto_msg = msg_vazia.first.text_content()
            raise Exception(f"Nenhum pagador encontrado: {texto_msg}")
        raise Exception("Nenhum pagador encontrado na busca. O CPF pode não estar cadastrado no TotalBank.")

    page.wait_for_timeout(1000)

    # Verificar se há resultados na tabela - tentar múltiplos seletores
    # PrimeFaces pode usar diferentes classes dependendo da versão
    seletores_linha = [
        "#sacadosFrm\\:sacadoDt_data tr.ui-datatable-selectable",
        "#sacadosFrm\\:sacadoDt_data tr.ui-widget-content",
        "#sacadosFrm\\:sacadoDt_data tr[data-ri]",  # data-ri = row index
        "#sacadosFrm\\:sacadoDt_data tr",
    ]

    linhas = None
    quantidade = 0
    for seletor in seletores_linha:
        linhas = page.locator(seletor)
        quantidade = linhas.count()
        if quantidade > 0:
            print(f"   Seletor usado: {seletor}")
            break

    if quantidade == 0:
        # Verificar se há mensagem de "nenhum registro"
        print("⚠️ Nenhum pagador encontrado na busca")
        raise Exception("Nenhum pagador encontrado na busca. Verifique se o CPF está cadastrado.")

    print(f"   Encontrado(s) {quantidade} pagador(es) na busca")

    # Clicar na primeira linha da tabela de resultados
    primeira_linha = linhas.first
    primeira_linha.click()
    page.wait_for_timeout(500)

    # Clicar no botão Selecionar — dispara AJAX que atualiza formDadosTitulo:pnlIndividualOuGrupo
    btn_selecionar = page.locator("#sacadosFrm\\:j_idt814")
    btn_selecionar.click()

    # Aguardar diálogo fechar
    dialogo_busca = page.locator("#sacadoDlg")
    try:
        dialogo_busca.wait_for(state="hidden", timeout=10000)
    except Exception:
        pass

    # Aguardar requisição AJAX completar (networkidle detecta fim do PrimeFaces.ab)
    page.wait_for_load_state("networkidle", timeout=20000)

    # CRÍTICO: Aguardar dados do pagador efetivamente aparecerem no DOM
    # Procurar por texto que não seja apenas "-" ou vazio
    # A tabela #formDadosTitulo:dadosPagador contém as células com CPF/Nome/Endereço
    # Verificar se alguma célula tem texto diferente de "-"
    import time
    tempo_inicio = time.time()
    timeout_dados = 15  # segundos
    dados_carregados = False

    while (time.time() - tempo_inicio) < timeout_dados:
        try:
            # Procurar células da tabela de dados do pagador
            celulas = page.locator("#formDadosTitulo\\:dadosPagador td").all()

            # Verificar se alguma célula tem texto não-vazio e diferente de "-"
            for celula in celulas:
                texto = celula.inner_text().strip()
                if texto and texto != "-":
                    dados_carregados = True
                    print(f"✅ Dados do pagador detectados: {texto}")
                    break

            if dados_carregados:
                break

        except Exception:
            pass

        page.wait_for_timeout(500)

    if not dados_carregados:
        raise Exception("Dados do pagador não foram carregados após seleção")

    page.wait_for_timeout(1000)
    print("✅ Pagador selecionado com sucesso")


def confirmar_cliente_dialogo(page, cpf: str):
    """
    Após selecionar o pagador, o sistema abre o diálogo 'Pagador' (#dlgCadastSacado)
    perguntando quem é o cliente. Preenche o CPF e confirma.

    Args:
        page: Página do Playwright
        cpf: CPF do pagador
    """
    # Aguardar diálogo "Pagador" abrir
    dialogo_pagador = page.locator("#dlgCadastSacado")
    try:
        dialogo_pagador.wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(1000)
    except Exception:
        print("⚠️ Diálogo 'Pagador' não apareceu - pode já ter sido confirmado")
        return

    print("📋 Diálogo 'Pagador' aberto - preenchendo CPF...")

    # Preencher CPF no campo formSacado:cpfCnp
    campo_cpf = page.locator("#formSacado\\:cpfCnp")
    campo_cpf.wait_for(state="visible", timeout=10000)
    campo_cpf.fill(cpf)
    page.wait_for_timeout(500)

    # Disparar blur para validação (verifica se CPF já existe)
    campo_cpf.blur()
    page.wait_for_timeout(2000)

    # Verificar se apareceu diálogo "CPF/CNPJ Existente"
    dialogo_existente = page.locator("#dialogInformaInicioEdicao")
    if dialogo_existente.is_visible(timeout=3000):
        print("✅ CPF já existe - clicando em OK para carregar dados")
        btn_ok = page.locator("#j_idt817")
        btn_ok.click()
        page.wait_for_load_state("networkidle", timeout=15000)
        page.wait_for_timeout(1500)

    # Clicar em "Confirmar" para fechar o diálogo e confirmar o cliente
    btn_confirmar = page.locator("#formSacado\\:btnCommit")
    btn_confirmar.wait_for(state="visible", timeout=10000)
    btn_confirmar.click()
    page.wait_for_load_state("networkidle", timeout=15000)
    page.wait_for_timeout(2000)

    print("✅ Cliente confirmado no diálogo")


def preencher_dados_titulo(page, seu_numero: str, vencimento: str, valor: str, dias: int = 30, enviar_automaticamente: bool = True):
    """
    Preenche os dados do título (boleto).

    Args:
        page: Página do Playwright
        seu_numero: Número de identificação do título
        vencimento: Data de vencimento no formato DD/MM/AAAA
        valor: Valor do título (ex: "150,00" ou "1500,00")
        dias: Dias para devolução após vencimento (padrão: 30)
        enviar_automaticamente: Se True, marca a opção "Enviar título automaticamente" (padrão: True)
    """
    # Aguardar campos estarem visíveis
    campo_seu_numero = page.locator("#formDadosTitulo\\:edtSeuNumeroInput")
    campo_seu_numero.wait_for(state="visible", timeout=10000)
    page.wait_for_timeout(500)

    # Preencher Seu Número
    campo_seu_numero.fill(seu_numero)
    page.wait_for_timeout(300)
    print(f"   Seu Número: {seu_numero}")

    # Preencher Vencimento (campo com máscara - usar type)
    campo_vencimento = page.locator("#formDadosTitulo\\:calVencimento_input")
    campo_vencimento.click()
    campo_vencimento.fill("")  # Limpar
    page.wait_for_timeout(200)
    campo_vencimento.type(vencimento, delay=50)  # Digitar com delay
    page.wait_for_timeout(500)
    print(f"   Vencimento: {vencimento}")

    # Preencher Valor - campo ui-inputnumber do PrimeFaces
    # Precisa clicar, limpar, digitar tecla a tecla e disparar eventos
    campo_valor = page.locator("#formDadosTitulo\\:edtValorNominal_input")
    campo_valor.click()
    page.wait_for_timeout(200)

    # Limpar campo usando Ctrl+A e Delete
    campo_valor.press("Control+a")
    page.wait_for_timeout(100)
    campo_valor.press("Delete")
    page.wait_for_timeout(200)

    # Digitar valor tecla a tecla (componente ui-inputnumber requer isso)
    campo_valor.type(valor, delay=50)
    page.wait_for_timeout(500)
    print(f"   Valor: R$ {valor}")

    # Disparar blur para atualizar cálculos e validar
    campo_valor.blur()
    page.wait_for_timeout(1000)

    # Verificar se o valor foi preenchido corretamente
    valor_preenchido = campo_valor.input_value()
    if not valor_preenchido or valor_preenchido == "":
        print(f"   AVISO: Campo valor pode não ter sido preenchido. Tentando via JavaScript...")
        # Fallback: preencher via JavaScript
        page.evaluate(f"""
            const input = document.querySelector('#formDadosTitulo\\\\:edtValorNominal_input');
            const hidden = document.querySelector('#formDadosTitulo\\\\:edtValorNominal_hinput');
            if (input) {{
                input.value = '{valor}';
                input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                input.dispatchEvent(new Event('change', {{ bubbles: true }}));
            }}
            if (hidden) {{
                // Converter valor para formato numérico (trocar vírgula por ponto)
                hidden.value = '{valor.replace(",", ".")}';
            }}
        """)
        page.wait_for_timeout(500)
        campo_valor.blur()
        page.wait_for_timeout(500)

    # Rolar até a seção de instruções (onde estão os campos "Dias" e "Enviar automaticamente")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(500)

    # Preencher campo "Dias" - identificado no HTML como edtNDiasBaixaDevolucao_input
    campo_dias = page.locator("#formDadosTitulo\\:edtNDiasBaixaDevolucao_input")
    campo_dias.wait_for(state="visible", timeout=5000)
    campo_dias.fill(str(dias))
    page.wait_for_timeout(300)
    print(f"Campo 'Dias' (devolução) ajustado para: {dias}")

    # Marcar checkbox "Enviar título automaticamente" - identificado no HTML como selEnvio
    if enviar_automaticamente:
        checkbox_input = page.locator("#formDadosTitulo\\:selEnvio_input")

        # Verificar se já está marcado
        try:
            is_checked = checkbox_input.is_checked()
        except Exception:
            is_checked = False

        if not is_checked:
            # Clicar no elemento visual (div.ui-chkbox-box) em vez do input hidden
            checkbox_visual = page.locator("#formDadosTitulo\\:selEnvio div.ui-chkbox-box")
            checkbox_visual.click()
            page.wait_for_timeout(500)
            print("Checkbox 'Enviar título automaticamente' marcada.")
        else:
            print("Checkbox 'Enviar título automaticamente' já estava marcada.")


def confirmar_titulo(page):
    """Clica no botão 'Salvar' para salvar o título."""
    # Botões disponíveis no formulário:
    # - #formDadosTitulo:btnConfirmarFicar → "Salvar"
    # - #formDadosTitulo:btnConfirmarFicarImprimir → "Salvar e imprimir"
    btn_salvar = page.locator("#formDadosTitulo\\:btnConfirmarFicar")

    if not btn_salvar.is_visible(timeout=5000):
        raise Exception("Botão 'Salvar' não encontrado na página")

    btn_salvar.click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2000)
    print("Título salvo com sucesso.")


def salvar_e_imprimir_boleto(page, pasta_destino: str):
    """
    Clica em 'Salvar e imprimir' e salva o PDF na pasta especificada.

    Args:
        page: Página do Playwright
        pasta_destino: Caminho da pasta onde salvar o PDF (ex: "S:\\LIBERADO\\0- BOLETO SENAC RIO")
    """
    from pathlib import Path

    # Botão "Salvar e imprimir" - ID correto do HTML
    btn_salvar_imprimir = page.locator("#formDadosTitulo\\:btnConfirmarFicarImprimir")

    if not btn_salvar_imprimir.is_visible(timeout=5000):
        raise Exception("Botão 'Salvar e imprimir' não encontrado")

    # Configurar pasta de downloads antes de clicar
    # O Playwright captura downloads automaticamente
    with page.expect_download(timeout=60000) as download_info:
        btn_salvar_imprimir.click()
        page.wait_for_timeout(2000)

    download = download_info.value
    nome_arquivo = download.suggested_filename or f"boleto_{int(page.evaluate('Date.now()'))}.pdf"

    # Salvar na pasta especificada
    destino = Path(pasta_destino) / nome_arquivo
    download.save_as(destino)

    print(f"✅ Boleto salvo em: {destino}")
    return destino


# ══════════════════════════════════════════════════════════════════════════════
# ORQUESTRAÇÃO — FLUXO INTEGRADO VISTA/PARCELADO
# ══════════════════════════════════════════════════════════════════════════════


def processar_boleto_vista(page, cliente: dict):
    """
    Processa um único boleto à vista para o cliente.

    Args:
        page: Página do Playwright
        cliente: Dicionário com dados do cliente e acordo

    Returns:
        True se processado com sucesso, False caso contrário
    """
    try:
        # Extrair dados do acordo à vista
        dados = extrair_dados_historico(cliente.get("historico", ""))

        if not dados or not dados.get("titulo"):
            print(f"❌ Cliente {cliente.get('nome', 'N/A')}: dados insuficientes para gerar boleto à vista")
            return False

        print(f"\n📄 Processando boleto À VISTA para {cliente.get('nome', 'N/A')}")
        print(f"   Título: {dados['titulo']} | Vencimento: {dados['vencimento']} | Valor: R$ {dados['valor']}")

        # 1. Cadastrar/atualizar pagador
        abrir_cadastro_pagadores(page)
        clicar_novo_pagador(page)

        cpf = cliente.get("cpf", "")
        nome = cliente.get("nome", "")
        email = cliente.get("email", "")

        cliente_existente = preencher_dados_pagador(page, cpf, nome, email)

        # Se for cadastro novo, incluir endereço com CEP fixo
        if not cliente_existente:
            clicar_incluir_endereco(page)
            preencher_endereco(page, "27510-100")
            confirmar_endereco(page)

        salvar_pagador(page)
        print(f"✅ Pagador {'atualizado' if cliente_existente else 'cadastrado'}")

        # 2. Incluir título
        abrir_inclusao_titulos(page)
        buscar_pagador_titulo(page, cpf)
        selecionar_pagador_resultado(page)
        confirmar_cliente_dialogo(page, cpf)

        preencher_dados_titulo(
            page,
            seu_numero=dados["titulo"],
            vencimento=dados["vencimento"],
            valor=dados["valor"],
            dias=30,
            enviar_automaticamente=True
        )

        # 3. Salvar e imprimir boleto (baixa PDF na pasta BOLETOS_PDF)
        caminho_pdf = salvar_e_imprimir_boleto(page, str(BOLETOS_PDF))
        print(f"✅ Título {dados['titulo']} salvo e impresso: {caminho_pdf}")

        return True

    except Exception as e:
        print(f"❌ Erro ao processar boleto à vista para {cliente.get('nome', 'N/A')}: {e}")
        return False


def selecionar_modo_carne(page):
    """
    Seleciona o modo 'Inclusão de Carnê' no dropdown de modo de inclusão.

    Args:
        page: Página do Playwright
    """
    # Aguardar dropdown estar visível
    dropdown_modo = page.locator("#formFiltro\\:selecionaModo_input")
    dropdown_modo.wait_for(state="visible", timeout=10000)
    page.wait_for_timeout(500)

    # Selecionar "Inclusão de Carnê" (value="CARNE")
    dropdown_modo.select_option(value="CARNE")
    page.wait_for_timeout(1500)  # Aguardar formulário recarregar com campos de carnê
    print("✅ Modo 'Inclusão de Carnê' selecionado")


def preencher_dados_carne(page, primeiro_vencimento: str, num_parcelas: int, valor_parcela: str, dias: int = 30, enviar_automaticamente: bool = True):
    """
    Preenche os dados do carnê (acordo parcelado).

    IMPORTANTE: O campo "Valor parcela" refere-se ao valor da 2ª parcela em diante.
    A 1ª parcela (entrada) deve ser ajustada posteriormente via "Editar parcelas".

    Args:
        page: Página do Playwright
        primeiro_vencimento: Data do primeiro vencimento no formato DD/MM/AAAA
        num_parcelas: Número total de parcelas do carnê (incluindo entrada)
        valor_parcela: Valor da 2ª parcela em diante (ex: "814,78").
                       A 1ª parcela será ajustada em editar_parcelas_individuais()
        dias: Dias para devolução após vencimento (padrão: 30)
        enviar_automaticamente: Se True, marca a opção "Enviar título automaticamente" (padrão: True)
    """
    # Aguardar campos do carnê estarem visíveis
    campo_primeiro_venc = page.locator("#formDadosTitulo\\:edtDiaVencimento_input")
    campo_primeiro_venc.wait_for(state="visible", timeout=10000)
    page.wait_for_timeout(500)

    # Preencher Primeiro Vencimento (campo com máscara - usar type)
    campo_primeiro_venc.click()
    campo_primeiro_venc.fill("")  # Limpar
    page.wait_for_timeout(200)
    campo_primeiro_venc.type(primeiro_vencimento, delay=50)
    page.wait_for_timeout(300)
    print(f"   Primeiro vencimento: {primeiro_vencimento}")

    # Preencher Número de Parcelas (campo ui-inputnumber)
    campo_parcelas = page.locator("#formDadosTitulo\\:edtParcelas_input")
    campo_parcelas.click()
    page.wait_for_timeout(200)
    campo_parcelas.press("Control+a")
    page.wait_for_timeout(100)
    campo_parcelas.press("Delete")
    page.wait_for_timeout(200)
    campo_parcelas.type(str(num_parcelas), delay=50)
    page.wait_for_timeout(300)
    print(f"   Número de parcelas: {num_parcelas}")

    # Preencher Valor da 2ª Parcela em diante - campo ui-inputnumber do PrimeFaces
    campo_valor = page.locator("#formDadosTitulo\\:edtValorNominal_input")
    campo_valor.click()
    page.wait_for_timeout(200)

    # Limpar campo usando Ctrl+A e Delete
    campo_valor.press("Control+a")
    page.wait_for_timeout(100)
    campo_valor.press("Delete")
    page.wait_for_timeout(200)

    # Digitar valor tecla a tecla (componente ui-inputnumber requer isso)
    campo_valor.type(valor_parcela, delay=50)
    page.wait_for_timeout(500)
    print(f"   Valor da parcela: R$ {valor_parcela}")

    # Disparar blur para atualizar cálculos e validar
    campo_valor.blur()
    page.wait_for_timeout(1000)

    # Verificar se o valor foi preenchido corretamente
    valor_preenchido = campo_valor.input_value()
    if not valor_preenchido or valor_preenchido == "":
        print(f"   AVISO: Campo valor pode não ter sido preenchido. Tentando via JavaScript...")
        # Fallback: preencher via JavaScript
        page.evaluate(f"""
            const input = document.querySelector('#formDadosTitulo\\\\:edtValorNominal_input');
            const hidden = document.querySelector('#formDadosTitulo\\\\:edtValorNominal_hinput');
            if (input) {{
                input.value = '{valor_parcela}';
                input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                input.dispatchEvent(new Event('change', {{ bubbles: true }}));
            }}
            if (hidden) {{
                // Converter valor para formato numérico (trocar vírgula por ponto)
                hidden.value = '{valor_parcela.replace(",", ".")}';
            }}
        """)
        page.wait_for_timeout(500)
        campo_valor.blur()
        page.wait_for_timeout(500)

    # Rolar até a seção de instruções
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(500)

    # Preencher campo "Dias" - mesmo seletor usado no modo individual
    try:
        campo_dias = page.locator("#formDadosTitulo\\:edtNDiasBaixaDevolucao_input")
        campo_dias.wait_for(state="visible", timeout=5000)
        campo_dias.click()
        page.wait_for_timeout(200)
        campo_dias.press("Control+a")
        page.wait_for_timeout(100)
        campo_dias.press("Delete")
        page.wait_for_timeout(200)
        campo_dias.type(str(dias), delay=50)
        page.wait_for_timeout(300)
        print(f"   Dias para devolução: {dias}")
    except Exception:
        print("   ⚠️ Campo 'Dias' não encontrado (pode não existir no modo carnê)")

    # Marcar checkbox "Enviar título automaticamente"
    if enviar_automaticamente:
        try:
            checkbox_input = page.locator("#formDadosTitulo\\:selEnvio_input")

            # Verificar se já está marcado
            try:
                is_checked = checkbox_input.is_checked()
            except Exception:
                is_checked = False

            if not is_checked:
                checkbox_visual = page.locator("#formDadosTitulo\\:selEnvio div.ui-chkbox-box")
                checkbox_visual.click()
                page.wait_for_timeout(500)
                print("   ✅ Checkbox 'Enviar título automaticamente' marcada")
            else:
                print("   ℹ️ Checkbox 'Enviar título automaticamente' já estava marcada")
        except Exception:
            print("   ⚠️ Checkbox 'Enviar automaticamente' não encontrado (pode não existir no modo carnê)")


def editar_parcelas_individuais(page, lista_titulos: list[str], lista_valores: list[str] = None):
    """
    Clica no botão 'Editar parcelas' e ajusta os valores individuais de cada parcela.

    IMPORTANTE: Esta tela NÃO permite preencher "Seu Número" por parcela.
    Apenas permite ajustar VALOR e VENCIMENTO de cada parcela individualmente.
    O "Seu Número" será gerado automaticamente pelo sistema ou preenchido no formulário principal.

    Args:
        page: Página do Playwright
        lista_titulos: Lista de títulos/CREs (não utilizado - mantido para compatibilidade)
        lista_valores: Lista de valores para cada parcela (ex: ["500,00", "100,00", "100,00"])
                      Se não fornecido, apenas exibe os valores atuais
    """
    try:
        # Verificar se o botão Editar Parcelas está visível e habilitado
        btn_editar = page.locator("#formDadosTitulo\\:btnEditarParc")

        if not btn_editar.is_visible(timeout=2000):
            print("   ℹ️ Botão 'Editar parcelas' não encontrado")
            return False

        # Verificar se está desabilitado (classe ui-state-disabled)
        is_disabled = btn_editar.evaluate("el => el.classList.contains('ui-state-disabled')")

        if is_disabled:
            print("   ℹ️ Botão 'Editar parcelas' ainda desabilitado (preencher campos primeiro)")
            return False

        # Clicar no botão para abrir diálogo
        btn_editar.click()
        page.wait_for_timeout(2000)
        print("   📝 Botão 'Editar parcelas' clicado - diálogo aberto")

        # Aguardar diálogo carregar
        dialogo = page.locator("#dlgParcelaVencValor_content")
        dialogo.wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(500)

        # Verificar quantidade de parcelas
        campo_qtd = page.locator("#formEditarParcel\\:j_idt822_input")
        qtd_parcelas = int(campo_qtd.input_value())
        print(f"   Quantidade de parcelas no carnê: {qtd_parcelas}")

        # Se lista_valores foi fornecida, ajustar valores individuais
        if lista_valores and len(lista_valores) > 0:
            print(f"   Ajustando valores individuais das parcelas...")

            for idx in range(min(qtd_parcelas, len(lista_valores))):
                valor = lista_valores[idx]

                # Campo de valor da parcela (apenas a primeira linha tem input editável de número de parcela)
                # As demais têm apenas span com número fixo
                campo_valor = page.locator(f"#formEditarParcel\\:tabDados\\:{idx}\\:val_input")

                if campo_valor.is_visible(timeout=1000):
                    campo_valor.fill(valor)
                    page.wait_for_timeout(300)
                    print(f"      Parcela {idx + 1}: R$ {valor}")
                else:
                    print(f"      ⚠️ Parcela {idx + 1}: campo de valor não encontrado")

        else:
            print("   ℹ️ Nenhum valor fornecido para ajuste - mantendo valores padrão")

        # Confirmar alterações
        btn_confirmar = page.locator("#formEditarParcel\\:btnConfirma")
        btn_confirmar.wait_for(state="visible", timeout=5000)
        btn_confirmar.click()
        page.wait_for_timeout(2000)
        print("   ✅ Alterações nas parcelas confirmadas")

        return True

    except Exception as e:
        print(f"   ❌ Erro ao editar parcelas: {e}")
        # Tentar fechar diálogo em caso de erro
        try:
            btn_cancelar = page.locator("#formEditarParcel\\:j_idt829")
            if btn_cancelar.is_visible(timeout=2000):
                btn_cancelar.click()
                page.wait_for_timeout(1000)
        except Exception:
            pass
        return False


def processar_boleto_parcelado(page, cliente: dict):
    """
    Processa acordo parcelado usando o modo 'Inclusão de Carnê' do TotalBank.

    Args:
        page: Página do Playwright
        cliente: Dicionário com dados do cliente e acordo parcelado

    Returns:
        Tupla (total_processadas, total_falhas)
        - total_processadas: 1 se carnê criado com sucesso, 0 caso contrário
        - total_falhas: 1 se falhou, 0 se sucesso
    """
    try:
        # Extrair dados das parcelas
        parcelas = extrair_dados_parcelado(cliente.get("historico", ""))

        if not parcelas:
            print(f"❌ Cliente {cliente.get('nome', 'N/A')}: não foi possível extrair parcelas")
            return (0, 1)

        num_parcelas = len(parcelas)
        primeiro_vencimento = parcelas[0].get("vencimento", "")
        valor_parcela = parcelas[0].get("valor", "")
        lista_titulos = [p.get("titulo", "") for p in parcelas]

        print(f"\n📦 Processando CARNÊ de {num_parcelas} parcelas para {cliente.get('nome', 'N/A')}")
        print(f"   Primeiro vencimento: {primeiro_vencimento} | Valor/parcela: R$ {valor_parcela}")

        # 1. Cadastrar/atualizar pagador (apenas uma vez)
        abrir_cadastro_pagadores(page)
        clicar_novo_pagador(page)

        cpf = cliente.get("cpf", "")
        nome = cliente.get("nome", "")
        email = cliente.get("email", "")

        cliente_existente = preencher_dados_pagador(page, cpf, nome, email)

        # Se for cadastro novo, incluir endereço com CEP fixo
        if not cliente_existente:
            clicar_incluir_endereco(page)
            preencher_endereco(page, "27510-100")
            confirmar_endereco(page)

        salvar_pagador(page)
        print(f"✅ Pagador {'atualizado' if cliente_existente else 'cadastrado'}")

        # 2. Abrir Inclusão de Títulos
        abrir_inclusao_titulos(page)

        # 3. Selecionar modo CARNÊ
        selecionar_modo_carne(page)

        # 4. Buscar e selecionar pagador
        buscar_pagador_titulo(page, cpf)
        selecionar_pagador_resultado(page)
        confirmar_cliente_dialogo(page, cpf)

        # 5. Preencher dados básicos do carnê (SEM dias e checkbox - serão preenchidos depois)
        # Aguardar campos do carnê estarem visíveis
        campo_primeiro_venc = page.locator("#formDadosTitulo\\:edtDiaVencimento_input")
        campo_primeiro_venc.wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(500)

        # Preencher Primeiro Vencimento
        campo_primeiro_venc.fill(primeiro_vencimento)
        page.wait_for_timeout(300)
        print(f"   Primeiro vencimento: {primeiro_vencimento}")

        # Preencher Número de Parcelas
        campo_parcelas = page.locator("#formDadosTitulo\\:edtParcelas_input")
        campo_parcelas.fill(str(num_parcelas))
        page.wait_for_timeout(300)
        print(f"   Número de parcelas: {num_parcelas}")

        # Preencher Valor da 2ª Parcela em diante
        campo_valor = page.locator("#formDadosTitulo\\:edtValorNominal_input")
        campo_valor.fill(valor_parcela)
        page.wait_for_timeout(300)
        print(f"   Valor da 2ª parcela em diante: R$ {valor_parcela}")

        # Disparar blur para atualizar cálculos e habilitar botão "Editar parcelas"
        campo_valor.blur()
        page.wait_for_timeout(1500)

        # 6. Editar parcelas individuais (ajustar valor da 1ª parcela se necessário)
        # Após fechar o diálogo, volta para o formulário principal
        editar_parcelas_individuais(page, lista_titulos)

        # 7. Preencher campos finais (Dias e Enviar automaticamente) APÓS editar parcelas
        # Rolar até a seção de instruções
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(500)

        # Preencher campo "Dias"
        try:
            campo_dias = page.locator("#formDadosTitulo\\:edtNDiasBaixaDevolucao_input")
            campo_dias.wait_for(state="visible", timeout=5000)
            campo_dias.fill("30")
            page.wait_for_timeout(300)
            print(f"   Dias para devolução: 30")
        except Exception:
            print("   ⚠️ Campo 'Dias' não encontrado")

        # Marcar checkbox "Enviar título automaticamente"
        try:
            checkbox_input = page.locator("#formDadosTitulo\\:selEnvio_input")

            # Verificar se já está marcado
            try:
                is_checked = checkbox_input.is_checked()
            except Exception:
                is_checked = False

            if not is_checked:
                checkbox_visual = page.locator("#formDadosTitulo\\:selEnvio div.ui-chkbox-box")
                checkbox_visual.click()
                page.wait_for_timeout(500)
                print("   ✅ Checkbox 'Enviar título automaticamente' marcada")
            else:
                print("   ℹ️ Checkbox 'Enviar título automaticamente' já estava marcada")
        except Exception:
            print("   ⚠️ Checkbox 'Enviar automaticamente' não encontrado")

        # 8. Confirmar carnê (botão Salvar)
        confirmar_titulo(page)
        print(f"✅ Carnê de {num_parcelas} parcelas confirmado com sucesso")

        return (1, 0)  # Sucesso

    except Exception as e:
        print(f"❌ Erro ao processar carnê para {cliente.get('nome', 'N/A')}: {e}")
        return (0, 1)  # Falha


def processar_cliente(page, cliente: dict) -> dict:
    """
    Função orquestradora que identifica o tipo de acordo e roteia para o fluxo adequado.

    Args:
        page: Página do Playwright
        cliente: Dicionário com todos os dados do cliente

    Returns:
        Dicionário com resultado do processamento:
        {
            "nome": str,
            "cpf": str,
            "tipo": "VISTA" | "PARCELADO",
            "sucesso": bool,
            "detalhes": str,
            "parcelas_ok": int (apenas para parcelado),
            "parcelas_falha": int (apenas para parcelado)
        }
    """
    nome = cliente.get("nome", "N/A")
    cpf = cliente.get("cpf", "N/A")

    # 1. Identificar tipo de acordo
    tipo = identificar_tipo_acordo(cliente)
    print(f"\n{'='*80}")
    print(f"🔍 Cliente: {nome} ({cpf}) — Tipo: {tipo}")
    print(f"{'='*80}")

    resultado = {
        "nome": nome,
        "cpf": cpf,
        "tipo": tipo,
        "sucesso": False,
        "detalhes": ""
    }

    # 2. Rotear para fluxo apropriado
    if tipo == "VISTA":
        sucesso = processar_boleto_vista(page, cliente)
        resultado["sucesso"] = sucesso
        resultado["detalhes"] = "Boleto à vista processado" if sucesso else "Falha no processamento"

    elif tipo == "PARCELADO":
        parcelas_ok, parcelas_falha = processar_boleto_parcelado(page, cliente)
        resultado["sucesso"] = parcelas_ok > 0
        resultado["parcelas_ok"] = parcelas_ok
        resultado["parcelas_falha"] = parcelas_falha
        resultado["detalhes"] = f"{parcelas_ok} parcela(s) processada(s), {parcelas_falha} falha(s)"

    return resultado


def processar_lista_clientes(page, clientes: list[dict]) -> list[dict]:
    """
    Processa uma lista de clientes, identificando e processando cada um.

    Args:
        page: Página do Playwright já autenticada no TotalBank
        clientes: Lista de dicionários com dados dos clientes

    Returns:
        Lista de resultados do processamento
    """
    resultados = []

    print(f"\n🚀 Iniciando processamento de {len(clientes)} cliente(s)")
    print(f"{'='*80}\n")

    for idx, cliente in enumerate(clientes, start=1):
        print(f"\n[{idx}/{len(clientes)}] Processando cliente...")
        resultado = processar_cliente(page, cliente)
        resultados.append(resultado)

        # Aguardar entre clientes
        page.wait_for_timeout(2000)

    # Exibir resumo final
    print(f"\n\n{'='*80}")
    print("📊 RESUMO FINAL")
    print(f"{'='*80}")

    total_vista = sum(1 for r in resultados if r["tipo"] == "VISTA")
    total_parcelado = sum(1 for r in resultados if r["tipo"] == "PARCELADO")
    total_sucesso = sum(1 for r in resultados if r["sucesso"])
    total_falha = len(resultados) - total_sucesso

    print(f"Total de clientes: {len(resultados)}")
    print(f"  • À vista: {total_vista}")
    print(f"  • Parcelados: {total_parcelado}")
    print(f"  • Sucesso: {total_sucesso}")
    print(f"  • Falhas: {total_falha}")
    print(f"{'='*80}\n")

    return resultados


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        # Efetuar login
        login_totalbank(page)
        print("Login no TotalBank efetuado com sucesso.")

        # Abrir Cobrança → Cadastros → Pagadores
        abrir_cadastro_pagadores(page)
        print("Tela de Cadastro de Pagadores aberta.")

        # Carregar clientes processados pelo Prisma RA (com numero_cliente e endereco)
        clientes = carregar_processados()
        print(f"Total de clientes disponíveis em processados.json: {len(clientes)}")

        if clientes:
            # Pegar primeiro cliente para teste
            cliente = clientes[0]
            cpf = cliente.get("cpf", "")
            nome = cliente.get("nome", "")
            historico = cliente.get("historico", "")
            numero_cliente = cliente.get("numero_cliente", "")  # Extraído do Prisma RA

            # Extrair dados do campo historico
            dados_titulo = extrair_dados_historico(historico)
            print(f"\nTestando com cliente: {nome} | CPF: {cpf}")
            print(f"Número do cliente (Prisma): {numero_cliente or '(não extraído)'}")
            print(f"Dados extraídos do histórico:")
            print(f"  - Título: {dados_titulo['titulo']}")
            print(f"  - Valor: {dados_titulo['valor']}")
            print(f"  - Vencimento: {dados_titulo['vencimento']}")

            # Clicar em Novo pagador
            clicar_novo_pagador(page)
            print("Formulário de novo pagador aberto.")

            # Preencher CPF e verificar se já existe
            cliente_existente = preencher_dados_pagador(page, cpf, nome)

            if cliente_existente:
                print("Cliente já existe no TotalBank - modo edição.")
            else:
                print("Cliente novo - cadastro em andamento.")

            # Salvar pagador (sem endereço por enquanto)
            salvar_pagador(page)
            print("Pagador salvo com sucesso.")

            # Abrir Cobrança → Inclusão de títulos
            abrir_inclusao_titulos(page)
            print("Tela de Inclusão de títulos aberta.")

            # Buscar pagador pelo CPF
            buscar_pagador_titulo(page, cpf)
            print("Pagador encontrado na busca.")

            # Selecionar o pagador
            selecionar_pagador_resultado(page)
            print("Pagador selecionado.")

            # Preencher dados do título com dados extraídos do histórico
            # Usar numero_cliente (Prisma) como "Seu Número", com fallback para título do histórico
            seu_numero = numero_cliente or dados_titulo["titulo"]

            if seu_numero and dados_titulo["valor"] and dados_titulo["vencimento"]:
                preencher_dados_titulo(
                    page,
                    seu_numero=seu_numero,
                    vencimento=dados_titulo["vencimento"],
                    valor=dados_titulo["valor"],
                )
                print(f"Dados do título preenchidos:")
                print(f"  - Seu Número: {seu_numero}")
                print(f"  - Vencimento: {dados_titulo['vencimento']}")
                print(f"  - Valor: R$ {dados_titulo['valor']}")

                # Confirmar título
                confirmar_titulo(page)
                print("Título confirmado com sucesso.")
            else:
                print("AVISO: Dados incompletos - título não preenchido.")
                print(f"  Seu Número: {seu_numero or '(vazio)'}")
                print(f"  Valor: {dados_titulo['valor'] or '(vazio)'}")
                print(f"  Vencimento: {dados_titulo['vencimento'] or '(vazio)'}")
        else:
            print("Nenhum cliente em historicos.json para testar.")

        input("\nPressione Enter para fechar o navegador...")
        browser.close()
