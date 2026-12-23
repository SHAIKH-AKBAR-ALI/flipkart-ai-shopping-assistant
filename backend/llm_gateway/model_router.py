import re
from typing import Literal

from backend.llm_gateway.providers import ProviderConfig


TaskTier = Literal["fast", "capable"]
COMPLEX_SIGNAL = re.compile(r"\b(?:compare|vs\.?|versus|best|recommend|specs?|under|below|budget|emi|offers?)\b", re.I)


def select_model_tier(task: str, *, query: str = "") -> TaskTier:
    """Route lightweight tasks to fast/low-cost models and reasoning/comparisons to capable models."""
    normalized = (task or "").casefold()
    if normalized in {"classification", "rewrite", "routing", "booking"}:
        return "fast"
    if normalized in {"technical", "planning", "comparison", "evaluation"}:
        return "capable"
    if normalized == "sales" and not COMPLEX_SIGNAL.search(query):
        return "fast"
    return "capable"


def build_provider_chain(settings, *, tier: TaskTier = "capable") -> list[ProviderConfig]:
    providers: list[ProviderConfig] = []
    groq_model = settings.groq_fast_model if tier == "fast" and getattr(settings, "groq_fast_model", "") else settings.agent_model
    if settings.groq_api_key or not settings.openai_api_key:
        providers.append(ProviderConfig(
            name="groq",
            base_url="https://api.groq.com/openai/v1/",
            api_key=settings.groq_api_key,
            model=groq_model,
            timeout_s=10.0,
        ))
    if settings.openai_api_key:
        providers.append(ProviderConfig(
            name="openai",
            base_url="https://api.openai.com/v1/",
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            timeout_s=12.0,
        ))
    return providers
