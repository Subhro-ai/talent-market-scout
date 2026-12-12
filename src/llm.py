import os

from google.genai.errors import APIError
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from pydantic import ValidationError

# What a model call can raise once retries and the fallback are exhausted.
LLM_ERRORS = (ChatGoogleGenerativeAIError, APIError, OutputParserException, ValidationError, ValueError)


def chat(model: str | None = None) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash"),
        temperature=0,
        timeout=90,
        max_retries=2,
    )


def fallback_chat() -> ChatGoogleGenerativeAI:
    # gemini-2.5 models ignore temperature and warn if it is set.
    return ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash"),
        timeout=90,
        max_retries=2,
    )


def _require(result):
    # with_structured_output can return None when the model answers in prose
    # instead of the schema; raising lets with_retry and the fallback kick in.
    if result is None:
        raise ValueError("model returned no structured output")
    return result


def structured(schema) -> Runnable:
    """Schema-bound model: one retry on malformed output, then the fallback model."""
    primary = (chat().with_structured_output(schema) | RunnableLambda(_require)).with_retry(
        stop_after_attempt=2
    )
    fallback = fallback_chat().with_structured_output(schema) | RunnableLambda(_require)
    return primary.with_fallbacks([fallback])
