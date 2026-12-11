import json
import logging

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.types import interrupt

from src import prompts
from src.analysis import title_matches
from src.llm import chat, structured
from src.schemas import Broadening, Intake, SearchPlan
from src.state import ScoutState
from src.tools import dedupe_postings, search_jobs

log = logging.getLogger(__name__)

MAX_CLARIFY_ROUNDS = 2
MIN_POSTINGS = 30
MAX_FETCHES = 3
MAX_TOOL_CALLS = 8


def _request_text(state: ScoutState) -> str:
    lines = [f"Request: {state['request'].model_dump_json(exclude_none=True)}"]
    for qa in state.get("qa", []):
        lines.append(f"Q: {qa['question']}\nA: {qa['answer']}")
    return "\n".join(lines)


def intake(state: ScoutState) -> dict:
    """Normalise the request and decide whether to ask the user anything."""
    result: Intake = structured(Intake).invoke(
        [SystemMessage(prompts.INTAKE), HumanMessage(_request_text(state))]
    )
    rounds = state.get("clarify_rounds", 0)
    questions = [] if result.is_clear else result.questions[:3]
    assumptions = list(result.assumptions)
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
    answers = interrupt({"questions": questions})
    if isinstance(answers, str):
        answers = [answers]
    answers = list(answers) + [""] * (len(questions) - len(answers))
    qa = [{"question": q, "answer": (a or "").strip() or "(no answer)"} for q, a in zip(questions, answers)]
    return {"qa": qa, "clarify_rounds": state.get("clarify_rounds", 0) + 1, "questions": []}


def plan_search(state: ScoutState) -> dict:
    plan: SearchPlan = structured(SearchPlan).invoke(
        [SystemMessage(prompts.PLAN), HumanMessage(_request_text(state))]
    )
    log.info("plan: %s", plan.model_dump())
    return {"plan": plan}


def _tool_summary(result: dict) -> str:
    if result.get("error"):
        return f"error: {result['error']}"
    titles = sorted({p["title"] for p in result["postings"]})[:8]
    return f"{len(result['postings'])} postings returned, {result['total_available']} available. Sample titles: {titles}"


def fetch(state: ScoutState) -> dict:
    """Let the model call search_jobs for the plan, then dedupe and keep postings whose title fits."""
    plan = state["plan"]
    model = chat().bind_tools([search_jobs])
    messages = [SystemMessage(prompts.FETCH), HumanMessage(f"Search plan: {plan.model_dump_json()}")]
    found, errors, calls = [], [], 0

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
                if result.get("error"):
                    errors.append(f"{call['args'].get('what')}: {result['error']}")
                found.extend(result["postings"])
            messages.append(ToolMessage(_tool_summary(result), tool_call_id=call["id"]))

    if calls == 0:
        log.warning("model made no tool calls; running the plan titles directly")
        for title in plan.titles:
            result = search_jobs.invoke(
                {"what": title, "country": plan.country, "where": plan.where, "max_days_old": plan.max_days_old}
            )
            if result.get("error"):
                errors.append(f"{title}: {result['error']}")
            found.extend(result["postings"])

    pool = dedupe_postings(state.get("postings", []) + found)
    titles = list(plan.titles) + [state["request"].role]
    relevant = [p for p in pool if title_matches(p["title"], titles)]
    attempt = state.get("fetch_attempts", 0) + 1
    log.info("fetch %d: %d raw, %d after dedupe, %d with matching titles", attempt, len(found), len(pool), len(relevant))
    return {"postings": relevant, "fetch_attempts": attempt, "fetch_errors": errors}


def route_after_fetch(state: ScoutState) -> str:
    if len(state.get("postings", [])) >= MIN_POSTINGS or state["fetch_attempts"] >= MAX_FETCHES:
        return "analyze"
    return "broaden"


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
        "assumptions": [f"Only {found} relevant postings on attempt {state['fetch_attempts']}; {result.change}"],
    }
