"""Utilitários para automação do Prisma RA."""


def obter_iframe_conteudo(page):
    """
    Obtém o iframe principal de conteúdo do Prisma RA.

    Args:
        page: Página do Playwright

    Returns:
        FrameLocator do iframe de conteúdo
    """
    return page.frame_locator("iframe.iframe-conteudo")


def encontrar_frame(page, seletor: str, timeout: int = 30000):
    """
    Procura em todos os frames da página pelo elemento com o seletor especificado.

    Args:
        page: Página do Playwright
        seletor: Seletor CSS ou texto do elemento a procurar
        timeout: Tempo máximo de espera em ms (padrão: 30000)

    Returns:
        Frame que contém o elemento

    Raises:
        Exception: Se o elemento não for encontrado em nenhum frame
    """
    import time

    tempo_inicio = time.time()
    tempo_limite = timeout / 1000  # Converter para segundos

    while (time.time() - tempo_inicio) < tempo_limite:
        # Primeiro, tentar nos frames diretamente acessíveis
        for frame in page.frames:
            try:
                if frame.locator(seletor).count() > 0:
                    return frame
            except Exception:
                continue

        # Aguardar um pouco antes de tentar novamente
        page.wait_for_timeout(500)

    raise Exception(f"Elemento '{seletor}' não encontrado em nenhum frame após {timeout}ms")


def aguardar_e_clicar(page, seletor: str, timeout: int = 30000):
    """
    Encontra o frame com o elemento e clica nele.

    Args:
        page: Página do Playwright
        seletor: Seletor CSS ou texto do elemento
        timeout: Tempo máximo de espera em ms
    """
    frame = encontrar_frame(page, seletor, timeout)
    frame.click(seletor)
    return frame


def aguardar_e_preencher(page, seletor: str, valor: str, timeout: int = 30000):
    """
    Encontra o frame com o elemento e preenche com o valor.

    Args:
        page: Página do Playwright
        seletor: Seletor CSS do campo
        valor: Valor a preencher
        timeout: Tempo máximo de espera em ms
    """
    frame = encontrar_frame(page, seletor, timeout)
    frame.fill(seletor, valor)
    return frame


def aguardar_e_selecionar(page, seletor: str, valor: str, timeout: int = 30000):
    """
    Encontra o frame com o select e seleciona o valor.

    Args:
        page: Página do Playwright
        seletor: Seletor CSS do select
        valor: Valor da option a selecionar
        timeout: Tempo máximo de espera em ms
    """
    frame = encontrar_frame(page, seletor, timeout)
    frame.select_option(seletor, value=valor)
    return frame


def aguardar_e_digitar(page, seletor: str, valor: str, timeout: int = 30000, delay: int = 50):
    """
    Encontra o frame com o elemento e digita o valor tecla a tecla.
    Mais confiável que fill() para campos type="number" ou com validação JavaScript.

    Args:
        page: Página do Playwright
        seletor: Seletor CSS do campo
        valor: Valor a digitar
        timeout: Tempo máximo de espera em ms
        delay: Delay entre teclas em ms (padrão: 50)
    """
    frame = encontrar_frame(page, seletor, timeout)
    campo = frame.locator(seletor)
    campo.wait_for(state="visible", timeout=timeout)
    campo.click()  # Focar no campo
    campo.fill("")  # Limpar campo existente
    frame.type(seletor, valor, delay=delay)
    return frame
