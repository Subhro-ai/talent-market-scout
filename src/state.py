import operator
from typing import Annotated, TypedDict

from src.schemas import Brief, HiringRequest, SearchPlan


class ScoutState(TypedDict, total=False):
    request: HiringRequest
    # Questions the intake node wants answered; empty means the request is clear.
    questions: list[str]
    qa: Annotated[list[dict], operator.add]
    clarify_rounds: int
    plan: SearchPlan
    # Deduplicated Adzuna postings, reduced to the fields the analysis uses.
    postings: list[dict]
    fetch_attempts: int
    # One row per search_jobs call: query, returned and Adzuna's total match count.
    fetch_log: Annotated[list[dict], operator.add]
    errors: Annotated[list[str], operator.add]
    # One entry per posting from analyze_batch; parallel Send branches append here.
    extractions: Annotated[list[dict], operator.add]
    stats: dict
    assumptions: Annotated[list[str], operator.add]
    brief: Brief
    markdown: str
