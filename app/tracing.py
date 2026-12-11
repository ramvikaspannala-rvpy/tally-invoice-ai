"""LangSmith tracing helpers: status, run configuration, flushing for serverless, user feedback."""
from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Optional

from app.config import APP_ENV, APP_VERSION, GROQ_MODEL, LANGSMITH_PROJECT

log = logging.getLogger("invoice_ai")


def tracing_enabled() -> bool:
    from langsmith.utils import tracing_is_enabled

    try:
        return bool(tracing_is_enabled())
    except Exception:
        return False


def tracing_status() -> dict:
    return {"enabled": tracing_enabled(), "project": LANGSMITH_PROJECT}


def new_run_id() -> str:
    return str(uuid.uuid4())


def chat_run_config(run_id: str, conversation_id: str, turn: int, files: int) -> dict:
    """Name, tags and metadata for the root run of one chat turn.

    `thread_id` makes LangSmith group all turns of a conversation into one Thread.
    """
    return {
        "run_name": "chat_turn",
        "run_id": uuid.UUID(run_id),
        "tags": ["invoice-ai", f"env:{APP_ENV}"],
        "metadata": {"thread_id": conversation_id or "anonymous", "turn": turn, "files_uploaded": files,
                     "app_version": APP_VERSION, "environment": APP_ENV, "llm_model": GROQ_MODEL},
    }


def flush_traces() -> None:
    """Serverless functions can freeze right after responding, so send pending traces now."""
    if not tracing_enabled():
        return
    try:
        from langchain_core.tracers.langchain import get_client, wait_for_all_tracers

        wait_for_all_tracers()
        get_client().flush()
    except Exception as e:  # tracing must never break a request
        log.debug("trace flush skipped: %s", e)
    try:
        from langsmith.run_trees import get_cached_client

        get_cached_client().flush()
    except Exception:
        pass


_project_cache: dict = {}


def _project_id(client: Any) -> Optional[str]:
    """LangSmith wants the project id on feedback. Look it up once per process and cache it."""
    name = os.getenv("LANGSMITH_PROJECT", LANGSMITH_PROJECT)
    if name not in _project_cache:
        try:
            _project_cache[name] = str(client.read_project(project_name=name).id)
        except Exception as e:
            log.debug("project lookup failed: %s", e)
            _project_cache[name] = None
    return _project_cache[name]


def feedback_client() -> Any:
    from langchain_core.tracers.langchain import get_client

    return get_client()


def record_feedback(run_id: str, score: int, comment: Optional[str] = None) -> bool:
    """Attach a thumbs up/down to the trace of an answer (key: user_helpful)."""
    if not tracing_enabled():
        return False
    try:
        uuid.UUID(run_id)
        client = feedback_client()
        client.create_feedback(run_id=run_id, trace_id=run_id, session_id=_project_id(client), key="user_helpful",
                               score=float(score), comment=(comment or None))
        flush_traces()
        return True
    except Exception as e:
        log.warning("feedback not recorded: %s: %s", type(e).__name__, e)
        return False
