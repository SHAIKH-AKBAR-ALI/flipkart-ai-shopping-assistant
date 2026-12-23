from dataclasses import dataclass
from time import perf_counter, sleep
from typing import Any, Callable

import httpx

from backend.llm_gateway.providers import (
    LLMResponse,
    ProviderConfig,
    call_provider,
    estimate_cost_usd,
    estimate_tokens,
)
from backend.observability import METRICS, trace_span


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 2
    base_delay_s: float = 0.25
    retryable_statuses: tuple[int, ...] = (408, 429, 500, 502, 503, 504)


def _is_retryable(error: httpx.HTTPError, policy: RetryPolicy) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in policy.retryable_statuses
    return isinstance(error, (httpx.TimeoutException, httpx.TransportError))


def invoke_with_fallback(
    providers: list[ProviderConfig],
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tier: str = "capable",
    max_tokens: int = 800,
    retry_policy: RetryPolicy | None = None,
    tracer=None,
    client_factory: Callable[..., Any] = httpx.Client,
    call_fn: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] = sleep,
) -> LLMResponse:
    if not providers:
        raise RuntimeError("No LLM providers configured")
    policy = retry_policy or RetryPolicy()
    last_error: Exception | None = None

    for provider_idx, config in enumerate(providers):
        fallback_used = provider_idx > 0
        retries = 0
        with client_factory(
            base_url=config.base_url,
            headers={"Authorization": f"Bearer {config.api_key}"},
            timeout=config.timeout_s,
        ) as client:
            for attempt in range(policy.max_retries + 1):
                start = perf_counter()
                try:
                    with trace_span(
                        tracer,
                        f"v3.gateway.{config.name}",
                        metadata={"provider": config.name, "model": config.model, "tier": tier, "fallback_used": fallback_used},
                        metric_stage=f"gateway.{config.name}",
                    ) as meta:
                        if call_fn is not None:
                            message = call_fn(client, config.model, messages, tools or [])
                            prompt_tokens = sum(estimate_tokens(str(m.get("content", ""))) for m in messages)
                            completion_tokens = estimate_tokens(str(message.get("content") or message.get("tool_calls") or ""))
                        else:
                            message, prompt_tokens, completion_tokens = call_provider(
                                client, config.model, messages, tools, max_tokens=max_tokens,
                            )
                        latency_ms = round((perf_counter() - start) * 1000, 2)
                        cost_usd = estimate_cost_usd(config.model, prompt_tokens, completion_tokens)
                        meta.update({
                            "retries": retries,
                            "prompt_tokens": prompt_tokens,
                            "completion_tokens": completion_tokens,
                            "total_tokens": prompt_tokens + completion_tokens,
                            "estimated_cost_usd": cost_usd,
                        })
                    METRICS.record_llm(
                        provider=config.name,
                        model=config.model,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        cost_usd=cost_usd,
                        latency_ms=latency_ms,
                        retries=retries,
                        fallback_used=fallback_used,
                    )
                    return LLMResponse(
                        provider=config.name,
                        model=config.model,
                        tier=tier,
                        message=message,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=prompt_tokens + completion_tokens,
                        latency_ms=latency_ms,
                        estimated_cost_usd=cost_usd,
                        retries=retries,
                        fallback_used=fallback_used,
                    )
                except httpx.HTTPError as exc:
                    last_error = exc
                    if attempt < policy.max_retries and _is_retryable(exc, policy):
                        retries += 1
                        sleep_fn(policy.base_delay_s * (2 ** attempt))
                        continue
                    break

    assert last_error is not None
    raise last_error
