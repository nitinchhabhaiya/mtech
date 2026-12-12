# Sales Intelligence Automator

A small web app that researches public company websites and creates structured sales briefs. It accepts website URLs, company names, pasted lists, and CSV files. Results are saved in SQLite and displayed as each lead finishes.

## Project structure

| Path | Purpose |
| --- | --- |
| `app.py` | HTTP server, job API, input parsing, background worker |
| `sales_intel/research.py` | Website resolution, page selection, and text extraction |
| `sales_intel/analysis.py` | LLM request, response validation, B2B evidence check |
| `sales_intel/config.py` | Loads private `.env` settings at startup |
| `sales_intel/store.py` | SQLite persistence |
| `static/index.html` | Web interface |
| `leads.txt` | The 15 leads supplied in the assignment |
| `assignment_results.json` | Live sample run with briefs and per-lead errors |
| `tests/` | Focused automated tests |

## Dependencies and setup

Requires **Python 3.11 or newer** and a chat-completions-compatible LLM endpoint. The only Python package dependency is `certifi`, which supplies trusted CA certificates for HTTPS requests. The default endpoint is OpenAI's chat completions URL. A local compatible endpoint can also be used. Network access is needed to research live websites and, unless the LLM is local, to call the model.

Copy `.env.example` to `.env` if needed, then fill in `LLM_API_KEY` in `.env`. The example sets `LLM_MODEL=gpt-6.2-sol` and the matching OpenAI URL. Do not include PowerShell `$env:` syntax or backslashes before punctuation in this file. The app loads `.env` when it starts; existing shell environment variables take precedence.

From the project directory in PowerShell:

```powershell
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env with your model name and API key.
python app.py
```

Open **http://127.0.0.1:8000**. For a local OpenAI-compatible model, set `LLM_API_URL` to its `/v1/chat/completions` URL and `LLM_MODEL` to its installed model name; `LLM_API_KEY` may be omitted if that server does not require one. Do not commit keys; `.env` is ignored by Git and excluded from the ZIP. Restart the app after changing `.env`. The server binds to localhost by default; set `HOST` and `PORT` if your environment requires a forwarded port, such as Codespaces.

## Using the web interface

1. Paste one lead per line, click **Load assignment leads**, or upload a `.csv` or `.txt` file. CSV files may have a `lead`, `website`, `url`, `company`, or `company_name` header. Otherwise the first column is used.
2. Click **Run analysis**. The page shows progress and each completed brief. A failed lead displays its error without stopping the rest of the batch.
3. Review the source links, especially for company names. Search may select the wrong company if the name is ambiguous. Use **Saved jobs** to reopen results later.

Each brief contains an overview, core product or service, target customer, a Yes/No B2B decision and reason, three sales questions, and source links. Results persist in `data/sales_intel.sqlite3`. The job API is `POST /api/jobs` with JSON `{"leads":"one per line", "upload":"optional CSV or text content", "upload_name":"optional filename"}`, `GET /api/jobs`, and `GET /api/jobs/{id}`. This shape can be called from a CRM integration.

## Assignment sample run

`assignment_results.json` records a live run of all 15 supplied leads using `gpt-6-luna`: 5 briefs completed and 10 leads returned specific errors. The failures include company names that could not be matched to a verified website, a site that blocked automated access, unavailable domains, and a URL that redirected to a different business. The app preserves these failures instead of presenting research from an unrelated company as a valid brief. Live results can change as websites and search results change.

## Qualification rule

**Yes** means that reviewed website text explicitly describes products or services for businesses, organizations, or commercial clients. **No** means the site is consumer focused or the reviewed pages lack clear B2B evidence; the reason should distinguish those cases. A Yes requires a quote that the app verifies against the extracted page text. The quote and source URLs remain visible for human review. This is a lead triage signal, not a final sales decision.

## Design notes

The server creates a job and processes its leads in a background thread, so the page can poll for progress. For a URL, the researcher fetches the home page; for a name, it searches DuckDuckGo Lite results and accepts only domains closely matching the company name. If search is blocked, it tries the exact company-name `.com` domain. It rejects unexpected cross-domain redirects. It then follows up to three same-domain links whose paths suggest About, Services, Products, or commercial customer information. An HTML parser drops scripts, navigation, headers, footers, forms, and repeated lines, then sends bounded text with source URLs to the LLM. SQLite stores each outcome. The separate research, analysis, and storage modules make it straightforward to replace the job runner with a queue or connect the API to a CRM later.

The standard library plus one certificate package keeps setup small and makes the prototype easy to review. The LLM is used only to synthesize the brief and propose questions from website text. The endpoint and model are configurable because access and pricing differ by environment; this prototype does not require a particular paid model. The prompt forbids unsupported facts, demands explicit B2B evidence, and asks for exactly three questions. Code validates the JSON shape, allowed decision values, question count, and an exact website quote for every Yes. Missing details must be marked as not stated. Validation reduces unsupported qualification, though it cannot prove every prose claim is correct.

Some sites block automated requests, render their main content in JavaScript, or have unusual layouts. Those leads fail visibly or produce a limited brief; each lead is isolated so others continue. Name resolution is probabilistic, so the app checks the domain against the company name and requires the supplied city to appear on the site. The UI exposes the selected URL for review. With more time, I would add a browser renderer for JavaScript sites, a stronger company-name resolver with domain confirmation, retry and rate-limit handling, an export button, and a small human-labeled evaluation set for qualification accuracy. The supplied leads are loaded as input data; live analysis requires a configured LLM and internet access.

## Tests

```powershell
python -m unittest discover -s tests -v
```

Tests cover input parsing, text extraction, and rejection of unsupported B2B decisions. They do not call real websites or an LLM.
