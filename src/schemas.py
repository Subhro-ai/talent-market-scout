from typing import Literal

from pydantic import BaseModel, Field

Confidence = Literal["high", "medium", "low"]


class HiringRequest(BaseModel):
    role: str
    location: str
    country: str | None = Field(
        None, description="Two-letter Adzuna country code (in, us, gb, ...), lower case."
    )
    seniority: str | None = None
    work_mode: Literal["remote", "hybrid", "onsite"] | None = None
    currency: str | None = Field(None, description="ISO 4217 code, e.g. INR, USD.")
    details: str | None = Field(None, description="Anything else the user said about the role.")


class Intake(BaseModel):
    """The model's reading of the request and whether it is specific enough to search."""

    request: HiringRequest
    is_clear: bool
    questions: list[str] = Field(default_factory=list, max_length=3)
    reason: str = Field(description="One sentence on why the request is or is not clear.")
    assumptions: list[str] = Field(
        default_factory=list, description="Readings you chose where the request or an answer was vague."
    )


class SearchPlan(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=5, description="Job title variants to search.")
    country: str = Field(description="Two-letter Adzuna country code, lower case.")
    where: str = Field(description="Location string for Adzuna; empty string searches the whole country.")
    max_days_old: int = Field(30, ge=1, le=90)
    target_postings: int = Field(100, ge=20, le=400)


class Broadening(BaseModel):
    plan: SearchPlan
    change: str = Field(description="One sentence describing what was widened.")


class PostingExtraction(BaseModel):
    id: str
    relevant: bool = Field(description="False if the posting is a different job than the one requested.")
    skills: list[str] = Field(description="Concrete skills, tools and technologies named in the posting.")
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "unknown"]


class BatchExtraction(BaseModel):
    postings: list[PostingExtraction]


class InsightDraft(BaseModel):
    fact_id: str = Field(description="id of the fact this insight is based on, copied from the facts list.")
    text: str


class OutlookDraft(BaseModel):
    rating: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str = Field(description="One line.")


class Outlook(BaseModel):
    # "Insufficient data" is set only by code when no postings were found; the
    # model can only choose among the three real ratings.
    rating: Literal["Favourable", "Competitive", "Hard to fill", "Insufficient data"]
    reason: str


class BriefDraft(BaseModel):
    """What the model writes. Numbers are attached afterwards from computed stats."""

    summary: str = Field(description="2-3 sentences.")
    insights: list[InsightDraft] = Field(min_length=1, max_length=8)
    job_title: str
    lead_skills: list[str] = Field(max_length=6)
    outlook: OutlookDraft


class Insight(BaseModel):
    text: str
    confidence: Confidence
    postings: int = Field(description="Number of postings behind this insight.")
    fact_id: str


class Recommendations(BaseModel):
    job_title: str
    salary_band: str | None
    lead_skills: list[str]


class QA(BaseModel):
    question: str
    answer: str


class RunNotes(BaseModel):
    questions: list[QA]
    search_titles: list[str]
    search_location: str
    fetch_attempts: int
    postings_fetched: int
    postings_analysed: int
    errors: list[str]
    assumptions: list[str]


class Brief(BaseModel):
    role: str
    location: str
    generated_at: str
    summary: str
    insights: list[Insight]
    recommendations: Recommendations
    outlook: Outlook
    run_notes: RunNotes
    market_data: dict = Field(description="The computed stats every number above comes from.")
