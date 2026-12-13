import argparse
import logging
import math
import os
import sys
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langgraph.types import Command
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from cli import save
from src.graph import build_graph
from src.llm import LLM_ERRORS
from src.schemas import HiringRequest

ACCENT = "#2dd4bf"
TRAIL = ["#2dd4bf", "#14b8a6", "#0f766e", "#134e4a"]
DIM = "grey50"
console = Console(highlight=False)

HELP = """\
Type a role and a location, e.g. `Data Analyst, Bangalore` or `nurse in Leeds`.

| Command | What it does |
|---|---|
| `/currency INR` | prefer a currency (`/currency off` to clear) |
| `/seniority senior` | add a seniority (`off` to clear) |
| `/mode remote` | remote, hybrid or onsite (`off` to clear) |
| `/auto` | toggle approving the search plan without asking |
| `/settings` | show the current settings |
| `/brief` | show the last brief again |
| `/json` | show the last brief as JSON |
| `/save DIR` | save the last run (brief.json, brief.md, transcript.md, postings.json) |
| `/clear` | clear the screen |
| `/quit` | exit |

Detailed logs go to `scout.log`."""


# Blips are (distance from centre as a fraction of the radius, angle in radians):
# job postings lighting up as the sweep passes over them.
BLIPS = [(0.55, 0.9), (0.8, 2.6), (0.35, 3.9), (0.72, 5.1), (0.9, 4.3), (0.45, 1.9)]


def radar(theta: float, width: int = 31, height: int = 15) -> Text:
    cx, cy, radius = width // 2, height // 2, height // 2
    # Terminal cells are about twice as tall as they are wide, so x is halved
    # to keep the ring round.
    blips = {
        (cx + round(2 * f * radius * math.cos(a)), cy - round(f * radius * math.sin(a))): a for f, a in BLIPS
    }
    out = Text()
    for y in range(height):
        for x in range(width):
            dx, dy = (x - cx) / 2, cy - y
            r = math.hypot(dx, dy)
            behind = (theta - math.atan2(dy, dx)) % math.tau
            if (x, y) in blips:
                since = (theta - blips[(x, y)]) % math.tau
                out.append("●", style=f"bold {ACCENT}" if since < 1.2 else "#134e4a")
            elif abs(r - radius) < 0.5:
                out.append("·", style="grey35")
            elif r < radius and behind < 0.8:
                step = min(int(behind / 0.2), 3)
                out.append("•" if step == 0 else "·", style=TRAIL[step])
            elif x == cx and y == cy:
                out.append("+", style="grey50")
            else:
                out.append(" ")
        out.append("\n")
    return out


def intro(model: str) -> None:
    title = "TALENT MARKET SCOUT"
    start, duration = time.monotonic(), 2.4
    with Live(console=console, refresh_per_second=30, transient=True) as live:
        while (t := time.monotonic() - start) < duration:
            typed = int(len(title) * min(1.0, max(0.0, (t - 0.4) / 1.0)))
            side = Text("\n" * 6)
            side.append(title[:typed], style=f"bold {ACCENT}")
            side.append("_" if typed < len(title) and int(t * 6) % 2 == 0 else " ", style=ACCENT)
            if t > 1.5:
                side.append("\nscanning live job postings", style=DIM)
            grid = Table.grid(padding=(0, 4))
            grid.add_row(radar(t * 4.2), side)
            live.update(grid)
            time.sleep(1 / 30)
    welcome(model)


def welcome(model: str) -> None:
    body = Text()
    body.append("* ", style=ACCENT)
    body.append("Talent Market Scout", style="bold")
    body.append("\n\n  Market briefs from live Adzuna postings.\n\n", style="default")
    body.append(f"  model  {model}\n", style=DIM)
    body.append(f"  cwd    {Path.cwd()}", style=DIM)
    console.print(Panel(body, border_style=ACCENT, expand=False, padding=(1, 2)))
    console.print(Text.assemble(("  Try ", DIM), ("Data Analyst, Bangalore", "bold"), ("   /help for commands\n", DIM)))


def parse_request(line: str) -> tuple[str, str] | None:
    if "," in line:
        role, location = line.split(",", 1)
    elif " in " in line.lower():
        cut = line.lower().rindex(" in ")
        role, location = line[:cut], line[cut + 4:]
    else:
        return None
    role, location = role.strip(), location.strip()
    return (role, location) if role and location else None


