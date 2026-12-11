"""LIVE check of LangSmith tracing + feedback. Run with the VS Code Run button (needs LANGSMITH_API_KEY in .env).

It runs ONE reconciliation turn on the sample JSON files (no Groq needed), so it only proves tracing.
Then it opens the trace in your LangSmith project and sends a thumbs-up as feedback.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os  # noqa: E402

from app.chat.pipeline import run_chat_turn  # noqa: E402
from app.chat.service import Upload  # noqa: E402
from app.chat.session import Session  # noqa: E402
from app.tracing import flush_traces, record_feedback, tracing_enabled  # noqa: E402


def main() -> int:
    if not os.getenv("LANGSMITH_API_KEY"):
        print("FAIL: LANGSMITH_API_KEY is empty. Add it to your .env file (get one at smith.langchain.com > Settings > API keys).")
        return 1
    if not tracing_enabled():
        print("FAIL: tracing is switched off (LANGSMITH_TRACING=false?).")
        return 1
    files = [Upload(n, (ROOT / "public" / "samples" / n).read_bytes()) for n in ("PO-2026-0087.json", "INV-2026-0142.json")]
    result = run_chat_turn(Session(), "Reconcile these documents", files, conversation_id="live-check")
    flush_traces()
    print(f"Verdict: {result['verdict']}")
    print(f"Run id : {result['run_id']}")
    print(f"Project: {os.getenv('LANGSMITH_PROJECT', 'invoice-ai-demo')}")
    ok = record_feedback(result["run_id"], 1, "live check")
    print("Feedback sent:", ok)
    print("\nNow open https://smith.langchain.com > Tracing > your project.")
    print("You should see a 'chat_turn' run with 4 steps, and 'reconcile_engine_decimal' as a tool run inside step 3.")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
