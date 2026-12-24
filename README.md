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
  can wait, or use a key of your own for the session. A step that failed, was limited or was refused says which it was.
- **Runs on lent keys from several companies**, if you switch that on. It finds, tests and replaces models by itself.

### Honesty checks

Prompts ask the model not to invent anything, and `src/guard.py` checks every answer. A suggestion is thrown out if it:

- changes a line that is not in the resume, or a name, heading, job title or date
- adds a number, skill, credential or claim of more responsibility
- drops a limit you wrote ("helped with", "class project", "about 40")
- changes what a figure means ("by 9%" to "over 9%")
- says something the line does not ("loyalty emails" to "loyalty promotions by email")
- loses a skill, tool, number, name or qualification. Reordering a list is fine

A bullet may only use facts from that bullet, so a skill cannot move from one job to another. The page lists every refused
suggestion with its reason. The rules are tuned against the labelled pairs in `tests/rewrites.py`; add to it when you find one
they get wrong. They still drop some harmless rewording and cannot catch everything: they compare words, not truth. Read each
line before you ink it.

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

Tests use no outside network, and every provider is a recorded-style fake:

```bash
python -m pytest                                        # everything, about three and a half minutes
python -m pytest --ignore=tests/test_browser.py         # without a browser, a few seconds
SHOTS=.scratch/shots python -m pytest tests/test_browser.py   # also saves screenshots at 375, 768 and 1440 px
```

The browser tests need Chromium once: `playwright install chromium`. They are skipped without it.

## Environment variables

