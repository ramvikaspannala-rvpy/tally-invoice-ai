"""Settings. Everything configurable lives here (read from environment / .env)."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

APP_VERSION = "2.0.0"
IS_VERCEL = bool(os.getenv("VERCEL"))
APP_ENV = "vercel" if IS_VERCEL else os.getenv("APP_ENV", "local")

# ---- LLM (LangChain + Groq) ----
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip()

# ---- Upload limits. Vercel Functions reject request bodies above 4.5 MB, so stay below it there. ----
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "3" if IS_VERCEL else "10"))
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
MAX_REQUEST_BYTES = 4_000_000 if IS_VERCEL else 60_000_000
MAX_FILES_PER_MESSAGE = 6
MAX_TEXT_CHARS_FOR_LLM = 30_000
MAX_STATE_BYTES = 900_000        # conversation memory held by the browser (must stay under the 1 MB form-field limit)
MAX_HISTORY_MESSAGES = 12

# Formats we can really read. Anything else is rejected honestly.
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".xlsx", ".csv", ".txt", ".json"}

# Money tolerance for rounding differences (1 paisa).
AMOUNT_TOLERANCE = Decimal("0.01")

APP_PASSWORD = os.getenv("APP_PASSWORD", "").strip()  # if set, the API asks for it
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "").strip()

# The Vercel filesystem is read-only except /tmp.
LOG_DIR = Path("/tmp/invoice_ai_logs") if IS_VERCEL else BASE_DIR / "logs"
PUBLIC_DIR = BASE_DIR / "public"

# ---- LangSmith tracing: ON automatically whenever a key exists (set LANGSMITH_TRACING=false to stop) ----
LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "invoice-ai-demo")
if os.getenv("LANGSMITH_API_KEY") and os.getenv("LANGSMITH_TRACING", "").lower() != "false":
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ.setdefault("LANGSMITH_PROJECT", LANGSMITH_PROJECT)
