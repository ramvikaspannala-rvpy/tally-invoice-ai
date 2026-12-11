"""All Groq calls go through LangChain: prompt | model | parser, each named so LangSmith shows them clearly."""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from app.config import GROQ_API_KEY, GROQ_MODEL
from app.exceptions import LLMError, LLMUnavailable

_override: Any = None
_cached: Any = None

_PROMPT = ChatPromptTemplate.from_messages([("system", "{system}"), ("human", "{human}")])


def set_llm_override(llm: Any) -> None:
    """Used by tests to plug in a fake model."""
    global _override
    _override = llm


def get_llm() -> Optional[Any]:
    global _cached
    if _override is not None:
        return _override
    if not GROQ_API_KEY:
        return None
    if _cached is None:
        from langchain.chat_models import init_chat_model  # LangChain's provider-agnostic model factory

        _cached = init_chat_model(GROQ_MODEL, model_provider="groq", temperature=0, api_key=GROQ_API_KEY,
                                  max_retries=2, timeout=90)
    return _cached


def llm_available() -> bool:
    return get_llm() is not None


def parse_json_object(raw: str) -> dict:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found")
    data = json.loads(raw[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("JSON is not an object")
    return data


def _config(purpose: str, metadata: Optional[dict]) -> dict:
    return {"run_name": purpose, "tags": ["groq", purpose], "metadata": metadata or {}}


def run_json(system: str, human: str, llm: Any = None, attempts: int = 2, purpose: str = "llm_json",
             metadata: Optional[dict] = None) -> dict:
    llm = llm or get_llm()
    if llm is None:
        raise LLMUnavailable("The AI model is not configured. Add GROQ_API_KEY to the environment.")
    json_mode, feedback = True, ""
    for _ in range(attempts + 1):
        model = llm.bind(response_format={"type": "json_object"}) if json_mode else llm
        chain = _PROMPT | model | StrOutputParser()
        try:
            raw = chain.invoke({"system": system, "human": human + feedback}, config=_config(purpose, metadata))
        except Exception as e:
            if json_mode:  # some models reject JSON mode; retry without it
                json_mode = False
                continue
            raise LLMError(f"The AI model request failed: {type(e).__name__}: {e}") from e
        try:
            return parse_json_object(raw)
        except ValueError as e:
            feedback = f"\n\nYour previous reply was not valid JSON ({e}). Reply again with ONLY the JSON object."
    raise LLMError("The AI model did not return valid JSON after several attempts.")


def run_text(system: str, human: str, llm: Any = None, purpose: str = "llm_text",
             metadata: Optional[dict] = None) -> str:
    llm = llm or get_llm()
    if llm is None:
        raise LLMUnavailable("The AI model is not configured. Add GROQ_API_KEY to the environment.")
    try:
        return (_PROMPT | llm | StrOutputParser()).invoke({"system": system, "human": human},
                                                           config=_config(purpose, metadata)).strip()
    except Exception as e:
        raise LLMError(f"The AI model request failed: {type(e).__name__}: {e}") from e
