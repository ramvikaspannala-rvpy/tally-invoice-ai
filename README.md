# Tally: AI document intelligence and invoice reconciliation

Chatbot that reads invoices and purchase orders, reconciles them with exact **Decimal** arithmetic, and answers
follow-up questions. The AI (Groq `openai/gpt-oss-20b`) only *reads* documents and *understands requests*.
It never does the maths.

**Full Lang ecosystem:** LangChain (model factory, prompts, chains, runnable pipeline), **LangSmith** (every chat turn
traced, threads, user feedback), **LangServe** (`/langserve/*` endpoints with playgrounds).

Read `docs/HOW_IT_WORKS.md` for the step-by-step explanation.

## 1. Run it on your laptop (Windows, VS Code)

```
uv venv .venv --python 3.12
uv pip install -r requirements.txt
```
Copy `.env.example` to `.env` and fill in `GROQ_API_KEY` (and `LANGSMITH_API_KEY` for tracing).
Select the `.venv` interpreter in VS Code. Nothing runs locally except the web app: no model, no GPU.

| Open this file and press Run | What it does |
|---|---|
| `tests/check_groq_live.py` | checks your Groq key and model |
| `tests/check_langsmith_live.py` | sends one traced turn + a thumbs-up to LangSmith |
| `run.py` | starts the app at http://127.0.0.1:8000 |
| `tests/test_engine.py`, `test_pipeline.py`, `test_tracing.py`, `test_auth.py` | tests (no keys or internet needed) |

No keys yet? Click **Load sample documents**. Reconciliation, the board, tables, GST-only view and the PDF work without any key.

## 2. Push to GitHub

In the VS Code terminal, inside the project folder:
```
git init
git add .
git commit -m "Tally: invoice reconciliation with LangChain, LangSmith, LangServe"
git branch -M main
```
Create an **empty** repository on github.com (no README), then:
```
git remote add origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```
`.env` is in `.gitignore`, so your keys are never uploaded. Check the repo's **Actions** tab: CI runs all tests on every push.

## 3. Deploy to Vercel

1. On vercel.com choose **Add New, Project**, then import the GitHub repository.
2. Vercel detects FastAPI by itself (`pyproject.toml` sets the entrypoint, `vercel.json` sets the function limits). Leave build settings as they are.
3. Open **Environment Variables** and add:

| Name | Value |
|---|---|
| `GROQ_API_KEY` | your Groq key |
| `GROQ_MODEL` | `openai/gpt-oss-20b` |
| `LANGSMITH_API_KEY` | your LangSmith key |
| `LANGSMITH_PROJECT` | `invoice-ai-demo` |
| `APP_PASSWORD` | a code of your choice (the site shows an unlock screen) |

4. Click **Deploy**. Every `git push` to `main` then redeploys automatically.

CLI alternative: `npm i -g vercel`, then `vercel` and `vercel --prod`.

**On Vercel:** the page comes from the CDN (`public/`), the API runs as one Python function (60 s max). Uploads are limited to
3 MB per file and about 4 MB per message because Vercel rejects larger request bodies. OCR is not available there.
Conversations live in the visitor's browser, not on the server.

Other targets: `Dockerfile` (includes Tesseract; works on Render, Railway, Fly.io, Hugging Face Spaces with port 7860, etc.).

## 4. LangSmith

Set `LANGSMITH_API_KEY` and tracing turns on by itself. In smith.langchain.com open your project:
a `chat_turn` run per message with its four steps, `reconcile_engine_decimal` as a tool run, and all turns of a
conversation grouped as a Thread. The 👍/👎 under each answer becomes feedback `user_helpful` on that trace.
Privacy: documents are masked before they reach Groq, so traces contain only the masked text. Set `LANGSMITH_HIDE_INPUTS=true`
and `LANGSMITH_HIDE_OUTPUTS=true` to keep content out of traces entirely.

## 5. Project map

```
app/main.py              FastAPI app: /api/chat, /api/feedback, /api/health, /langserve/*
app/chat/pipeline.py     one chat turn as a LangChain RunnableSequence (traced)
app/chat/intent.py       understands the request (Groq + rules)
app/extraction/          loader, masking, Groq extraction
app/reconciliation/      engine.py: Decimal only, no AI
app/chat/responder.py    text answers      app/chat/board.py  data for the loom board
app/reports/             PDF report        app/tracing.py     LangSmith helpers
public/                  the frontend (served by Vercel's CDN, or by FastAPI locally)
tests/                   engine, pipeline, tracing (fake LangSmith), auth, requirements sync
```

## 6. Demo script (5 minutes)

1. **Load sample documents**: point at the seal, the red threads, the amber dashed one (missing HSN), the cut thread (line only on the invoice).
2. "Explain only GST differences": the board dims everything else.
3. "Show the results in a table", then "Give me a short summary", then "Generate a PDF report".
4. Click a row for the field-by-field table. Show that IGST/UTGST are *not applicable*, not *missing*.
5. Open LangSmith: show the trace tree, the masked prompt, and the Decimal engine tool run. Click 👍 and show the feedback.
6. New conversation, attach `public/samples/INV-2026-0142.txt` and `PO-2026-0087.txt` to show real AI extraction.

## Honest limits

Text-based PDF, `.xlsx`, `.csv`, `.txt`, `.json` are supported. Scanned PDFs and images need Tesseract (not installed here, included in Docker).
Extraction quality on messy invoices depends on the model; arithmetic inconsistencies are flagged for manual review.
