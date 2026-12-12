import json
import logging
import re
from datetime import datetime, timezone
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore
from langgraph.types import Send, interrupt
from pydantic import ValidationError

from src import prompts
from src.analysis import build_facts, compute_stats, title_matches
from src.llm import LLM_ERRORS, structured, with_tools
from src.report import to_markdown
from src.schemas import (
    QA, BatchExtraction, Brief, BriefDraft, Broadening, HiringRequest, Insight, InsightDraft, Intake,
    Outlook, Recommendations, RunNotes, SearchPlan,
)
from src.state import ScoutState
from src.tools import ADZUNA_COUNTRIES, dedupe_postings, search_jobs

log = logging.getLogger(__name__)

MAX_CLARIFY_ROUNDS = 2
MIN_POSTINGS = 30
MAX_FETCHES = 3
MAX_TOOL_CALLS = 8
BATCH_SIZE = 50
# Beyond this many postings the extra batches cost LLM calls without moving the
# medians or skill ranking much; the most recent postings are kept.
MAX_ANALYSE = 300


def _request_text(state: ScoutState) -> str:
    lines = [f"Request: {state['request'].model_dump_json(exclude_none=True)}"]
    for qa in state.get("qa", []):
        lines.append(f"Q: {qa['question']}\nA: {qa['answer']}")
    return "\n".join(lines)


def intake(state: ScoutState, config: RunnableConfig, *, store: BaseStore) -> dict:
    """Normalise the request and decide whether to ask the user anything."""
    namespace = ("prefs", config["configurable"].get("user_id", "default"))
    request = state["request"]
    assumptions = []
    # Only the first pass sees the user's own input; after a clarify round the
    # request holds model-filled fields, and an inferred currency is not a preference.
    if not state.get("clarify_rounds"):
        if request.currency:
            store.put(namespace, "currency", {"value": request.currency.upper()})
        elif saved := store.get(namespace, "currency"):
            request = request.model_copy(update={"currency": saved.value["value"]})
            state = {**state, "request": request}
            assumptions.append(f"Currency {request.currency} taken from your saved preference.")

    result: Intake = structured(Intake).invoke(
        [SystemMessage(prompts.INTAKE), HumanMessage(_request_text(state))]
    )
    rounds = state.get("clarify_rounds", 0)
    questions = [] if result.is_clear else result.questions[:3]
    assumptions += result.assumptions
    if questions and rounds >= MAX_CLARIFY_ROUNDS:
        assumptions.append(
            f"Request was still ambiguous after {rounds} rounds of questions; searched with the best reading: "
            f"'{result.request.role}' in '{result.request.location}'."
        )
        questions = []
    log.info("intake: clear=%s questions=%d (%s)", not questions, len(questions), result.reason)
    return {"request": result.request, "questions": questions, "assumptions": assumptions}


def route_after_intake(state: ScoutState) -> str:
    return "clarify" if state.get("questions") else "plan_search"


def clarify(state: ScoutState) -> dict:
    # interrupt() raises on the first pass; on resume the node runs again from
    # the top and interrupt() returns the value passed in Command(resume=...).
    questions = state["questions"]
    answers = interrupt({"kind": "questions", "questions": questions})
    if isinstance(answers, str):
        answers = [answers]
    answers = list(answers) + [""] * (len(questions) - len(answers))
    qa = [{"question": q, "answer": (a or "").strip() or "(no answer)"} for q, a in zip(questions, answers)]
    return {"qa": qa, "clarify_rounds": state.get("clarify_rounds", 0) + 1, "questions": []}


