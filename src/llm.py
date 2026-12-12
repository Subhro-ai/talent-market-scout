import os
from functools import cache

from google.genai.errors import APIError
from langchain_core.exceptions import OutputParserException
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from pydantic import ValidationError

# What a model call can raise once retries and the fallback are exhausted.
LLM_ERRORS = (ChatGoogleGenerativeAIError, APIError, OutputParserException, ValidationError, ValueError)


@cache
def _limiter() -> InMemoryRateLimiter:
    # Free-tier Gemini allows about 15 requests per minute per model, and the parallel
    # extraction batches would otherwise burst past it. One limiter shared by every
    # model object keeps the process under the cap, fallback calls included. Built on
    # first use so GEMINI_RPM is read after .env is loaded.
    return InMemoryRateLimiter(
        requests_per_second=int(os.getenv("GEMINI_RPM", "10")) / 60,
        check_every_n_seconds=0.2,
        max_bucket_size=2,
    )


def chat(fallback: bool = False) -> ChatGoogleGenerativeAI:
    # Primary and fallback are different model families on purpose: Gemini free-tier
    # quotas are per model, so a 429 on one usually leaves the other usable.
    name = (
        os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
        if fallback
        else os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    )
    return ChatGoogleGenerativeAI(model=name, timeout=90, max_retries=2, rate_limiter=_limiter())


def with_tools(tools: list) -> Runnable:
    return chat().bind_tools(tools).with_fallbacks([chat(fallback=True).bind_tools(tools)])


def _require(result):
    # with_structured_output can return None when the model answers in prose
    # instead of the schema; raising lets with_retry and the fallback kick in.
    if result is None:
        raise ValueError("model returned no structured output")
    return result


def structured(schema) -> Runnable:
    """Schema-bound model: one retry on malformed output, then the fallback model."""
    primary = (chat().with_structured_output(schema) | RunnableLambda(_require)).with_retry(stop_after_attempt=2)
    fallback = chat(fallback=True).with_structured_output(schema) | RunnableLambda(_require)
    return primary.with_fallbacks([fallback])