| Variable | Needed for | Notes |
|---|---|---|
| `GROQ_API_KEY` | Analysis | The owner's key, used for every visitor. Without it, visitors need their own. |
| `DONATIONS_ENABLED` | Lent keys | Off unless `1`, `true`, `yes` or `on`. Read [Lent keys](#lent-keys) first. |
| `KEY_PROVIDERS` | Optional | Companies to take keys from, such as `groq,openai`. Replaces the default list below. |
| `CRON_SECRET` | Daily refresh | At least 16 random characters. Vercel sends it to the cron route. Without it the route refuses everyone. |
| `KEY_ENCRYPTION_SECRET` | Lent keys | At least 32 characters. Changing it makes stored keys unreadable. |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | Lent keys, shared limits | `KV_REST_API_URL` and `KV_REST_API_TOKEN` also work. |
| `AI_GATEWAY_API_KEY` | Optional | Your own Vercel AI Gateway key, used when every other key fails. |
| `OPENROUTER_API_KEY` | Optional | Your own key, tried first for reading scans. Only companies that keep nothing are allowed. |
| `BRAVE_API_KEY`, `FIRECRAWL_API_KEY` | Optional | Company research. DuckDuckGo is the fallback. |
| `GROQ_MODELS`, `GROQ_VISION_MODELS`, `AI_GATEWAY_MODELS`, `OPENROUTER_MODELS` | Optional | Comma-separated overrides of `src/models.py`. |
| `MAX_UPLOAD_BYTES`, `MAX_PAGES` | Optional | Default 4 MB and 8 pages. |

Without Redis, rate limits are counted per server instance.

## Lent keys

**Off by default.** People can lend a key from any company in the first table. The app works out whose key it is, finds models
for it and looks after itself.

Every one of these companies restricts sharing keys in its terms. The page says so above the consent box, and the donor accepts
the risk that their account is limited or closed. **Read the terms yourself, and get agreement where you need it, before you set
`DONATIONS_ENABLED`.**

### Companies

Read in the official documentation on 2026-12-22. "Prompts" is about the kind of account people are likely to lend.

| Company | Default | Costs the donor | Prompts | What its terms say about keys |
|---|---|---|---|---|
| Groq | On | Nothing on the free plan | [Not used for training](https://console.groq.com/docs/your-data) | [No leasing of access, no getting past limits with several organizations](https://console.groq.com/docs/legal/services-agreement) |
| OpenRouter | On | Free models first, then credit | [We ask for companies that keep nothing, on every request](https://openrouter.ai/docs/guides/routing/provider-selection) | [No transferring access, no reselling](https://openrouter.ai/terms) |
| Cerebras | On | Trial credit, then bought credit | [Not kept, not used for training](https://www.cerebras.ai/privacy-policy) | [No transferring keys without written consent](https://www.cerebras.ai/terms-of-service) |
| OpenAI | On | Every request | [Not used for training unless the donor turned on sharing](https://developers.openai.com/api/docs/guides/your-data), which we cannot see | [No transferring keys to a third party](https://openai.com/policies/services-agreement/) |
| Anthropic | On | Every request | [Not used for training](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) | [No reselling, no unauthorised access](https://www.anthropic.com/legal/commercial-terms) |
| Google Gemini | **Off** | Nothing on the free plan | [Free plan: used to improve products, and people may read them](https://aistudio.google.com/docs/terms) | [Keep keys confidential](https://developers.google.com/terms) |
| Together AI | **Off** | Prepaid credit | [Unclear for older accounts](https://docs.together.ai/docs/administration/privacy) | [No transferring or leasing](https://www.together.ai/terms-of-service) |

Mistral is left out: its documentation does not say what its keys look like, so we could not recognise one.

`KEY_PROVIDERS` replaces the default list. Adding Gemini or Together sends people's resumes to accounts where the companies may
use or read them.

### How it works

- **Whose key is it?** `src/providers.py` decides from the format alone. If two companies fit, the donor chooses. A key is never
  tried with several companies, and nobody can give an address of their own.
- **Which models?** Each company's live list is read when a key arrives and once a day. The company's own description decides
  what a model is for, then cautious name rules. A model we cannot place is not used.
- **Are they any good?** A new model gets one short test with an invented resume: valid JSON in our schema, instructions followed,
  under 20 seconds. Results are kept for 30 days, failures for 7. Two tested models per company are enough, so tests stay rare.
- **Which is best?** 0 to 100: preferred family up to 60, JSON schema 15, speed up to 15, room for long resumes 5, not a preview 5.
- **What if one disappears?** It is dropped at once and found again if it returns. If a list cannot be read, the last good one stays.
  If nothing is left, the next request looks for a replacement itself.
- **Money.** Keys that cost nothing go first. Where a company bills, only models up to $0.50 in and $2.00 out per million tokens
  run, which is about one US cent for a long request. Models of unknown price are never used. The donor sees the cost before the
  consent box counts, and sets a daily limit (50 if they leave it empty) that Redis counts atomically before each request.
- **Turns.** Keys take turns across companies and instances. A limited key rests for the time its company asks, per model. An
  account without credit rests for 12 hours. A rejected key is paused. When a company is down, the others go first.
- **Limits.** One stage makes at most 6 attempts and starts no new ones after 45 seconds.
- **Storage.** Keys are encrypted with AES-256-GCM, never returned or logged. The donor gets a removal token once, and only its hash
  is stored. `GET /api/pool/health` returns totals and company names only.

Keys and removal tokens from before there were other companies keep working. They are treated as Groq's.

### The daily refresh

`vercel.json` calls `/api/cron/refresh` once a day, and Vercel adds `Authorization: Bearer <CRON_SECRET>`. If that does not
happen, the next visit to the start page after 26 hours does the same work. A lock in Redis lets only one instance do it.

### While lending is off

- the form is not shown, and `POST /api/keys/donate` answers 403
- only the owner's key is used, even if lent keys are still stored
- `/keys` explains how to use your own key for the session, from the same companies
- a removal token still deletes its key. Keep Redis and `KEY_ENCRYPTION_SECRET` configured for that

The owner's `GROQ_API_KEY` works by itself, with the models in `src/models.py`, whatever else is empty.

## How it is built

| Path | Purpose |
|---|---|
| `app.py` | Routes, input checks, error handling |
| `config.py`, `src/models.py` | Settings, and the model ids chosen by hand |
| `src/stages.py`, `src/llm.py` | Prompts and schemas, model calls with failover |
| `src/providers.py` | One adapter per company: address, key format, models, requests, errors, data use |
| `src/catalog.py`, `src/maintain.py` | Which models work, and keeping that up to date |
| `src/keypool.py`, `src/donations.py`, `src/vault.py`, `src/storage.py` | Keys: turns, limits, lending, encryption, Redis |
| `src/ats.py`, `src/keywords.py`, `src/compare.py` | Fixed-rule marks, career stage, job comparison |
| `src/guard.py`, `src/wording.py`, `src/placeholders.py` | Honesty checks, where words came from, blanks |
| `src/reading.py` | What a parser reads |
| `src/docx_editor.py`, `src/pdf_editor.py`, `src/documents.py`, `src/exports.py` | Documents |
| `public/static`, `templates` | Interface: plain HTML, CSS and JavaScript modules. See [DESIGN.md](DESIGN.md). |

The browser calls each stage separately: `/api/parse`, then `/api/reading` and `/api/stage/ats`, `research`, `score`, `gaps`
and `suggestions` in parallel. `/api/compare`, `questions`, `strengthen`, `cover-letter` and `interview` run on request. The
server stores no resumes.

Two numbers are counted in Redis, by the date in India, without a name, address or resume (`src/counts.py`):
`ro:count:checks:YYYY-MM-DD`, finished suggestions steps, and `ro:count:dept:YYYY-MM:<id>`, departments picked after a download (`POST /api/department`). Neither expires, and no page shows them: read them in Redis.

## Deploy on Vercel

Vercel detects the Flask app in `app.py` and serves `public/` from its CDN. `vercel.json` sets a 60 second limit.
Set the variables above, add an Upstash Redis database, and deploy. The cron job in it runs once a day, which every plan allows.

## Licence

MIT, see [LICENSE](LICENSE). Besley, Cabin and Carlito are under the SIL Open Font License; their licences are in
`public/static/fonts`.