def plan_search(state: ScoutState) -> dict:
    req = state["request"]
    plan: SearchPlan = structured(SearchPlan).invoke(
        [SystemMessage(prompts.PLAN), HumanMessage(_request_text(state))]
    )
    notes = []
    # The planner has been seen swapping an unsupported city for a supported one
    # (Dhaka -> London). Searching somewhere else is worse than reporting no data.
    if req.country and plan.country.lower() != req.country.lower():
        notes.append(f"Planner proposed {plan.where or plan.country}; kept the requested location {req.location}.")
        plan = plan.model_copy(update={"country": req.country.lower(), "where": req.location})
    if plan.country.lower() not in ADZUNA_COUNTRIES:
        notes.append(f"Adzuna has no listings for country '{plan.country}', so no postings could be fetched.")
    log.info("plan: %s", plan.model_dump())
    return {"plan": plan, "assumptions": notes}


def review_plan(state: ScoutState) -> dict:
    """Pause so the user can approve the plan or override some of its fields."""
    current = state["plan"].model_dump()
    # Resumed with {"edits": {...}}; a bare {} would be read by LangGraph as an
    # empty interrupt-id map and not resume the run at all.
    edits = (interrupt({"kind": "plan", "plan": current}) or {}).get("edits") or {}
    # An empty `where` is a real edit (search the whole country), so only None and [] are dropped.
    edits = {k: v for k, v in edits.items() if k in current and v is not None and v != [] and v != current[k]}
    if not edits:
        return {}
    try:
        edited = SearchPlan(**{**current, **edits})
    except ValidationError as e:
        log.warning("plan edit rejected: %s", e)
        return {"assumptions": [f"Plan edit {edits} was invalid and ignored."]}
    return {"plan": edited, "assumptions": [f"Search plan edited by the user: {edits}."]}


def _tool_summary(result: dict) -> str:
    if result.get("error"):
        return f"error: {result['error']}"
    titles = sorted({p["title"] for p in result["postings"]})[:8]
    return f"{len(result['postings'])} postings returned, {result['total_available']} available. Sample titles: {titles}"


def fetch(state: ScoutState) -> dict:
    """Let the model call search_jobs for the plan, then dedupe and keep postings whose title fits."""
    plan = state["plan"]
    model = with_tools([search_jobs])
    messages = [SystemMessage(prompts.FETCH), HumanMessage(f"Search plan: {plan.model_dump_json()}")]
    attempt = state.get("fetch_attempts", 0) + 1
    found, errors, calls, rows = [], [], 0, []

    def record(args: dict, result: dict) -> None:
        if result.get("error"):
            errors.append(f"{args.get('what')}: {result['error']}")
        found.extend(result["postings"])
        rows.append({
            "attempt": attempt, "what": args.get("what"), "where": args.get("where", ""),
            "country": args.get("country"), "returned": len(result["postings"]),
            "available": result.get("total_available", 0),
        })

    for _ in range(3):
        ai = model.invoke(messages)
        messages.append(ai)
        if not ai.tool_calls:
            break
        for call in ai.tool_calls:
            if calls >= MAX_TOOL_CALLS:
                result = {"error": "tool call limit reached for this fetch", "postings": []}
            else:
                calls += 1
                result = search_jobs.invoke(call["args"])
                log.info("search_jobs %s", json.dumps(call["args"]))
                record(call["args"], result)
            messages.append(ToolMessage(_tool_summary(result), tool_call_id=call["id"]))

    if calls == 0:
        log.warning("model made no tool calls; running the plan titles directly")
        for title in plan.titles:
            args = {"what": title, "country": plan.country, "where": plan.where, "max_days_old": plan.max_days_old}
            record(args, search_jobs.invoke(args))

    pool = dedupe_postings(state.get("postings", []) + found)
    titles = list(plan.titles) + [state["request"].role]
    relevant = [p for p in pool if title_matches(p["title"], titles)]
    assumptions = []
    if len(relevant) > MAX_ANALYSE:
        relevant.sort(key=lambda p: p["created"], reverse=True)
        assumptions.append(f"{len(relevant)} matching postings found; analysed the {MAX_ANALYSE} most recent.")
        relevant = relevant[:MAX_ANALYSE]
    log.info("fetch %d: %d raw, %d after dedupe, %d with matching titles", attempt, len(found), len(pool), len(relevant))
    return {
        "postings": relevant, "fetch_attempts": attempt, "errors": errors,
        "fetch_log": rows, "assumptions": assumptions,
    }


