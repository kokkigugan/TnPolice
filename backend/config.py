"""Local-only configuration for the AI Investigation Chat & CoWork System.

Enforces strict localhost binding, offline-only local Ollama inference, and
separate system-managed storage outside any investigator-assigned evidence folder.
"""
from __future__ import annotations

import os
import platform
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Local application data root (strictly separate from any evidence folder)
APP_DATA_DIR = Path(os.getenv("TN_APP_DATA_DIR", str(BASE_DIR / "data")))
OUTPUT_DOCS_DIR = APP_DATA_DIR / "generated_documents"
TEMPLATES_DIR = APP_DATA_DIR / "templates"
OCR_EXTRACTS_DIR = APP_DATA_DIR / "ocr_extracts"
ANONYMISED_EXPORTS_DIR = APP_DATA_DIR / "anonymised_exports"
MODELS_DIR = APP_DATA_DIR / "models"
KEY_FILE_PATH = APP_DATA_DIR / ".local_master.key"

for _d in (
    APP_DATA_DIR,
    OUTPUT_DOCS_DIR,
    TEMPLATES_DIR,
    OCR_EXTRACTS_DIR,
    ANONYMISED_EXPORTS_DIR,
    MODELS_DIR,
):
    _d.mkdir(parents=True, exist_ok=True)

# Network security: NEVER bind to 0.0.0.0 (Section 16 Security)
BIND_HOST = "127.0.0.1"
BIND_PORT = int(os.getenv("TN_PORT", "8765"))

# Local PostgreSQL (FR-11.1, FR-14.1). Must point to localhost/127.0.0.1 only.
DATABASE_URL = os.getenv(
    "TN_DATABASE_URL",
    "postgresql+psycopg://postgres:tnpolice_local@127.0.0.1:5432/tnpolice_investigate",
)

# Enforce localhost-only database host (safety guardrail)
_db_host_check = DATABASE_URL.lower()
if not any(h in _db_host_check for h in ("127.0.0.1", "localhost", "::1")):
    raise RuntimeError(
        "Security violation: DATABASE_URL must point to the local computer (127.0.0.1/localhost)."
    )

# Local AI Model configuration (Ollama running locally only)
OLLAMA_BASE_URL = os.getenv("TN_OLLAMA_URL", "http://127.0.0.1:11434")
if not any(h in OLLAMA_BASE_URL.lower() for h in ("127.0.0.1", "localhost")):
    raise RuntimeError(
        "Security violation: OLLAMA_BASE_URL must point to localhost only (FR-14.2)."
    )

DEFAULT_MODEL_NAME = os.getenv("TN_MODEL_NAME", "qwen3:4b")
EMBED_MODEL_NAME = os.getenv("TN_EMBED_MODEL", "nomic-embed-text:latest")
MODEL_DISPLAY_VERSION = os.getenv("TN_MODEL_VERSION", "qwen3:4b-local-v1.0.0")
MODEL_LICENCE = "Apache-2.0 (Qwen3-4B open-weights base, run locally via Ollama)"

# Strictly forbidden cloud/remote model patterns (FR-14.2, FR-15.1)
FORBIDDEN_MODEL_SUBSTRINGS = (":cloud", "-cloud", "openai", "anthropic", "gemini", "claude")

# Application security defaults (FR-1.4)
DEFAULT_INACTIVITY_TIMEOUT_MINUTES = int(os.getenv("TN_INACTIVITY_MINUTES", "30"))
SESSION_SECRET = os.getenv("TN_SESSION_SECRET", "")
if not SESSION_SECRET:
    _sec_file = APP_DATA_DIR / ".session_secret"
    if _sec_file.exists():
        SESSION_SECRET = _sec_file.read_text(encoding="utf-8").strip()
    else:
        SESSION_SECRET = secrets.token_hex(32)
        _sec_file.write_text(SESSION_SECRET, encoding="utf-8")

# OCR defaults (FR-6.4)
DEFAULT_OCR_CONFIDENCE_THRESHOLD = float(os.getenv("TN_OCR_THRESHOLD", "70.0"))

# Correlation defaults (FR-8.3)
DEFAULT_CALL_BANK_WINDOW_MINUTES = int(os.getenv("TN_CALL_BANK_WINDOW_MIN", "60"))

# Integrity disclaimer (exact text required by FR-4.3 for REPORTS only)
REPORT_DISCLAIMER = "This document is a processed extract. Original files are preserved unaltered."

# Computer identity for audit trail (FR-13.1)
COMPUTER_NAME = platform.node() or os.environ.get("COMPUTERNAME", "LOCAL-PC")

# Supported file extensions (FR-3.1)
SUPPORTED_EXTENSIONS = {
    ".csv": "csv",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".pdf": "pdf",
    ".txt": "text",
    ".log": "text",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".tif": "image",
    ".tiff": "image",
    ".bmp": "image",
    ".webp": "image",
}

# Hardware specification baseline (FR-15.12)
MIN_HARDWARE_SPEC = {
    "cpu": "4-core x64 CPU (Intel i5 10th Gen / Ryzen 5 or equivalent)",
    "ram_gb": 16,
    "storage_gb": 20,
    "gpu": "Optional (runs fully on CPU with quantized Q4 4B local model)",
    "os": "Windows 10/11 64-bit",
}
