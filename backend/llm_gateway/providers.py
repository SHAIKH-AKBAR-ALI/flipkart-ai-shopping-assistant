from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


# Approximate USD per 1M tokens (input, output) for cost visibility.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "llama-3.1-8b-instant": (0.05, 0.08),
    "openai/gpt-oss-20b": (0.075, 0.30),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}
DEFAULT_PRICING = (0.20, 0.60)


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    api_key: str
    model: str
    timeout_s: float = 10.0


class LLMResponse(BaseModel):
    provider: str
    model: str
    tier: str = "capable"
    message: dict[str, Any]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    retries: int = 0
    fallback_used: bool = False


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, DEFAULT_PRICING)
    cost = (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000
    return round(cost, 6)


def call_provider(
    client,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    max_tokens: int = 800,
) -> tuple[dict[str, Any], int, int]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_completion_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        payload["parallel_tool_calls"] = False
    response = client.post("chat/completions", json=payload)
    response.raise_for_status()
    data = response.json()
    message = data["choices"][0]["message"]
    usage = data.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or sum(estimate_tokens(str(m.get("content", ""))) for m in messages))
    completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(str(message.get("content") or message.get("tool_calls") or "")))
    return message, prompt_tokens, completion_tokens