def route_after_fetch(state: ScoutState) -> str | list[Send]:
    postings = state.get("postings", [])
    covered = state["plan"].country.lower() in ADZUNA_COUNTRIES
    if covered and len(postings) < MIN_POSTINGS and state["fetch_attempts"] < MAX_FETCHES:
        return "broaden"
    if not postings:
        return "merge"
    # Fixed-size batches keep each extraction call's output well inside the
    # model's limits, and Send runs them in parallel.
    return [
        Send("analyze_batch", {"batch": postings[i : i + BATCH_SIZE], "request": state["request"]})
        for i in range(0, len(postings), BATCH_SIZE)
    ]


def broaden(state: ScoutState) -> dict:
    found = len(state.get("postings", []))
    result: Broadening = structured(Broadening).invoke(
        [
            SystemMessage(prompts.BROADEN),
            HumanMessage(
                f"{_request_text(state)}\nPrevious plan: {state['plan'].model_dump_json()}\n"
                f"Relevant postings found so far: {found} (need {MIN_POSTINGS})."
            ),
        ]
    )
    log.info("broaden: %s", result.change)
    return {
        "plan": result.plan,
        "assumptions": [f"Only {found} matching postings on attempt {state['fetch_attempts']}, so the search was widened: {result.change}"],
    }


class BatchInput(TypedDict):
    batch: list[dict]
    request: HiringRequest


def analyze_batch(inp: BatchInput) -> dict:
    """Extract skills, seniority and relevance for one batch of postings."""
    batch = inp["batch"]
    listing = "\n\n".join(
        f"id: {p['id']}\ntitle: {p['title']}\ncompany: {p['company']}\ndescription: {p['description'][:700]}"
        for p in batch
    )
    req = inp["request"]
    try:
        result: BatchExtraction = structured(BatchExtraction).invoke(
            [
                SystemMessage(prompts.EXTRACT),
                HumanMessage(f"Requested role: {req.role} ({req.seniority or 'any seniority'}), {req.location}\n\n{listing}"),
            ]
        )
    except LLM_ERRORS as e:
        log.error("batch of %d failed: %s", len(batch), e)
        return {"errors": [f"skill extraction failed for a batch of {len(batch)} postings: {type(e).__name__}"]}
    ids = {p["id"] for p in batch}
    rows = [r.model_dump() for r in result.postings if r.id in ids]
    log.info("batch: %d/%d postings extracted", len(rows), len(batch))
    return {"extractions": rows}


def merge(state: ScoutState) -> dict:
    req = state["request"]
    plan = state.get("plan")
    country = (plan.country if plan else req.country or "").lower()
    stats = compute_stats(state.get("postings", []), state.get("extractions", []), country, req.currency)
    log.info("merge: %d postings analysed, %d with salary", stats["postings_analysed"], stats["salary"]["disclosed"])
    notes = []
    if stats["postings_analysed"] < MIN_POSTINGS:
        notes.append(
            f"Search stopped after {state.get('fetch_attempts', 0)} attempt(s) with {stats['postings_analysed']} relevant "
            f"postings, below the {MIN_POSTINGS} targeted; findings are directional."
        )
    return {"stats": stats, "assumptions": notes}


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _draft_brief(state: ScoutState, facts: list[dict]) -> BriefDraft:
    allowed = set().union(*(_numbers(f["statement"]) for f in facts))
    prompt = [
        SystemMessage(prompts.BRIEF),
        HumanMessage(f"{_request_text(state)}\n\nFacts:\n{json.dumps(facts, indent=1)}"),
    ]
    draft: BriefDraft = structured(BriefDraft).invoke(prompt)
    stray = _numbers(draft.summary) - allowed
    if stray:
        # One corrective round: the model sometimes derives its own percentages.
        log.warning("summary used numbers not in facts: %s", stray)
        prompt.append(HumanMessage(
            f"Your summary used numbers that are not in the facts: {sorted(stray)}. Rewrite it using only fact numbers."
        ))
        draft = structured(BriefDraft).invoke(prompt)
    return draft


