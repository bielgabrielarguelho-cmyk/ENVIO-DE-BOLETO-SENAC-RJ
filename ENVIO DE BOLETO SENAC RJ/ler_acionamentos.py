import json
import re

import pandas as pd

from config import HISTORICOS_JSON, NOME_EMAIL_XLSX
from utils import encontrar_grelacd, extrair_email


def extrair_email_historico(historico: str) -> str:
    """Extrai email do campo histórico (padrão: ENVIAR PELO WHATS/E-MAIL: ...)."""
    texto = str(historico)
    # Tenta extrair após "ENVIAR PELO WHATS/E-MAIL:" ou "E-mail:"
    match = re.search(r"(?:ENVIAR PELO WHATS/E-MAIL|E-mail)[:\s]+(.+?)(?:<BR>|$)", texto, re.IGNORECASE)
    if match:
        valor = match.group(1).strip()
        # Extrai o email do valor encontrado
        email = extrair_email(valor)
        if email:
            return email
    # Fallback: busca qualquer email no histórico
    return extrair_email(texto) or ""


def extrair_vencimento(historico: str) -> str:
    """Extrai data de vencimento do histórico (padrão: VENCIMENTO: DD/MM/YYYY)."""
    texto = str(historico)
    match = re.search(r"VENCIMENTO[:\s]+(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    if match:
        return match.group(1)
    # Alternativa: "Data de Vencimento:"
    match = re.search(r"Data de Vencimento[:\s]+(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    if match:
        return match.group(1)
    return ""


def salvar_historicos(df: pd.DataFrame, col_historico: str) -> list[dict]:
    """Salva os históricos de todas as linhas em um arquivo JSON e retorna a lista."""
    registros = []
    for _, row in df.iterrows():
        historico = row.get(col_historico, "")
        registros.append({
            "nome": row.get("Nome", ""),
            "cpf": row.get("CPF / CNPJ", ""),
            "data": row.get("Data", ""),
            "email": extrair_email_historico(historico),
            "vencimento": extrair_vencimento(historico),
            "historico": historico,
        })

    with open(HISTORICOS_JSON, "w", encoding="utf-8") as f:
        json.dump(registros, f, ensure_ascii=False, indent=2)

    print(f"Históricos salvos: {HISTORICOS_JSON} ({len(registros)} registros)")
    return registros


if __name__ == "__main__":
    caminho = encontrar_grelacd()
    print(f"Lendo: {caminho.name}")

    df = pd.read_csv(
        caminho,
        sep=";",
        encoding="utf-8",
        on_bad_lines="warn",
    )

    col_historico = next(c for c in df.columns if "ist" in c)  # Historico
    print(f"Coluna Historico: {col_historico!r}")

    # Salvar históricos em JSON para uso futuro
    registros = salvar_historicos(df, col_historico)

    # Gerar Excel com Nome e Email extraído do histórico
    resultado = pd.DataFrame({
        "Nome": [r["nome"] for r in registros],
        "Email": [r["email"] for r in registros],
    })

    resultado.to_excel(NOME_EMAIL_XLSX, index=False)
    print(f"Excel gerado: {NOME_EMAIL_XLSX}")
    print(resultado.to_string(index=False))
