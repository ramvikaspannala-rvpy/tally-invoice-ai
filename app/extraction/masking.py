"""Mask sensitive identifiers BEFORE any text is sent to the external LLM.

GSTIN keeps its first two digits (state code) because GST type (CGST+SGST vs IGST)
depends on it. Everything else sensitive is replaced with a token.
"""
from __future__ import annotations

import re
from collections import Counter

_GSTIN = re.compile(r"\b(\d{2})[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_PHONE = re.compile(r"(?<!\d)(?:\+91[\s-]?|0)?[6-9]\d{9}(?!\d)")
_AADHAAR = re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")
_BANK = re.compile(r"(?i)(a/?c(?:count)?\.?\s*(?:no\.?|number|#)?\s*[:\-]?\s*)(\d{9,18})\b")
_CARD = re.compile(r"\b(?:\d{4}[\s-]){3}\d{4}\b")


def mask_sensitive(text: str) -> tuple[str, dict[str, int]]:
    counts: Counter[str] = Counter()

    def sub(pattern, repl, label, s):
        s, n = pattern.subn(repl, s)
        if n:
            counts[label] += n
        return s

    text = sub(_GSTIN, lambda m: m.group(1) + "X" * 13, "GSTIN", text)
    text = sub(_PAN, "[PAN]", "PAN", text)
    text = sub(_IFSC, "[IFSC]", "IFSC", text)
    text = sub(_EMAIL, "[EMAIL]", "EMAIL", text)
    text = sub(_BANK, lambda m: m.group(1) + "[BANK_ACCOUNT]", "BANK_ACCOUNT", text)
    text = sub(_CARD, "[CARD]", "CARD", text)
    text = sub(_AADHAAR, "[AADHAAR]", "AADHAAR", text)
    text = sub(_PHONE, "[PHONE]", "PHONE", text)
    return text, dict(counts)
