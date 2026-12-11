"""Validate uploads and turn them into plain text. Files are handled in memory only."""
from __future__ import annotations

import io
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.config import ALLOWED_EXTENSIONS, MAX_FILE_BYTES, MAX_FILE_MB, MAX_TEXT_CHARS_FOR_LLM, TESSERACT_CMD
from app.exceptions import FileTooLarge, UnreadableDocument, UnsupportedDocument

_WINDOWS_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
_ocr_state: dict[str, bool] = {}

# Magic bytes: the extension alone is not trusted.
_MAGIC = {
    ".pdf": [b"%PDF"],
    ".png": [b"\x89PNG"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".xlsx": [b"PK\x03\x04"],
}


@dataclass
class Extracted:
    text: str
    method: str
    notes: list[str]


def ocr_available() -> bool:
    """True only if the Tesseract program is really installed. We never install it."""
    if "ok" in _ocr_state:
        return _ocr_state["ok"]
    ok = False
    try:
        import pytesseract

        cmd = TESSERACT_CMD or shutil.which("tesseract") or (_WINDOWS_TESSERACT if Path(_WINDOWS_TESSERACT).exists() else "")
        if cmd:
            pytesseract.pytesseract.tesseract_cmd = cmd
            pytesseract.get_tesseract_version()
            ok = True
    except Exception:
        ok = False
    _ocr_state["ok"] = ok
    return ok


def validate_upload(filename: str, data: bytes) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        supported = ", ".join(sorted(e.lstrip(".") for e in ALLOWED_EXTENSIONS))
        raise UnsupportedDocument(f"'{filename}' is not a supported file type. Supported: {supported}.")
    if len(data) == 0:
        raise UnreadableDocument(f"'{filename}' is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise FileTooLarge(f"'{filename}' is larger than the {MAX_FILE_MB} MB limit.")
    sigs = _MAGIC.get(ext)
    if sigs and not any(data.startswith(s) for s in sigs):
        raise UnsupportedDocument(f"'{filename}' does not look like a real {ext.lstrip('.').upper()} file.")
    return ext


def _ocr_image(image_bytes: bytes) -> str:
    import pytesseract
    from PIL import Image

    with Image.open(io.BytesIO(image_bytes)) as img:
        return pytesseract.image_to_string(img)


def _extract_pdf(filename: str, data: bytes) -> Extracted:
    import pymupdf as fitz  # PyMuPDF

    try:
        pdf = fitz.open(stream=data, filetype="pdf")
    except Exception as e:
        raise UnreadableDocument(f"'{filename}' could not be opened as a PDF ({e}).") from e
    if pdf.needs_pass:
        raise UnreadableDocument(f"'{filename}' is password-protected. Please upload an unlocked copy.")
    parts: list[str] = []
    notes: list[str] = []
    used_ocr = False
    skipped_pages = 0
    for page in pdf:
        text = page.get_text("text").strip()
        if len(text) < 20:
            if ocr_available():
                used_ocr = True
                text = _ocr_image(page.get_pixmap(dpi=200).tobytes("png"))
            else:
                skipped_pages += 1
                continue
        parts.append(text)
    if skipped_pages:
        notes.append(f"{skipped_pages} page(s) are scanned images and OCR is not available, so they were skipped.")
    full = "\n\n".join(parts).strip()
    if not full:
        raise UnreadableDocument(
            f"'{filename}' contains no readable text (it looks like a scanned image) and the OCR engine "
            "is not installed on this machine. Please upload a text-based PDF, Excel, CSV or TXT version."
        )
    return Extracted(full, "pdf+ocr" if used_ocr else "pdf-text", notes)


def _extract_image(filename: str, data: bytes) -> Extracted:
    if not ocr_available():
        raise UnreadableDocument(
            f"'{filename}' is an image and needs OCR, but the OCR engine (Tesseract) is not installed here. "
            "Please upload a text-based PDF, Excel, CSV or TXT instead."
        )
    try:
        text = _ocr_image(data).strip()
    except Exception as e:
        raise UnreadableDocument(f"'{filename}' could not be read as an image ({e}).") from e
    if len(text) < 20:
        raise UnreadableDocument(f"OCR found almost no text in '{filename}'. The image may be blurry or empty.")
    return Extracted(text, "ocr", [])


def _frame_to_text(frames: dict[str, "object"]) -> str:
    chunks = []
    for name, df in frames.items():
        df = df.fillna("").astype(str)
        rows = [" | ".join(c.strip() for c in row).strip(" |") for row in df.values.tolist()]
        rows = [r for r in rows if r.strip()]
        if rows:
            chunks.append(f"[Sheet: {name}]\n" + "\n".join(rows[:5000]))
    return "\n\n".join(chunks)


def _extract_xlsx(filename: str, data: bytes) -> Extracted:
    import pandas as pd

    try:
        frames = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=str, engine="openpyxl")
    except Exception as e:
        raise UnreadableDocument(f"'{filename}' could not be read as an Excel file ({e}).") from e
    text = _frame_to_text(frames)
    if not text.strip():
        raise UnreadableDocument(f"'{filename}' has no data in any sheet.")
    return Extracted(text, "excel", [])


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")


def _extract_csv(filename: str, data: bytes) -> Extracted:
    import pandas as pd

    try:
        df = pd.read_csv(io.StringIO(_decode(data)), header=None, dtype=str, skip_blank_lines=True,
                         on_bad_lines="skip", engine="python")
    except Exception as e:
        raise UnreadableDocument(f"'{filename}' could not be read as CSV ({e}).") from e
    text = _frame_to_text({"csv": df})
    if not text.strip():
        raise UnreadableDocument(f"'{filename}' has no data.")
    return Extracted(text, "csv", [])


def extract_text(filename: str, data: bytes) -> Extracted:
    ext = validate_upload(filename, data)
    if ext == ".pdf":
        result = _extract_pdf(filename, data)
    elif ext in (".png", ".jpg", ".jpeg"):
        result = _extract_image(filename, data)
    elif ext == ".xlsx":
        result = _extract_xlsx(filename, data)
    elif ext == ".csv":
        result = _extract_csv(filename, data)
    elif ext == ".txt":
        text = _decode(data).strip()
        if not text:
            raise UnreadableDocument(f"'{filename}' is empty.")
        result = Extracted(text, "text", [])
    else:
        raise UnsupportedDocument(f"'{filename}': use the structured JSON path for .json files.")
    if len(result.text) > MAX_TEXT_CHARS_FOR_LLM:
        result.text = result.text[:MAX_TEXT_CHARS_FOR_LLM]
        result.notes.append("The document was very long; only the first part was analysed.")
    return result