def step(name: str, message: str, detail: str = "") -> None:
    line = Text("  ")
    line.append("● ", style=ACCENT)
    line.append(f"{name:<14}", style="bold")
    line.append(message)
    if detail:
        line.append(f"  {detail}", style=DIM)
    console.print(line)


def describe(node: str, update: dict | None) -> None:
    update = update or {}
    if node == "intake":
        req = update["request"]
        if update.get("questions"):
            step("intake", "request needs clarifying", f"{len(update['questions'])} question(s)")
        else:
            step("intake", f"{req.role} in {req.location}", f"country {req.country or '?'}")
    elif node == "clarify":
        step("clarify", "answers recorded")
    elif node == "plan_search":
        plan = update["plan"]
        step("plan_search", ", ".join(plan.titles), f"{plan.where or 'whole country'} ({plan.country}), last {plan.max_days_old} days")
    elif node == "review_plan":
        step("review_plan", "plan edited" if update.get("plan") else "plan approved")
    elif node == "fetch":
        for row in update.get("fetch_log", []):
            console.print(Text(f"      search  {row['what']!r} in {row['where'] or row['country']}: "
                               f"{row['returned']} returned, {row['available']} available", style=DIM))
        step("fetch", f"{len(update['postings'])} matching postings", f"attempt {update['fetch_attempts']}")
        for err in update.get("errors", []):
            step("fetch", "search error", err)
    elif node == "broaden":
        step("broaden", "widening the search", update["plan"].where or "whole country")
    elif node == "analyze_batch":
        if update.get("errors"):
            step("analyze_batch", "batch failed", update["errors"][0])
        else:
            step("analyze_batch", f"{len(update.get('extractions', []))} postings read")
    elif node == "merge":
        stats = update["stats"]
        step("merge", f"{stats['postings_analysed']} relevant postings", f"{stats['salary']['disclosed']} state a salary")
    elif node == "write_brief":
        step("write_brief", "brief ready")


def ask_questions(questions: list[str], transcript: list[str]) -> list[str]:
    console.print(Panel("\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1)),
                        title="A few questions before searching", title_align="left",
                        border_style="yellow", expand=False))
    answers = []
    for i, q in enumerate(questions, 1):
        a = console.input(f"  [yellow]{i}[/] > ").strip()
        answers.append(a)
        transcript.append(f"Q: {q}\nA: {a or '(no answer)'}")
    return answers


def review_plan(plan: dict, auto: bool, transcript: list[str]) -> dict:
    table = Table.grid(padding=(0, 2))
    table.add_row(Text("titles", style=DIM), ", ".join(plan["titles"]))
    table.add_row(Text("where", style=DIM), f"{plan['where'] or 'whole country'} ({plan['country']})")
    table.add_row(Text("posted", style=DIM), f"last {plan['max_days_old']} days")
    console.print(Panel(table, title="Search plan", title_align="left", border_style=ACCENT, expand=False))
    transcript.append(f"Search plan proposed: {plan}")
    if auto:
        transcript.append("Plan approved (auto).")
        return {"edits": {}}
    choice = console.input("  Approve? [bold]Enter[/] yes, [bold]e[/] edit > ").strip().lower()
    if choice not in ("e", "edit", "n", "no"):
        transcript.append("Plan approved.")
        return {"edits": {}}
    edits = {}
    titles = console.input("  titles, comma separated (Enter keeps) > ").strip()
    if titles:
        edits["titles"] = [t.strip() for t in titles.split(",") if t.strip()]
    where = console.input("  where ('-' for whole country, Enter keeps) > ").strip()
    if where:
        edits["where"] = "" if where == "-" else where
    days = console.input("  max days old (Enter keeps) > ").strip()
    if days.isdigit():
        edits["max_days_old"] = int(days)
    transcript.append(f"Plan edited: {edits}")
    return {"edits": edits}


