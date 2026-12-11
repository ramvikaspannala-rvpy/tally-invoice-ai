"""Child process used by test_tracing.py. LangSmith env vars point at a fake local server."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.llm import set_llm_override  # noqa: E402
from app.main import app  # noqa: E402
from tests.fakes import ScriptedLLM  # noqa: E402

set_llm_override(ScriptedLLM())
c = TestClient(app)
po = (ROOT / "public/samples/PO-2026-0087.txt").read_bytes()
inv = (ROOT / "public/samples/INV-2026-0142.txt").read_bytes()
r = c.post("/api/chat", data={"message": "Reconcile these documents", "conversation_id": "conv-xyz"},
           files=[("files", ("PO-2026-0087.txt", po)), ("files", ("INV-2026-0142.txt", inv))]).json()
returned_at = time.time()
fb = c.post("/api/feedback", json={"run_id": r["run_id"], "score": 1, "comment": "great"}).json()
print("PROBE " + json.dumps({"run_id": r["run_id"], "traced": r["traced"], "returned_at": returned_at,
                             "feedback_recorded": fb["recorded"]}))
time.sleep(1.0)  # prove traces were already sent BEFORE the response returned, not at process exit
