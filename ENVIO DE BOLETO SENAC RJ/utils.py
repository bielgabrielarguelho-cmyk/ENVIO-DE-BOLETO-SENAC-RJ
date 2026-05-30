import re
import unicodedata
from pathlib import Path

import pandas as pd

from config import DOWNLOADS


def encontrar_grelacd() -> Path:
    """Retorna o arquivo grelacd mais recente em Downloads."""
    candidatos = sorted(
        DOWNLOADS.glob("grelacd*"),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    if not candidatos:
        raise FileNotFoundError("Arquivo grelacd nao encontrado em Downloads.")
    return candidatos[0]


def ler_grelacd() -> pd.DataFrame:
    """Le o arquivo grelacd mais recente e retorna um DataFrame."""
    return pd.read_csv(encontrar_grelacd(), sep=None, engine="python", encoding="utf-8")


def normalizar(texto: str) -> str:
    return unicodedata.normalize("NFD", texto).encode("ascii", "ignore").decode().lower()


def extrair_email(valor: str) -> str | None:
    match = re.search(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", valor)
    return match.group(0) if match else None