def _salary_band(stats: dict) -> str | None:
    sal = stats["salary"]
    if sal["disclosed"] < 3:
        return None
    a = sal["annual"]
    return f"{sal['currency']} {a['p25']:,} to {a['p75']:,} per year (middle 50% of {sal['disclosed']} stated salaries)"


def write_brief(state: ScoutState) -> dict:
    """Have the model write the brief from computed facts, then attach numbers and run notes in code."""
    req, stats, plan = state["request"], state["stats"], state.get("plan")
    searched = (plan.where or "the whole country") if plan else req.location
    facts = build_facts(stats, state.get("fetch_log", []), req.role, searched)
    by_id = {f["id"]: f for f in facts}

    if stats["postings_analysed"] == 0:
        # With no postings any rating or insight would be invented, so the model is skipped.
        errors = state.get("errors", [])
        cause = f" The jobs API reported: {errors[0]}." if errors else ""
        summary = (
            f"No relevant postings were found for {req.role} in {searched}.{cause} "
            "There is no evidence to describe demand, pay or skills for this search."
        )
        drafts, job_title, picked = [InsightDraft(fact_id="volume", text=by_id["volume"]["statement"])], req.role, []
        outlook = Outlook(rating="Insufficient data", reason="No postings were found, so demand cannot be judged.")
    else:
        draft = _draft_brief(state, facts)
        summary, drafts, job_title, picked = draft.summary, draft.insights, draft.job_title, draft.lead_skills
        outlook = Outlook(**draft.outlook.model_dump())

    insights = []
    for d in drafts:
        fact = by_id.get(d.fact_id)
        if not fact:
            continue
        text = d.text if _numbers(d.text) <= _numbers(fact["statement"]) else fact["statement"]
        insights.append(Insight(text=text, confidence=fact["confidence"], postings=fact["postings"], fact_id=fact["id"]))

    known_skills = {s["skill"].lower(): s["skill"] for s in stats["skills"]}
    lead = [known_skills[s.lower()] for s in picked if s.lower() in known_skills]
    lead = lead or [s["skill"] for s in stats["skills"][:5]]

    assumptions = list(state.get("assumptions", []))
    assumptions.append(
        f"Salaries are in {stats['salary']['currency'] or 'local currency'} as posted on Adzuna (no FX conversion); "
        "Adzuna-estimated salaries are excluded; hourly figures are annualised at 2080 hours, monthly at 12 months."
    )
    if req.currency and stats["salary"]["currency"] and req.currency.upper() != stats["salary"]["currency"]:
        assumptions.append(f"Requested currency {req.currency} differs from the posting currency; figures left unconverted.")
    assumptions.append("Hiring outlook rests on demand-side signals only; Adzuna has no candidate supply data.")

    brief = Brief(
        role=req.role,
        location=req.location,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        summary=summary,
        insights=insights,
        recommendations=Recommendations(job_title=job_title, salary_band=_salary_band(stats), lead_skills=lead),
        outlook=outlook,
        run_notes=RunNotes(
            questions=[QA(**qa) for qa in state.get("qa", [])],
            search_titles=plan.titles if plan else [],
            search_location=f"{plan.where or 'whole country'} ({plan.country})" if plan else req.location,
            fetch_attempts=state.get("fetch_attempts", 0),
            postings_fetched=len(state.get("postings", [])),
            postings_analysed=stats["postings_analysed"],
            errors=state.get("errors", []),
            assumptions=assumptions,
        ),
        market_data=stats,
    )
    return {"brief": brief, "markdown": to_markdown(brief)}
