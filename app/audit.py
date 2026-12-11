"""Append-only audit trail (JSON lines + stdout). Never stores document contents."""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone

from app.config import LOG_DIR

_lock = threading.Lock()
_log = logging.getLogger("invoice_ai.audit")


def log_event(event: str, **data) -> None:
    record = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **data}
    line = json.dumps(record, default=str)
    _log.info(line)  # Vercel / Docker capture stdout as runtime logs
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _lock, open(LOG_DIR / "audit.jsonl", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass  # auditing must never crash the app
