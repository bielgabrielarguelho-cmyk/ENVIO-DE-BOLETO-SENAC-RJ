import os
from pathlib import Path

from dotenv import load_dotenv

# Carregar variáveis do .env
load_dotenv(Path(__file__).parent / ".env")

# ── Caminhos ─────────────────────────────────────────────────────────────────
DOWNLOADS = Path.home() / "Downloads"
BOLETOS_PDF = Path(r"S:\LIBERADO\0- BOLETO SENAC RIO")

_BASE = Path(__file__).parent
NOME_EMAIL_XLSX = _BASE / "nome_email.xlsx"
HISTORICOS_JSON = _BASE / "historicos.json"

# ── Prisma Web (baixar acordos) ──────────────────────────────────────────────
PRISMA_URL     = os.getenv("PRISMA_URL", "http://10.100.10.12/xprismaweb")
PRISMA_VARBASE = os.getenv("PRISMA_VARBASE", "xprismaweb")
PRISMA_LOGIN   = os.getenv("PRISMA_LOGIN", "")
PRISMA_SENHA   = os.getenv("PRISMA_SENHA", "")

# ── Prisma RA (emissão de boletos) ───────────────────────────────────────────
PRISMA_RA_URL    = os.getenv("PRISMA_RA_URL", "http://10.100.10.12/xpwra/sistema.php#B")
PRISMA_RA_AGENTE = os.getenv("PRISMA_RA_AGENTE", "")
PRISMA_RA_SENHA  = os.getenv("PRISMA_RA_SENHA", "")
PRISMA_RA_BASE   = os.getenv("PRISMA_RA_BASE", "xprismaweb")

# ── TotalBank (emissão de boletos) ───────────────────────────────────────────
TOTALBANK_URL     = os.getenv("TOTALBANK_URL", "https://portal.totalbank.com.br/totalbank/views/cobranca/incluiTitulo.xhtml")
TOTALBANK_EMPRESA = os.getenv("TOTALBANK_EMPRESA", "")
TOTALBANK_USUARIO = os.getenv("TOTALBANK_USUARIO", "")
TOTALBANK_SENHA   = os.getenv("TOTALBANK_SENHA", "")
