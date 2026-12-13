# Talent Market Scout

A LangGraph agent that turns a hiring request ("Data Analyst, Bangalore") into a short market brief built from live Adzuna postings. It covers how many relevant jobs are open, what they pay, which skills employers ask for and how hard the role is likely to be to fill. The agent asks the user to clarify vague requests, lets them approve or edit the search plan, widens the search when results are thin, and writes the brief as JSON and Markdown.

Live demo: https://talent-market-scout-617z.onrender.com (needs an access code; the free instance sleeps when idle, so the first load can take about a minute).

Two real runs are in `samples/` (a clear request and an ambiguous one), each with the brief, the questions asked, and the postings behind every number.

## Setup

Python 3.11+ (developed on 3.14).

```
python -m venv .venv
.venv\Scripts\activate        # source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env`:

| Variable | Where to get it |
|---|---|
| `GOOGLE_API_KEY` | https://aistudio.google.com/apikey |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | https://developer.adzuna.com/signup (free) |
| `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL` | optional, default `gemini-2.5-flash` and `gemini-3.5-flash-lite` |
| `GEMINI_RPM` | optional, model requests per minute for the whole process, default 10 (free tier allows about 15 per model) |
| `ACCESS_CODE` | optional; when set, the web UI asks for this code before starting a run |

## Running it

Interactive terminal app:

```
python scout.py
```

It opens with a short animation, then gives you a prompt. Type a role and a location (`Data Analyst, Bangalore` or `nurse in Leeds`). Each step of the graph is printed as it finishes, the questions and the search plan are asked inline, and the brief is rendered at the end. Commands such as `/currency INR`, `/auto`, `/save DIR`, `/json` and `/quit` are listed under `/help`. Use `--no-intro` to skip the animation and `--auto` to approve plans without asking. Detailed logs go to `scout.log`.

One-shot CLI, for scripts and for regenerating the samples. It pauses in the terminal for questions and plan approval:

```
python cli.py "Data Analyst" "Bangalore"
python cli.py "Engineer" "Texas" --save samples/my_run
python cli.py "Nurse" "Leeds" --currency GBP --yes      # --yes approves the plan without asking
```

Other options are `--seniority`, `--work-mode remote|hybrid|onsite`, `--details "..."` and `--user <id>`, which picks whose saved preferences to use. `--save DIR` writes `brief.json`, `brief.md`, `transcript.md` and `postings.json`.

Web UI:

```
uvicorn app:app --port 8000
```

Then open http://localhost:8000. The page shows the clarifying questions and the search plan as forms, and renders the brief when the run finishes. A run takes one to two minutes.

## Deployment

The web UI is set up for Render's free tier. `render.yaml` describes one Docker web service built from the `Dockerfile`. In Render, choose New, then Blueprint, and point it at this repository. It asks for `GOOGLE_API_KEY`, `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`, and generates an `ACCESS_CODE`, so the hosted demo only starts runs for people who have the code. Paused runs live in memory, so the service runs as a single process. A free service sleeps after 15 minutes without traffic, takes about a minute to wake, and drops any run that was waiting for an answer.

## Tests

Tests for the deterministic parts (salary normalization, skill merging, dedupe, stats):

```
pip install pytest
pytest
```

## How it works

```mermaid
flowchart TD
    START --> intake
    intake -->|unclear| clarify
    clarify -->|answers| intake
    intake -->|clear| plan_search
    plan_search --> review_plan
    review_plan --> fetch
    fetch -->|too few, attempts left| broaden
    broaden --> fetch
    fetch -->|enough or out of attempts| analyze_batch
    fetch -->|no postings| merge
    analyze_batch --> merge
    merge --> write_brief
    write_brief --> END
```

| Node | What it does |
|---|---|
| `intake` | LLM structured output (`Intake`) normalises the request, fills in the Adzuna country code and decides whether it is clear. Loads or saves the currency preference in the LangGraph Store. |
| `clarify` | `interrupt()` with 1-3 questions; resumed with `Command(resume=[answers])`. Goes back to `intake`, which re-checks. After two rounds it proceeds with its best reading and records the assumption. |
| `plan_search` | LLM writes a `SearchPlan` (title variants, country, location, days, target). Code forces the plan to stay on the requested country. |
| `review_plan` | Second `interrupt()`. The user approves or overrides titles, location or age; edits are validated against `SearchPlan`. |
| `fetch` | Gemini is bound to the `search_jobs` tool and decides which calls to make for the plan. Results are deduplicated and filtered to postings whose title matches the role. |
| `broaden` | LLM widens the plan (more titles, wider location, older postings). The fetch/broaden loop runs at most three fetches. |
| `analyze_batch` | Fanned out with `Send`, 50 postings per batch, in parallel. Extracts skills, seniority and a relevance flag per posting id. |
| `merge` | Plain Python. Drops irrelevant postings and computes volume, recency, top employers, salary median and IQR, pay disclosure rate, skill counts and seniority mix. |
| `write_brief` | Turns the stats into numbered facts, each with a posting count and confidence. The LLM writes the summary, insight wording, job title, lead skills and outlook from those facts. Code attaches all numbers. |

