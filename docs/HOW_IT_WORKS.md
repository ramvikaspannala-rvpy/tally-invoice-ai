# How Tally works, step by step

Running example: **INV-2026-0142** (invoice) against **PO-2026-0087** (purchase order), both in `public/samples/`.

## The big picture

```
Browser (public/)                         FastAPI (app/main.py)                      Outside services
────────────────                          ─────────────────────                      ────────────────
chat + loom board   ──POST /api/chat──▶   1 validate upload  (extraction/loader.py)
keeps conversation   message + files      2 mask secrets     (extraction/masking.py)   Groq  (LangChain)
state in the browser + state JSON         3 AI reads doc     (extraction/llm_extract)  ◀── masked text only
                                          4 understand ask   (chat/intent.py)          Groq  (LangChain)
                    ◀── reply + board ──  5 Decimal engine   (reconciliation/engine)   NO AI HERE
                        + new state       6 write answer     (chat/responder.py, board.py, reports/)
                                          every step is a LangSmith run ───────────▶   LangSmith
```

## Step 1: Validate the upload (`extraction/loader.py`)
Checks the extension, the real file signature (a `.pdf` must start with `%PDF`), size and emptiness.
Then it turns the file into plain text: PyMuPDF for PDFs, OpenPyXL/Pandas for Excel and CSV.
Scanned pages need OCR; if Tesseract is not installed the app says so instead of guessing.

## Step 2: Mask secrets before any AI sees them (`extraction/masking.py`)
Real line from `INV-2026-0142.txt`:

```
Supplier: Sri Venkata Traders  GSTIN: 36ABCDE1234F1Z5  PAN: ABCDE1234F
Bank: HDFC Bank  A/c No: 50100234567890  IFSC: HDFC0001234
```
what Groq (and LangSmith) receive:
```
Supplier: Sri Venkata Traders  GSTIN: 36XXXXXXXXXXXXX  PAN: [PAN]
Bank: HDFC Bank  A/c No: [BANK_ACCOUNT]  IFSC: [IFSC]
```
The GSTIN keeps its first two digits (`36` = Telangana) because the tax type depends on it.

## Step 3: AI reads the document (`extraction/llm_extract.py`)
A LangChain chain `prompt | model | parser` asks `openai/gpt-oss-20b` on Groq to copy values into JSON.
The prompt forbids calculating or guessing: absent values must be `null`, and a printed `0` stays `0`.
`schemas.py` then converts every number to Python `Decimal` (it understands `Rs. 1,23,456.50`).
Garbage becomes `None` (= "not stated"), never a wrong number.

Result for the invoice: 4 line items, total `33622.50`, line 3 has `hsn_sac = None`.

## Step 4: Understand the request (`chat/intent.py`)
Groq turns "Explain only GST differences" into structured intent:
`action=reconcile, style=detailed, focus=[gst]`. Keyword rules are the fallback when the model fails.
Safety rules the model cannot override: a PDF is created only if you literally write "pdf";
"clear", "help" and "list documents" are decided by rules.

## Step 5: The Decimal engine does ALL the maths (`reconciliation/engine.py`)
No AI. For each field of each paired line it returns one of five statuses:

| Status | Meaning | Example from the samples |
|---|---|---|
| match | same within 1 paisa | Line 1 quantity 10 = 10 |
| mismatch | different | Line 1 unit price 1,250.00 vs 1,200.00 |
| missing | should exist, not stated | Line 3 HSN/SAC absent on the invoice |
| manual_review | similar but a human should decide | "Wireless Optical Mouse" vs "Wireless Mouse" |
| not_applicable | genuinely does not apply | IGST on an intra-state sale |

Tax type comes from the GSTIN state codes: supplier `36`, place of supply `36` means intra-state, so CGST and SGST apply and
IGST/UTGST are **not applicable** (not "missing"). A different state would flip that to IGST.
Lines are paired by description similarity and HSN, so the invoice's "Carrying Case" (not on the PO) is flagged as a line with no counterpart.
Finally every document is re-added from its own numbers: 15 verifiable calculations on the invoice, 12 on the PO. Any internal error forces "Manual review required".

Verdict for the samples: **Partially matched** (13 fields match, 18 differ, 1 missing, 1 needs review, 11 not applicable).

## Step 6: Build the answer (`chat/responder.py`, `chat/board.py`, `reports/pdf_report.py`)
The same verified result is rendered as a short summary, a table, a full explanation, or only the GST rows,
depending on step 4. `board.py` also packages it as JSON so the browser can draw the threads.
The PDF is built only on request (PyMuPDF) and sent back inside the response.

## Step 7: The loom board (`public/app.js`)
Each paired line becomes two tilted cards. Each compared field becomes one thread between them:
green straight = match, red thick = mismatch, amber dashed = missing, violet dotted = manual review.
Asking for "only GST differences" dims every non-GST thread. Click a row for the full field table. Click a legend chip to hide a status.

## Step 8: Memory without a server database
The server remembers nothing. After every message the browser receives a small `state` JSON (about 5 KB for the two sample documents)
holding the extracted documents and a short history, saves it in `localStorage`, and sends it back with the next message.
That is why follow-ups work without re-uploading, and why the app also runs on Vercel, where each request may hit a different machine.
Uploaded files are never stored; only the extracted fields are kept in your browser.

## Step 9: The Lang ecosystem, and where to see it

| Piece | Where | What you see |
|---|---|---|
| **LangChain** | `llm.py`, `llm_extract.py`, `chat/pipeline.py` | `init_chat_model` creates the Groq model; prompts and chains; the whole turn is a `RunnableSequence` |
| **LangSmith** | `tracing.py`, `chat/pipeline.py` | one trace per message, see below |
| **LangServe** | `langserve_routes.py` | `/langserve/reconcile`, `/langserve/extract`, `/langserve/intent`, each with a `/playground/` page |

One chat message in LangSmith:
```
chat_turn                       (thread_id = your conversation, tags, model, environment)
 ├─ 1_ingest_documents
 │    └─ extract_document x2    ← the MASKED prompt and Groq's answer
 ├─ 2_understand_request
 │    └─ understand_request     ← Groq's intent JSON
 ├─ 3_run_action
 │    └─ reconcile_engine_decimal   (tool run: "python Decimal, no AI", with the list of differences)
 └─ 4_compose_reply
```
All messages of one conversation are grouped as a **Thread**. The 👍/👎 buttons write a `user_helpful` score onto that exact trace.
Raw file bytes and your browser state are never traced. To hide even the text, set `LANGSMITH_HIDE_INPUTS=true` and `LANGSMITH_HIDE_OUTPUTS=true`.
On Vercel the function can freeze right after replying, so `tracing.flush_traces()` sends pending traces before every response.

## Step 10: Deployment
- **Local**: `run.py`. FastAPI serves `public/` itself.
- **Docker**: `Dockerfile` (adds Tesseract, so scans work).
- **GitHub**: `.github/workflows/ci.yml` runs all tests on every push.
- **Vercel**: `vercel.json` + `pyproject.toml` (`[tool.vercel] entrypoint`). `public/` is served from the CDN and the API runs as one Python function.

## Honest limits
- Reads text-based PDF, Excel, CSV, TXT, JSON. Scanned PDFs and photos need Tesseract (available in Docker, not on Vercel).
- Vercel limits: 3 MB per file and about 4 MB per message (Vercel rejects request bodies over 4.5 MB).
- Extraction quality on messy invoices depends on the model. Every value is shown back and arithmetic errors are flagged for review.
