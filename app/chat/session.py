"""Conversation memory that lives in the BROWSER, not on the server.

Why: Vercel runs each request in a separate serverless function, so server memory cannot be trusted.
The browser sends the conversation `state` with every message and receives the updated one back.
Locally, in Docker and on Vercel the behaviour is identical.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from app.config import MAX_HISTORY_MESSAGES, MAX_STATE_BYTES
from app.reconciliation.engine import ReconciliationResult, reconcile
from app.schemas import Document


class StateModel(BaseModel):
    documents: list[Document] = Field(default_factory=list)
    last_pair: Optional[list[str]] = None
    hashes: dict[str, str] = Field(default_factory=dict)
    counter: int = 0
    history: list[dict] = Field(default_factory=list)  # [{"role": "user|assistant", "content": "..."}]
    title: str = "New conversation"
    turn: int = 0


@dataclass
class Session:
    docs: dict[str, Document] = field(default_factory=dict)
    hashes: dict[str, str] = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)
    last_pair: Optional[tuple[str, str]] = None
    title: str = "New conversation"
    counter: int = 0
    turn: int = 0
    restore_note: Optional[str] = None

    def add_document(self, doc: Document) -> Document:
        self.counter += 1
        doc.doc_id = f"D{self.counter}"
        self.docs[doc.doc_id] = doc
        return doc

    def doc_summaries(self) -> list[dict]:
        return [{"id": d.doc_id, "filename": d.filename, "type": d.doc_type, "number": d.number,
                 "lines": len(d.lines), "total": str(d.total) if d.total is not None else None}
                for d in self.docs.values()]

    def last_result(self) -> Optional[ReconciliationResult]:
        """Re-computed on demand: the engine is deterministic, so nothing needs storing."""
        if not self.last_pair:
            return None
        a, b = self.docs.get(self.last_pair[0]), self.docs.get(self.last_pair[1])
        return reconcile(a, b) if a and b else None

    def remember(self, role: str, content: str) -> None:
        self.history.append({"role": role, "content": content[:1500]})
        self.history = self.history[-MAX_HISTORY_MESSAGES:]

    def clear_documents(self) -> None:
        self.docs.clear()
        self.hashes.clear()
        self.last_pair = None

    def to_state(self) -> dict:
        model = StateModel(documents=list(self.docs.values()),
                           last_pair=list(self.last_pair) if self.last_pair else None, hashes=self.hashes,
                           counter=self.counter, history=self.history, title=self.title, turn=self.turn)
        return json.loads(model.model_dump_json())


def session_from_state(raw: Union[str, dict, None]) -> Session:
    """Rebuild a Session from what the browser sent. Anything invalid becomes a fresh session."""
    if not raw:
        return Session()
    try:
        if isinstance(raw, str):
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                return Session(restore_note="The saved conversation memory was too large and was reset.")
            raw = json.loads(raw)
        st = StateModel.model_validate(raw)
    except (ValueError, ValidationError):
        return Session(restore_note="The saved conversation memory could not be read, so I started fresh.")
    docs = {d.doc_id: d for d in st.documents if d.doc_id}
    pair: Optional[tuple[str, str]] = tuple(st.last_pair[:2]) if st.last_pair and len(st.last_pair) >= 2 else None  # type: ignore[assignment]
    return Session(docs=docs, hashes=st.hashes, history=st.history[-MAX_HISTORY_MESSAGES:], last_pair=pair,
                   title=st.title, counter=st.counter, turn=st.turn)
