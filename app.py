import html
import logging
import uuid

import markdown
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel

from src.graph import build_graph
from src.llm import LLM_ERRORS
from src.schemas import HiringRequest

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for noisy in ("httpx", "httpx2", "google_genai"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

app = FastAPI(title="Talent Market Scout")
app.mount("/static", StaticFiles(directory="static"), name="static")
# One compiled graph and in-memory checkpointer for the process; each run is a thread_id.
graph = build_graph()


class Resume(BaseModel):
    value: list[str] | dict


def _step(thread_id: str, payload) -> dict:
    config = {"configurable": {"thread_id": thread_id}}
    try:
        state = graph.invoke(payload, config)
    except LLM_ERRORS as e:
        raise HTTPException(502, f"model call failed: {type(e).__name__}: {e}") from e
    if "__interrupt__" in state:
        return {"thread_id": thread_id, "status": "paused", "interrupt": state["__interrupt__"][0].value}
    return {
        "thread_id": thread_id,
        "status": "done",
        "brief": state["brief"].model_dump(),
        # Posting titles and company names are untrusted text, so escape before rendering.
        "html": markdown.markdown(html.escape(state["markdown"], quote=False), extensions=["tables"]),
    }


@app.get("/")
def index():
    return FileResponse("static/index.html")


@app.post("/api/runs")
def start(request: HiringRequest) -> dict:
    return _step(str(uuid.uuid4()), {"request": request})


@app.post("/api/runs/{thread_id}/resume")
def resume(thread_id: str, body: Resume) -> dict:
    if not graph.get_state({"configurable": {"thread_id": thread_id}}).next:
        raise HTTPException(404, "no paused run with that id")
    return _step(thread_id, Command(resume=body.value))
