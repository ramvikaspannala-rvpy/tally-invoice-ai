"""FastAPI application. Stateless: conversation memory travels with each request (see chat/session.py)."""
from __future__ import annotations
import base64
import logging
import secrets
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.audit import log_event
from app.chat.pipeline import run_chat_turn
from app.chat.service import Upload
from app.chat.session import session_from_state
from app.config import (ALLOWED_EXTENSIONS, APP_ENV, APP_PASSWORD, APP_VERSION, GROQ_MODEL, IS_VERCEL, MAX_FILE_BYTES,
                        MAX_FILE_MB, MAX_REQUEST_BYTES, PUBLIC_DIR)
from app.extraction.loader import ocr_available
from app.langserve_routes import mount_langserve
from app.llm import llm_available
from app.tracing import flush_traces, record_feedback, tracing_status

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Tally: document intelligence and invoice reconciliation", version=APP_VERSION)
LANGSERVE_ON = mount_langserve(app)

OPEN_PATHS = {"/healthz", "/api/gate"}


@app.middleware("http")
async def access_gate_and_trace_flush(request: Request, call_next):
    """Optional access code (header X-Access-Code or HTTP Basic) and trace flushing for serverless."""
    path = request.url.path
    if APP_PASSWORD and path not in OPEN_PATHS and (path.startswith("/api") or path.startswith("/langserve")):
        supplied = request.headers.get("x-access-code", "")
        header = request.headers.get("authorization", "")
        if not supplied and header.lower().startswith("basic "):
            try:
                supplied = base64.b64decode(header[6:]).decode("utf-8").partition(":")[2]
            except Exception:
                supplied = ""
        if not secrets.compare_digest(supplied, APP_PASSWORD):
            return Response("Access code required.", status_code=401, headers={"WWW-Authenticate": 'Basic realm="Tally"'})
    response = await call_next(request)
    if path.startswith("/langserve"):
        await run_in_threadpool(flush_traces)  # LangServe runs are traced too; send them before the function sleeps
    return response


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    log_event("server_error", path=str(request.url.path), error=type(exc).__name__)
    return JSONResponse({"detail": "Something went wrong on the server. Please try again."}, status_code=500)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/api/gate")
def gate():
    return {"required": bool(APP_PASSWORD)}


@app.get("/api/health")
def health():
    return {"status": "ok", "version": APP_VERSION, "environment": APP_ENV, "serverless": IS_VERCEL,
            "ai_model_configured": llm_available(), "model": GROQ_MODEL, "ocr_available": ocr_available(),
            "tracing": tracing_status(), "langserve": LANGSERVE_ON, "max_file_mb": MAX_FILE_MB,
            "max_request_mb": round(MAX_REQUEST_BYTES / 1_000_000, 1),
            "supported_files": sorted(e.lstrip(".") for e in ALLOWED_EXTENSIONS)}


@app.post("/api/chat")
def chat(message: str = Form(""), state: str = Form(""), conversation_id: str = Form(""),
         files: list[UploadFile] = File(default=[])):
    session = session_from_state(state)
    uploads: list[Upload] = []
    problems: list[str] = []
    total = 0
    for f in files:
        if not f.filename:
            continue
        data = f.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            problems.append(f"Could not use **{f.filename}**: it is larger than the {MAX_FILE_MB} MB limit.")
            log_event("upload_rejected", filename=f.filename, reason="FileTooLarge")
            continue
        total += len(data)
        if total > MAX_REQUEST_BYTES:
            problems.append(f"Could not use **{f.filename}**: this message already carries the maximum "
                            f"{MAX_REQUEST_BYTES // 1_000_000} MB. Send the rest in a new message.")
            continue
        uploads.append(Upload(f.filename, data))
    result = run_chat_turn(session, message, uploads, conversation_id)
    if problems:
        result["reply"] = "\n\n".join(problems + [result["reply"]])
    return result


class Feedback(BaseModel):
    run_id: str
    score: int = Field(ge=0, le=1)
    comment: Optional[str] = Field(default=None, max_length=500)


@app.post("/api/feedback")
def feedback(body: Feedback):
    """Thumbs up/down from the UI becomes LangSmith feedback (key: user_helpful) on that answer's trace."""
    ok = record_feedback(body.run_id, body.score, body.comment)
    log_event("feedback", score=body.score, recorded=ok)
    return {"recorded": ok}


@app.get("/")
def serve_home():
    return FileResponse(Path(PUBLIC_DIR) / "index.html")


app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="public")