State (`src/state.py`) is a `TypedDict`. List fields that several nodes or parallel branches write to (`qa`, `extractions`, `errors`, `assumptions`, `fetch_log`) use an `operator.add` reducer so updates append rather than overwrite. Runs are checkpointed with `InMemorySaver` keyed by `thread_id`, which is what lets a paused run resume. Preferences live in a `SqliteStore` (`.scout_store.db`) so they survive restarts.

### Keeping numbers honest

The model never produces a statistic. `merge` computes everything. `write_brief` gives the model a list of facts, and the model has to cite a fact id for every insight. Afterwards the code:

- takes each insight's posting count and confidence from the cited fact and drops insights citing unknown ids;
- replaces an insight's text with the raw fact statement if the text contains a number the fact does not;
- re-asks once if the summary contains a number that appears in no fact;
- builds the salary band from the computed IQR, and keeps only lead skills that are in the computed skill list.

`postings.json` in each sample lists every analysed posting with its Adzuna URL, salary fields, relevance verdict and extracted skills, so any count in the brief can be recomputed.

### Confidence and outlook

Confidence comes from the number of postings behind a fact: high at 30 or more, medium at 10 to 29, low under 10. Around 30 is where a median or a share stops moving much when a few postings are added or removed. Two caps apply. Salary facts are capped at medium when fewer than 20% of postings state pay, because the disclosing minority may not be typical. A skill fact is capped by how many postings name that skill. Adzuna's total-match count is never rated above medium because it is a keyword match.

The model chooses the hiring outlook (Favourable, Competitive, Hard to fill) from the facts and must give a one-line reason. If no postings were found, the code sets "Insufficient data" and skips the model, since any rating would be invented.

### Salary handling

- Adzuna marks salaries it estimated itself (`salary_is_predicted=1`). These are excluded, so the disclosure rate counts only pay stated in the ad.
- The midpoint of min and max is annualised by per-currency cut-offs. In USD, under 200 is read as hourly (x 2080) and under 15,000 as monthly (x 12). INR uses 2,000 and 200,000. The full table is in `src/analysis.py`.
- Figures stay in the posting country's currency. There is no FX conversion, and the brief says so when the user asked for a different currency.

### Failure handling

- Adzuna: 429s, 5xx responses and timeouts are retried with exponential backoff (4 attempts). Other errors, missing keys and unsupported countries come back to the model as a tool error and are listed in the brief's run notes. Nothing is substituted for missing results.
- LLM: each structured call retries once on malformed or missing output, then falls back to a second model from a different family, because Gemini free-tier quotas are per model. A failed extraction batch is recorded and the run continues without it. A failure elsewhere stops the run with a clear message (a 502 in the web UI).
- More than 300 matching postings: the 300 most recent are analysed and the brief says so.

## Known limitations

- **Short descriptions.** Adzuna's API returns only about the first 500 characters of each description, often company boilerplate. In the samples, only 10 of 61 (Bangalore) and 40 of 241 (Austin) postings named any skill. Skill rankings are therefore thin and mostly rated medium or low.
- **No supply data.** The outlook rests on demand-side signals only (posting volume, recency, employer count, pay). It cannot see how many candidates exist.
- **Period heuristics.** The hourly/monthly/annual cut-offs are guesses per currency. A senior contractor on a high hourly rate, or an Indian posting quoting monthly pay above 2 lakh, will be misread.
- **Fixed alias table.** Skill merging uses a hand-written alias table plus punctuation folding. Variants not in the table (e.g. "MS-Excel 365") stay separate.
- **Title filter blind spots.** The filter needs every word of a search variant in the posting title. That drops some relevant ads with unusual titles and keeps some adjacent ones. The LLM relevance check catches only part of it.
- **Run-to-run variation.** The title variants are chosen by the model, so two runs of the same request can search slightly different titles. The plan approval step exists partly for this.
- **Messy employer names.** Adzuna returns company names as posted, so staffing agencies appear as employers and the same company can show up under two spellings.
- **Rate limits.** Gemini's free tier caps requests per minute (about 15 per model) and per day (as low as 20 for some models). A full run makes 5 to 15 calls. A shared limiter (`GEMINI_RPM`, default 10) paces calls so the parallel batches do not burst past the per-minute cap, at the cost of slower runs on big searches. The daily cap still runs out after a heavy day of testing; switch `GEMINI_MODEL` to another model when it does.
- **In-memory checkpoints.** A paused run does not survive a server restart. A SQLite checkpointer would fix that.

## Layout

```
scout.py            interactive terminal app
cli.py              one-shot terminal runner
app.py              FastAPI app for the web UI
Dockerfile          image for the hosted web UI
render.yaml         Render service definition
static/             page, script and styles
src/graph.py        graph wiring, checkpointer and store
src/nodes.py        node functions and routing
src/state.py        graph state
src/schemas.py      Pydantic models for LLM output and the brief
src/prompts.py      system prompts
src/tools.py        Adzuna client, search_jobs tool, dedupe
src/analysis.py     salary, skills, stats, confidence, facts
src/report.py       Markdown rendering
src/llm.py          Gemini models, retry and fallback
tests/              unit tests
samples/            two real runs
WRITEUP.md          one-page design write-up
```
