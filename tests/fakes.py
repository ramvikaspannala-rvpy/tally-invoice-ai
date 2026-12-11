"""Shared test doubles: a scripted stand-in for the Groq model and the sample documents."""
import json
from pathlib import Path

from app.extraction.masking import mask_sensitive

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "public" / "samples"
PO_JSON = json.loads((SAMPLES / "PO-2026-0087.json").read_text())
INV_JSON = json.loads((SAMPLES / "INV-2026-0142.json").read_text())


class ScriptedLLM(BaseChatModel):
    """Behaves like the Groq model: extraction JSON, intent JSON or a grounded answer."""
    seen: list = Field(default_factory=list)
    mode: str = "good"
    intent_pdf: bool = False

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        text = "\n".join(str(m.content) for m in messages)
        self.seen.append(text)
        if self.mode == "garbage":
            out = "I cannot do that."
        elif "You extract data" in text:
            doc = PO_JSON if "PO-2026-0087" in text.split("DOCUMENT TEXT:")[-1] else INV_JSON
            # A real model only ever sees the MASKED prompt, so it can only echo masked identifiers.
            out = mask_sensitive(json.dumps(doc))[0]
        elif "classify a user's request" in text:
            msg = text.split("User message:")[-1].strip().lower()
            focus = ["gst"] if "gst" in msg else []
            style = "table" if "table" in msg else "short" if "short" in msg else "detailed" if "explain" in msg else "default"
            action = "question" if "supplier" in msg else "compare" if "compare" in msg else "reconcile"
            out = json.dumps({"action": action, "style": style, "focus": focus, "documents": [], "pdf": self.intent_pdf})
        else:
            out = "The purchase order total is 34,307.00."
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=out))])
