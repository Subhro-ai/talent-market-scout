import argparse
import json
import logging
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langgraph.types import Command

from src.graph import build_graph
from src.llm import LLM_ERRORS
from src.schemas import HiringRequest


def ask_questions(questions: list[str], transcript: list[str]) -> list[str]:
    print("\nThe request needs clarifying:")
    answers = []
    for q in questions:
        a = input(f"  {q}\n  > ").strip()
        answers.append(a)
        transcript.append(f"Q: {q}\nA: {a or '(no answer)'}")
    return answers


def review_plan(plan: dict, auto: bool, transcript: list[str]) -> dict:
    print("\nSearch plan:")
    for k, v in plan.items():
        print(f"  {k}: {v}")
    transcript.append("Search plan proposed:\n" + json.dumps(plan, indent=2))
    if auto:
        transcript.append("Plan approved (--yes).")
        return {"edits": {}}
    if input("Approve? [Y/n] ").strip().lower() in ("", "y", "yes"):
        transcript.append("Plan approved.")
        return {"edits": {}}
    edits = {}
    titles = input("  titles, comma separated (enter to keep): ").strip()
    if titles:
        edits["titles"] = [t.strip() for t in titles.split(",") if t.strip()]
    where = input("  where (enter to keep, '-' for whole country): ").strip()
    if where:
        edits["where"] = "" if where == "-" else where
    days = input("  max_days_old (enter to keep): ").strip()
    if days.isdigit():
        edits["max_days_old"] = int(days)
    transcript.append(f"Plan edited: {edits}")
    return {"edits": edits}


def save(out_dir: Path, state: dict, transcript: list[str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "brief.json").write_text(state["brief"].model_dump_json(indent=2), encoding="utf-8")
    (out_dir / "brief.md").write_text(state["markdown"], encoding="utf-8")
    (out_dir / "transcript.md").write_text("# Run transcript\n\n" + "\n\n".join(transcript) + "\n", encoding="utf-8")
    keep = ("id", "title", "company", "location", "created", "salary_min", "salary_max", "salary_predicted", "url")
    extracted = {e["id"]: e for e in state.get("extractions", [])}
    postings = [
        {**{k: p[k] for k in keep}, **{k: extracted.get(p["id"], {}).get(k) for k in ("relevant", "skills", "seniority")}}
        for p in state.get("postings", [])
    ]
    (out_dir / "postings.json").write_text(json.dumps(postings, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved to {out_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Talent market brief from live Adzuna postings.")
    parser.add_argument("role")
    parser.add_argument("location")
    parser.add_argument("--details", help="anything else about the role")
    parser.add_argument("--seniority")
    parser.add_argument("--work-mode", choices=["remote", "hybrid", "onsite"])
    parser.add_argument("--currency")
    parser.add_argument("--yes", action="store_true", help="approve the search plan without asking")
    parser.add_argument("--user", default="default", help="user id for remembered preferences")
    parser.add_argument("--save", type=Path, help="directory for brief.json, brief.md, transcript.md, postings.json")
    args = parser.parse_args()

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    request = HiringRequest(
        role=args.role, location=args.location, details=args.details,
        seniority=args.seniority, work_mode=args.work_mode, currency=args.currency,
    )
    transcript = [f"Request: {request.model_dump_json(exclude_none=True)}"]
    graph = build_graph()
    config = {"configurable": {"thread_id": str(uuid.uuid4()), "user_id": args.user}}

    try:
        state = graph.invoke({"request": request}, config)
        while "__interrupt__" in state:
            payload = state["__interrupt__"][0].value
            if payload["kind"] == "questions":
                resume = ask_questions(payload["questions"], transcript)
            else:
                resume = review_plan(payload["plan"], args.yes, transcript)
            state = graph.invoke(Command(resume=resume), config)
    except LLM_ERRORS as e:
        raise SystemExit(f"Model call failed after retries and fallback: {type(e).__name__}: {e}") from e

    print("\n" + state["markdown"])
    if args.save:
        save(args.save, state, transcript)


if __name__ == "__main__":
    main()
