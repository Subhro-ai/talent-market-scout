# Talent Market Scout: write-up

## Architecture

The agent is one LangGraph `StateGraph` with nine nodes. Every routing decision is a conditional edge, not a loop inside a node. There are two routers and one loop back.

- After `intake`: go to `clarify` if there are open questions, else to `plan_search`.
- After `fetch`: go to `broaden` if fewer than 30 matching postings were found and attempts remain. Otherwise fan out to `analyze_batch` with `Send`, one branch per 50 postings, or go straight to `merge` if nothing was found.
- `clarify` always returns to `intake`, so the request is re-checked against the answers rather than trusted blindly.

I split the work by who should do it. The LLM does four things: reading the request, writing a search plan, choosing tool calls, and turning a list of facts into prose and an outlook. It also does per-posting extraction (skills, seniority, relevance), where language understanding is needed. Everything numeric happens in plain Python in `merge` and `analysis.py`: dedupe, salary normalization, medians, shares, counts and confidence levels. This is the main design decision. A brief is only useful to a CSM if every number traces back to postings, and an LLM summarising 200 postings will round, average and invent. So the brief writer only sees numbered facts. It must cite a fact id per insight, and code overwrites counts and confidence and checks the text for stray numbers.

The state is a flat `TypedDict`. Fields written by several nodes or by parallel `Send` branches (`extractions`, `errors`, `assumptions`, `qa`, `fetch_log`) use an append reducer. Everything else is last-write-wins. Pydantic models are used both for LLM output (`Intake`, `SearchPlan`, `BatchExtraction`, `BriefDraft`) and for the final `Brief`. The model's schema (`BriefDraft`) is deliberately smaller than the output schema (`Brief`), so the model cannot fill in fields that code owns, like posting counts, the salary band and run notes.

## Human-in-the-loop

There are two pauses, both using `interrupt()` with a `kind` field so the CLI and web UI know what to render.

1. `clarify` pauses when `intake` judges the request ambiguous: a role spanning job families, a state-versus-city location, or an unsupported country. It asks 1-3 questions. The run resumes with `Command(resume=[answers])` on the same `thread_id`. The `InMemorySaver` checkpointer restores state, and the node re-runs from the top, where `interrupt()` now returns the answers. The node does nothing before `interrupt()`, so re-running it is safe. If answers are still vague, intake picks the most common reading and records it as an assumption. After two rounds it stops asking regardless.
2. `review_plan` pauses with the search plan so the user can approve it or change titles, location or age before any API calls. One detail I hit: resuming with an empty dict does not resume, because LangGraph treats a dict resume value as a map from interrupt ids to values. Approval is therefore sent as `{"edits": {}}`.

A `SqliteStore` remembers the user's currency across runs, keyed by a user id in the config.

## Failure modes (honest)

- **Thin skill evidence.** Adzuna's API returns about 500 characters of each description. In the Bangalore sample only 10 of 61 postings named a skill. The skill table is real but small, and the confidence tags say so. Full descriptions would need scraping the source sites, which I did not do.
- **Planner drift.** In one test the planner added "Business Analyst" to a Data Analyst search, which pulled in ServiceNow and SAP. In another it replaced Dhaka (not covered by Adzuna) with London without saying so. I tightened the prompt for the first and added a code guard for the second. The broaden step later made the same Business Analyst jump, and the market-size insight quoted that broadened count, so both now stick to the role as requested. LLM plans need checking, which is why the plan approval pause exists.
- **Title filter.** Requiring every word of a variant in the title is crude. It misses relevant ads with odd titles and keeps "Software Engineering Manager" for a Software Engineer search. The LLM relevance pass catches some of it.
- **Salary period guesses.** Annualising by per-currency cut-offs will misread outliers, and there is no FX conversion.
- **Outlook is demand-only.** Without supply data the rating is a judgement from volume, recency and employer spread, and the model can be inconsistent between runs on the same data.
- **Quota fragility.** On Gemini's free tier, the Austin sample lost one extraction batch to a 503 from both models. The run completed and the brief lists the error, but those 50 postings contributed no skills. Parallel batches also tripped the free tier's 15 requests a minute, so a shared rate limiter now paces every model call, which makes large searches slower.

## What's next

1. Run the brief writer and extraction against a small set of hand-checked postings, and measure skill-extraction recall and relevance precision instead of eyeballing them.
2. Use posting descriptions from a source that returns full text (or the employer's page where terms allow) to fix the skill-evidence gap.
3. Learn the skill alias table from the data, by embedding and clustering variants, instead of hand-writing it.
4. Use a persistent checkpointer (SQLite or Postgres) so paused runs survive restarts. The hosted demo keeps them in memory, so a restart of the free Render instance drops a run that was waiting for an answer. Stream node progress to the web UI, as the terminal app already does.
5. Add supply-side signals (e.g. candidate profile counts from a talent source) so the outlook rests on more than demand.