class Session:
    def __init__(self, auto: bool):
        self.graph = build_graph()
        self.settings = {"currency": None, "seniority": None, "work_mode": None, "auto": auto}
        self.last: dict | None = None
        self.transcript: list[str] = []

    def run(self, role: str, location: str) -> None:
        s = self.settings
        request = HiringRequest(role=role, location=location, currency=s["currency"],
                                seniority=s["seniority"], work_mode=s["work_mode"])
        config = {"configurable": {"thread_id": str(uuid.uuid4())}}
        transcript = [f"Request: {request.model_dump_json(exclude_none=True)}"]
        payload, started = {"request": request}, time.monotonic()
        console.print()
        while True:
            pause = None
            with console.status(f"[{ACCENT}]working[/]  [grey50]Ctrl+C to cancel[/]", spinner="dots", spinner_style=ACCENT):
                for chunk in self.graph.stream(payload, config, stream_mode="updates"):
                    for node, update in chunk.items():
                        if node == "__interrupt__":
                            pause = update[0].value
                        else:
                            describe(node, update)
            if pause is None:
                break
            if pause["kind"] == "questions":
                payload = Command(resume=ask_questions(pause["questions"], transcript))
            else:
                payload = Command(resume=review_plan(pause["plan"], s["auto"], transcript))
        self.last, self.transcript = self.graph.get_state(config).values, transcript
        console.print(Text(f"\n  done in {time.monotonic() - started:.0f}s\n", style=DIM))
        self.show_brief()

    def show_brief(self) -> None:
        if not self.last:
            console.print("  No run yet.", style=DIM)
            return
        console.print(Panel(Markdown(self.last["markdown"]), border_style="grey35", padding=(1, 2)))
        console.print(Text("  /save DIR to keep this run, /json for the raw brief\n", style=DIM))

    def command(self, line: str) -> bool:
        name, _, arg = line[1:].partition(" ")
        arg = arg.strip()
        off = arg.lower() in ("", "off", "none")
        if name in ("quit", "exit", "q"):
            return False
        if name == "help":
            console.print(Markdown(HELP))
        elif name == "currency":
            self.settings["currency"] = None if off else arg.upper()
            console.print(f"  currency: {self.settings['currency'] or 'local'}", style=DIM)
        elif name == "seniority":
            self.settings["seniority"] = None if off else arg
            console.print(f"  seniority: {self.settings['seniority'] or 'any'}", style=DIM)
        elif name == "mode":
            if not off and arg not in ("remote", "hybrid", "onsite"):
                console.print("  mode must be remote, hybrid or onsite", style="yellow")
            else:
                self.settings["work_mode"] = None if off else arg
                console.print(f"  work mode: {self.settings['work_mode'] or 'any'}", style=DIM)
        elif name == "auto":
            self.settings["auto"] = not self.settings["auto"]
            console.print(f"  approve plans automatically: {'on' if self.settings['auto'] else 'off'}", style=DIM)
        elif name == "settings":
            for k, v in self.settings.items():
                shown = ("on" if v else "off") if isinstance(v, bool) else (v or "-")
                console.print(f"  {k:<10} {shown}", style=DIM)
        elif name == "brief":
            self.show_brief()
        elif name == "json":
            if self.last:
                console.print_json(self.last["brief"].model_dump_json())
            else:
                console.print("  No run yet.", style=DIM)
        elif name == "save":
            if not self.last or not arg:
                console.print("  usage: /save DIR (after a run)", style="yellow")
            else:
                save(Path(arg), self.last, self.transcript)
        elif name == "clear":
            console.clear()
        else:
            console.print(f"  unknown command /{name}, try /help", style="yellow")
        return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Interactive Talent Market Scout.")
    parser.add_argument("--no-intro", action="store_true", help="skip the startup animation")
    parser.add_argument("--auto", action="store_true", help="approve search plans without asking")
    args = parser.parse_args()

    # Piped output on Windows defaults to cp1252, which cannot encode the radar's dots.
    if sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    logging.basicConfig(filename="scout.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    if console.is_terminal and not args.no_intro:
        intro(model)
    else:
        welcome(model)

    session = Session(auto=args.auto)
    while True:
        try:
            line = console.input(f"[bold {ACCENT}]>[/] ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line.startswith("/"):
            if not session.command(line):
                break
            continue
        parsed = parse_request(line)
        if not parsed:
            location = console.input("  Location? > ").strip()
            parsed = (line, location) if location else None
        if not parsed:
            continue
        try:
            session.run(*parsed)
        except KeyboardInterrupt:
            console.print("\n  cancelled", style="yellow")
        except LLM_ERRORS as e:
            console.print(f"\n  model call failed: {type(e).__name__}: {str(e)[:300]}", style="red")
    console.print("  bye", style=DIM)


if __name__ == "__main__":
    main()
