# Resume Optimizer

Get your resume back with suggestions pencilled in for one job. Ink the ones you like, rub out the rest, and
download it with its original formatting. Pencil never goes into your file.

**Ideated by [Fredrick Xavier](https://www.linkedin.com/in/fredrickxavier).**
Built by [EdenCORP](https://github.com/EdenCorporations).
Source: [github.com/EdenCorporations/resume-optimizer](https://github.com/EdenCorporations/resume-optimizer)

## What it does

- **Edits you decide on, line by line.** Suggestions sit under the line they are about, with the job's own sentence
  beside them and a note of where each new word came from. Ink it, rub it out, or write your own. There is no "accept all".
- **Keeps your formatting.** DOCX and PDF files are edited in place. If an edit cannot be placed safely it is reported,
  and a plain DOCX or PDF copy is offered. New lines go into a DOCX. A PDF has no room for them, so they go into the plain copy.
- **What a parser reads.** Your file beside the text our own parser gets from it, in its order, with lost contact details,
  mixed-up columns and unreadable parts marked. It is not the reading of any named tracking system.
- **Strengthen a line.** It asks one to three short questions about scale, result or tools, then rewrites from your answers
  and your resume only. Guesses ("maybe 40") and denials ("I didn't use Python") are not used as facts.
- **Is this true of you?** For each term the job wants and your resume lacks: a yes lets you write the line yourself, a no
  keeps it out and adds it to your interview page.
- **No blanks get out.** A resume or letter that still has "X%", "N+" or "[company]" in it cannot be downloaded.
- **One resume, several jobs.** Compares up to three job descriptions by keyword coverage and gaps. Code does the
  counting, so it costs no model calls.
- **Early career mode.** Projects, coursework and internships count as experience, one short page is fine, and the advice
  changes to match.
- **Marks that explain themselves.** Fixed rules check the file and say what to fix. A model scores skills, experience and
  impact, with reasons, and those are labelled as opinion. If scoring fails, it says so.
- **Cover letter and interview notes.** A letter starts in pencil too, and only downloads once you ink it.
- **Named versions and past checks**, in your browser only, with delete buttons. Reopen one, or start another job from it.
- **Works when the model is busy.** The file check, parser reading, word list and comparison need no model. For the rest you
  can wait or use your own Groq key for the session.

### Honesty checks

Prompts ask the model not to invent anything, and `src/guard.py` checks every answer. A suggestion is thrown out if it:

- changes a line that is not in the resume, or a name, heading, job title or date
- adds a number, skill, credential or claim of more responsibility
- drops a limit you wrote ("helped with", "class project", "about 40")
- changes what a figure means ("by 9%" to "over 9%")
- says something the line does not ("loyalty emails" to "loyalty promotions by email")

A bullet may only use facts from that bullet, so a skill cannot move from one job to another. The page lists every refused
suggestion with its reason. These rules drop some harmless rewording, on purpose, and they still cannot catch everything:
they compare words, not truth. Read each line before you ink it.

### Link to it with a job title

`https://your-site/?job_title=Data%20Analyst` fills in the job title. It is treated as untrusted: one line of plain text, 120
characters at most, web addresses and markup refused, escaped on the page, and marked "came from the link". Nothing else can be
filled in and nothing starts by itself.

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

Tests use no outside network:

```bash
python -m pytest                                        # everything
python -m pytest --ignore=tests/test_browser.py         # without a browser, a few seconds
SHOTS=.scratch/shots python -m pytest tests/test_browser.py   # also saves screenshots at 375, 768 and 1440 px
```

The browser tests need Chromium once: `playwright install chromium`. They are skipped without it.

## Environment variables

| Variable | Needed for | Notes |
|---|---|---|
| `GROQ_API_KEY` | Analysis | The owner's key, used for every visitor. Without it, visitors need their own. |
| `DONATIONS_ENABLED` | Donated keys | Off unless `1`, `true`, `yes` or `on`. Read [Donated keys](#donated-keys) first. |
| `KEY_ENCRYPTION_SECRET` | Donated keys | At least 32 characters. Changing it makes stored keys unreadable. |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | Donated keys, shared limits | `KV_REST_API_URL` and `KV_REST_API_TOKEN` also work. |
| `AI_GATEWAY_API_KEY` | Optional | Vercel AI Gateway, used when every Groq key fails. |
| `OPENROUTER_API_KEY` | Optional | Tried first for reading scans. |
| `BRAVE_API_KEY`, `FIRECRAWL_API_KEY` | Optional | Company research. DuckDuckGo is the fallback. |
| `GROQ_MODELS`, `GROQ_VISION_MODELS`, `AI_GATEWAY_MODELS`, `OPENROUTER_MODELS` | Optional | Comma-separated overrides of `src/models.py`. |
| `MAX_UPLOAD_BYTES`, `MAX_PAGES` | Optional | Default 4 MB and 8 pages. |

Without Redis, rate limits are counted per server instance.

## Donated keys

**Off by default.** Groq's Acceptable Use Policy forbids going beyond rate limits by "orchestrating usage between multiple
organizations", which is what a pool of donated keys does. Get Groq's agreement before setting `DONATIONS_ENABLED`.

While it is off:

- the donation form is not shown, and `POST /api/keys/donate` answers 403
- only the owner's key is used, even if donated keys are still stored
- `/keys` explains how to use your own key for the session
- a removal token still deletes its key. Keep Redis and `KEY_ENCRYPTION_SECRET` configured for that

While it is on, Redis and the secret are required in production, and:

- A key is checked for format, tested against Groq, then encrypted with AES-256-GCM. An HMAC fingerprint catches
  duplicates. The key is never returned or logged; at most its last four characters are shown.
- The donor gets a removal token once. Only its hash is stored.
- A shared Redis counter rotates keys across instances. A rate-limited key rests for the time Groq asks, per
  model. A key Groq rejects is paused and skipped.

In both cases one stage makes at most 6 Groq attempts and starts no new ones after 45 seconds, and
`GET /api/pool/health` returns totals only.

## How it is built

| Path | Purpose |
|---|---|
| `app.py` | Routes, input checks, error handling |
| `config.py`, `src/models.py` | Settings, and every model id |
| `src/stages.py`, `src/llm.py` | Prompts and schemas, model calls with failover |
| `src/keypool.py`, `src/donations.py`, `src/vault.py`, `src/storage.py` | Key pool |
| `src/ats.py`, `src/keywords.py`, `src/compare.py` | Fixed-rule marks, career stage, job comparison |
| `src/guard.py`, `src/wording.py`, `src/placeholders.py` | Honesty checks, where words came from, blanks |
| `src/reading.py` | What a parser reads |
| `src/docx_editor.py`, `src/pdf_editor.py`, `src/documents.py`, `src/exports.py` | Documents |
| `public/static`, `templates` | Interface: plain HTML, CSS and JavaScript modules. See [DESIGN.md](DESIGN.md). |

The browser calls each stage separately: `/api/parse`, then `/api/reading` and `/api/stage/ats`, `research`, `score`, `gaps`
and `suggestions` in parallel. `/api/compare`, `questions`, `strengthen`, `cover-letter` and `interview` run on request. The
server stores no resumes.

## Deploy on Vercel

Vercel detects the Flask app in `app.py` and serves `public/` from its CDN. `vercel.json` sets a 60 second limit.
Set the variables above, add an Upstash Redis database, and deploy.

## Licence

MIT, see [LICENSE](LICENSE). Besley, Cabin and Carlito are under the SIL Open Font License; their licences are in
`public/static/fonts`.
