# Resume Optimizer

Check a resume against one job description, review suggested edits word by word, and download the
result with its original formatting.

**Ideated by [Fredrick Xavier](https://www.linkedin.com/in/fredrickxavier).**
Built by [EdenCORP](https://github.com/EdenCorporations).
Source: [github.com/EdenCorporations/resume-optimizer](https://github.com/EdenCorporations/resume-optimizer)

## What it does

- Reads DOCX and PDF resumes. Scans are transcribed by a vision model when one is available.
- Suggests edits as word-level diffs. Accept, reject or reword each one; only accepted edits reach the file.
- Edits DOCX and PDF files in place, keeping fonts, bold, colours and layout. If an edit cannot be placed
  safely it is reported, and a plain DOCX or PDF copy is offered.
- Scores readability and keyword coverage with fixed rules, and skills, experience and results with a model.
  Every score has a reason. If scoring fails, it says "Couldn't score this".
- Lists matched and missing terms, strengths and gaps.
- Writes a cover letter in a chosen tone, and interview questions with talking points.
- Keeps past checks in the browser only, with a clear-all button.
- Runs on a shared pool of donated Groq keys, the owner's key, or a visitor's own key for one session.

### Honesty checks

Prompts ask the model not to invent anything, and `src/guard.py` checks the answer. An edit is thrown out if its
original text is not in the resume, or if it adds a number, a known skill, a credential or a claim of more
responsibility. Cover letter sentences with unsupported figures are removed. These checks catch common
inventions, not every possible one, so read each edit before accepting it.

## Run it locally

Needs Python 3.12 or newer.

```bash
git clone https://github.com/EdenCorporations/resume-optimizer.git
cd resume-optimizer
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env      # then add GROQ_API_KEY
python app.py             # http://localhost:5001
```

To work on the interface without a key, start `python -m tests.mock_groq` and run the app with
`GROQ_BASE_URL=http://127.0.0.1:5099` and `GROQ_API_KEY=gsk_local`.

Tests use no network:

```bash
python -m pytest
```

## Environment variables

| Variable | Needed for | Notes |
|---|---|---|
| `GROQ_API_KEY` | Analysis | The owner's key. It joins the pool. Without it, only donated or visitor keys are used. |
| `KEY_ENCRYPTION_SECRET` | Donated keys | At least 32 characters. Changing it makes stored keys unreadable. |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | Donated keys, shared limits | `KV_REST_API_URL` and `KV_REST_API_TOKEN` also work. |
| `AI_GATEWAY_API_KEY` | Optional | Vercel AI Gateway, used when every Groq key fails. |
| `OPENROUTER_API_KEY` | Optional | Tried first for reading scans. |
| `BRAVE_API_KEY`, `FIRECRAWL_API_KEY` | Optional | Company research. DuckDuckGo is the fallback. |
| `GROQ_MODELS`, `GROQ_VISION_MODELS`, `AI_GATEWAY_MODELS`, `OPENROUTER_MODELS` | Optional | Comma-separated overrides of `src/models.py`. |
| `MAX_UPLOAD_BYTES`, `MAX_PAGES` | Optional | Default 4 MB and 8 pages. |

If Redis or the encryption secret is missing in production, donations are switched off and the page says so.
Analysis still runs on the owner's key, with rate limits counted per server instance.

## Donated keys

- A key is checked for format, tested against Groq, then encrypted with AES-256-GCM. An HMAC fingerprint catches
  duplicates. The key is never returned or logged; at most its last four characters are shown.
- The donor gets a removal token once. Only its hash is stored.
- A shared Redis counter rotates keys across instances. A rate-limited key rests for the time Groq asks, per
  model. A key Groq rejects is paused and skipped.
- One stage makes at most 6 Groq attempts, and starts no new ones after 45 seconds.
- `GET /api/pool/health` returns totals only.

## How it is built

| Path | Purpose |
|---|---|
| `app.py` | Routes, input checks, error handling |
| `config.py`, `src/models.py` | Settings, and every model id |
| `src/stages.py`, `src/llm.py` | Prompts and schemas, model calls with failover |
| `src/keypool.py`, `src/donations.py`, `src/vault.py`, `src/storage.py` | Key pool |
| `src/ats.py`, `src/keywords.py`, `src/guard.py` | Fixed-rule scoring and honesty checks |
| `src/docx_editor.py`, `src/pdf_editor.py`, `src/documents.py`, `src/exports.py` | Documents |
| `public/static`, `templates` | Interface: plain HTML, CSS and JavaScript modules. See [DESIGN.md](DESIGN.md). |

The browser calls each stage separately: `/api/parse`, then `/api/stage/ats`, `research`, `score`, `gaps` and
`suggestions` in parallel, then `cover-letter` and `interview` on request. The server stores no resumes.

## Deploy on Vercel

Vercel detects the Flask app in `app.py` and serves `public/` from its CDN. `vercel.json` sets a 60 second limit.
Set the variables above, add an Upstash Redis database, and deploy.

## Licence

MIT, see [LICENSE](LICENSE). Archivo and Source Serif 4 are under the SIL Open Font License; their licences are in
`public/static/fonts`.
