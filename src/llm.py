import os

from google.genai.errors import APIError
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from pydantic import ValidationError

# What a model call can raise once retries and the fallback are exhausted.
LLM_ERRORS = (ChatGoogleGenerativeAIError, APIError, OutputParserException, ValidationError, ValueError)


def chat(fallback: bool = False) -> ChatGoogleGenerativeAI:
    # Primary and fallback are different model families on purpose: Gemini free-tier
    # quotas are per model, so a 429 on one usually leaves the other usable.
    name = (
        os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
        if fallback
        else os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    )
    return ChatGoogleGenerativeAI(model=name, timeout=90, max_retries=2)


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
