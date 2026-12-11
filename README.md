# Tally — AI Document Intelligence & Invoice Reconciliation

**Tally** is an end-to-end conversational AI platform that reads supplier invoices and purchase orders, reconciles them using **exact Python `Decimal` arithmetic**, and answers follow-up audit questions. 

> **Core Engineering Principle:** The LLM (`Groq · openai/gpt-oss-20b`) only *reads* unstructured documents and *understands* user intent—it **never** performs financial calculations. All totals, GST breakdowns, and line-item variances are verified deterministically in Python.

* **Live Production App:** [ai-powerd-invoice-document-project.vercel.app](https://vercel.app)
* **Docker Hub Image:** `docker.io/ramvikaspannala/invoice-ai:latest`
* **Source Repository:** [https://github.com](https://github.com)

---

## Architecture & Full Lang Ecosystem

* **LangChain (LCEL):** Modular model factory, structured extraction prompts, intent routing, and end-to-end `RunnableSequence` pipelines.
* **LangServe:** Production API endpoints (`/langserve/intent`, `/langserve/extract`, `/langserve/reconcile`) with interactive playgrounds.
* **LangSmith:** Full observability across every chat turn, grouping multi-turn sessions into Threads, logging the `Decimal` engine as a tool run, and capturing 👍/👎 user feedback (`user_helpful`).
* **Privacy-First PII Masking:** Sensitive identifiers (GSTIN, PAN, bank accounts, emails, phone numbers) are automatically masked before documents leave the server for LLM inference.

---

## Quick Start

### Option 1: Run via Docker (Recommended — Includes Tesseract OCR)

Pull and run the pre-built container directly from Docker Hub:

```bash
docker pull ramvikaspannala/invoice-ai:latest
docker run -d --name invoice-app --env-file .env -p 7860:7860 ramvikaspannala/invoice-ai:latest
```
* **Web Interface:** `http://127.0.0.1:7860`
* **API Docs & LangServe:** `http://127.0.0`

### Option 2: Run Locally on Windows / VS Code

```powershell
uv venv .venv --python 3.12
uv pip install -r requirements.txt
Copy-Item .env.example .env
```
Add your `GROQ_API_KEY` (and optional `LANGSMITH_API_KEY`) to `.env`, select the `.venv` interpreter in VS Code, and run:

```powershell
python run.py
```
Open `http://127.0.0.1:8000` in your browser. *(No API keys yet? Click **Load sample documents**—reconciliation, the Loom Board, tables, GST filters, and PDF report exports work out of the box without any keys).*

---

## Environment Variables

| Variable | Required | Description |
| :--- | :---: | :--- |
| `GROQ_API_KEY` | Optional* | Groq API key for LLM document extraction and intent classification. |
| `GROQ_MODEL` | Optional | Defaults to `openai/gpt-oss-20b`. |
| `LANGSMITH_API_KEY` | Optional | Enables automatic LangSmith tracing and feedback logging. |
| `LANGSMITH_PROJECT` | Optional | LangSmith project name (e.g., `invoice-ai-demo`). |
| `APP_PASSWORD` | Optional | Enables an access-code lock screen on the workspace. |

*\*Without `GROQ_API_KEY`, the deterministic `Decimal` engine and sample document workflows continue functioning normally.*

---

## Project Map

```text
├── app/
│   ├── main.py                  # FastAPI entrypoint (/api/chat, /api/feedback, /api/health, /langserve/*)
│   ├── config.py                # Environment settings, file limits, and serverless flags
│   ├── schemas.py               # Pydantic data models for invoices, POs, and discrepancies
│   ├── tracing.py               # LangSmith trace flushing and user feedback helpers
│   ├── langserve_routes.py      # LangServe chain mounts and interactive playgrounds
│   ├── chat/
│   │   ├── pipeline.py          # End-to-end chat turn as a traced LangChain RunnableSequence
│   │   ├── intent.py            # Hybrid LLM + rule-based intent router
│   │   ├── board.py             # Visual Loom Board thread mapping (matched vs. mismatched fields)
│   │   ├── responder.py         # Structured markdown & conversational response builder
│   │   └── session.py           # Stateless client-side conversation state management
│   ├── extraction/
│   │   ├── loader.py            # Multi-format parser (PDF, Excel, CSV, TXT, JSON + OCR fallback)
│   │   ├── masking.py           # Regex/rule-based PII redaction before external API calls
│   │   └── llm_extract.py       # Structured JSON extraction via Groq
│   ├── reconciliation/
│   │   └── engine.py            # Pure Python Decimal arithmetic reconciliation (zero LLM math)
│   └── reports/
│       └── pdf_report.py        # Automated audit discrepancy PDF generator
├── public/                      # Frontend UI (HTML5, CSS3, Vanilla JS) served via Vercel CDN / FastAPI
├── samples/                     # Sample invoice and purchase order datasets
├── tests/                       # Unit, pipeline, auth, and live integration test suites
├── Dockerfile                   # Production container (Python 3.12-slim + Tesseract OCR on port 7860)
├── vercel.json                  # Vercel serverless Python + static asset routing
└── requirements.txt             # Python dependencies
```

---

## 5-Minute Live Demo Walkthrough

1. **Load Sample Documents:** Click **Load sample documents** to inspect the Loom Board—spot matching green threads, red discrepancy threads, amber dashed threads (missing HSN), and cut threads (items billed on the invoice without a matching PO line).
2. **Targeted Filtering:** Ask *"Explain only GST differences"* to filter the board and isolate tax discrepancies.
3. **Structured Reporting:** Ask *"Show the results in a table"*, *"Give me a short summary"*, and *"Generate a PDF report"* to download a formatted audit PDF.
4. **Field-Level Inspection:** Click any row to inspect granular field comparisons (distinguishing *not applicable* IGST/UTGST from *missing* fields).
5. **Observability Check:** Open LangSmith to inspect the traced `chat_turn` tree, PII-masked prompts, `reconcile_engine_decimal` tool run, and 👍/👎 user feedback.
6. **Custom Upload Test:** Start a new conversation and upload `public/samples/INV-2026-0142.txt` alongside `PO-2026-0087.txt` to test live AI extraction.

---

## Deployment & Honest Limits

* **Vercel (Serverless):** Serves `public/` via CDN and runs FastAPI as a serverless Python function (`60s` max timeout). Uploads are capped at `3 MB` per file (`4 MB` per request), and conversation history persists in the visitor's browser.
* **Docker (Render / Railway / Cloud Run / HF Spaces):** Includes `tesseract-ocr` for scanned PDFs/images and runs on port `7860`.
* **Supported Formats:** Text-based `.pdf`, `.xlsx`, `.csv`, `.txt`, and `.json` (plus scanned PDFs/images when deployed via Docker). Arithmetic inconsistencies are always flagged deterministically for human review.
