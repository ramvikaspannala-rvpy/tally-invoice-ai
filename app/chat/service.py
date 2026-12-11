"""Upload ingestion and document-pair selection (used by the LangChain pipeline)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Optional

from pydantic import ValidationError

from app.audit import log_event
from app.chat.intent import Intent, parse_intent
from app.chat.responder import render_upload_summary
from app.chat.session import Session
from app.config import MAX_FILES_PER_MESSAGE
from app.exceptions import AppError, FileTooLarge, UnsupportedDocument
from app.extraction.llm_extract import extract_document
from app.extraction.loader import extract_text, validate_upload
from app.schemas import Document


@dataclass
class Upload:
    filename: str
    data: bytes


def _ingest_json(filename: str, data: bytes) -> tuple[Document, dict, list[str]]:
    try:
        doc = Document.model_validate(json.loads(data.decode("utf-8-sig")))
    except (ValueError, ValidationError) as e:
        raise AppError(f"'{filename}' is not a valid structured document JSON ({type(e).__name__}).") from e
    if not doc.lines and doc.total is None:
        raise AppError(f"'{filename}' has no line items or totals.")
    doc.filename = filename
    return doc, {}, ["Loaded from structured JSON (no AI extraction needed)."]


def ingest_uploads(session: Session, uploads: list[Upload], llm: Any = None) -> tuple[list[str], list[Document]]:
    messages: list[str] = []
    added: list[Document] = []
    if len(uploads) > MAX_FILES_PER_MESSAGE:
        messages.append(f"Only the first {MAX_FILES_PER_MESSAGE} files were processed in this message.")
        uploads = uploads[:MAX_FILES_PER_MESSAGE]
    for up in uploads:
        digest = hashlib.sha256(up.data).hexdigest()[:16]
        try:
            ext = validate_upload(up.filename, up.data)
            if digest in session.hashes and session.hashes[digest] in session.docs:
                messages.append(f"'{up.filename}' was already uploaded in this conversation, so I kept the existing copy.")
                continue
            if ext == ".json":
                doc, masked, notes = _ingest_json(up.filename, up.data)
            else:
                ex = extract_text(up.filename, up.data)
                doc, masked = extract_document(ex.text, up.filename, llm=llm)
                notes = ex.notes
            session.add_document(doc)
            session.hashes[digest] = doc.doc_id
            added.append(doc)
            messages.append(render_upload_summary(doc, notes, masked))
            log_event("upload_ok", filename=up.filename, sha256=digest, size=len(up.data), doc=doc.doc_id)
        except AppError as e:
            messages.append(f"Could not use **{up.filename}**: {e}")
            log_event("upload_rejected", filename=up.filename, sha256=digest, size=len(up.data),
                      reason=type(e).__name__)
        except Exception as e:  # never let one bad file crash the chat
            messages.append(f"Could not process **{up.filename}** due to an unexpected problem ({type(e).__name__}).")
            log_event("upload_error", filename=up.filename, error=type(e).__name__)
    return messages, added


def _resolve(session: Session, ref: str) -> Optional[Document]:
    r = ref.lower()
    for d in session.docs.values():
        if r in (d.doc_id.lower(), (d.number or "").lower(), d.filename.lower()) or (d.number and r in d.number.lower()):
            return d
    return None


def pick_pair(session: Session, intent: Intent, new_docs: list[Document]) -> tuple[Optional[tuple[Document, Document]], Optional[str]]:
    docs = list(session.docs.values())
    refs = [d for d in (_resolve(session, r) for r in intent.documents) if d]
    refs = list({d.doc_id: d for d in refs}.values())
    if len(refs) >= 2:
        a, b = refs[0], refs[1]
        if a.doc_type == "purchase_order" and b.doc_type == "invoice":
            a, b = b, a
        return (a, b), None
    if intent.action == "compare":
        for kind in ("invoice", "purchase_order", "other"):
            same = [d for d in docs if d.doc_type == kind]
            if len(same) >= 2:
                return (same[-2], same[-1]), None
        return None, "To compare two documents I need at least two of the same kind (for example two invoices). Please attach them."
    if not new_docs and not refs and session.last_pair:
        a, b = session.docs.get(session.last_pair[0]), session.docs.get(session.last_pair[1])
        if a and b:
            return (a, b), None
    invoices = [d for d in docs if d.doc_type == "invoice"]
    pos = [d for d in docs if d.doc_type == "purchase_order"]
    if invoices and pos:
        return (invoices[-1], pos[-1]), None
    if len(docs) >= 2:
        return (docs[-2], docs[-1]), None
    if len(docs) == 1:
        d = docs[0]
        need = "purchase order" if d.doc_type == "invoice" else "invoice"
        return None, f"I have only {d.label}. Please attach the matching {need} and I will reconcile them."
    return None, "I need an invoice and a purchase order first. Attach them with the paperclip."
