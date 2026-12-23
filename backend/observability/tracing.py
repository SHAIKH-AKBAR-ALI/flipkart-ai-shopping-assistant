from contextlib import contextmanager
from time import perf_counter
from typing import Any

from backend.observability.metrics import METRICS


ALLOWED_METADATA_KEYS = frozenset({
    "status_code",
    "outcome",
    "stage",
    "specialist",
    "provider",
    "model",
    "tier",
    "retries",
    "fallback_used",
    "cache_layer",
    "cache_hit",
    "input_guard",
    "output_guard",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "estimated_cost_usd",
    "latency_ms",
    "error_type",
    "count",
    "revision",
    "eval_passed",
    "eval_groundedness",
    "eval_relevance",
    "eval_task_completion",
})


def filter_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Allowlist trace metadata so raw prompts, cookies, PII, or secrets are never exported."""
    if not metadata:
        return {}
    return {
        key: value
        for key, value in metadata.items()
        if key in ALLOWED_METADATA_KEYS and value is not None
    }


@contextmanager
def trace_span(tracer, name: str, metadata: dict[str, Any] | None = None, *, metric_stage: str | None = None):
    start = perf_counter()
    safe_meta = filter_metadata(metadata)
    if tracer is None:
        try:
            yield safe_meta
        except Exception:
            METRICS.record_error(metric_stage or name)
            raise
        finally:
            elapsed_ms = round((perf_counter() - start) * 1000, 2)
            METRICS.record_latency(metric_stage or name, elapsed_ms)
        return

    with tracer.start_as_current_observation(as_type="span", name=name) as span:
        level = None
        try:
            yield safe_meta
        except Exception as exc:
            level = "ERROR"
            safe_meta["error_type"] = type(exc).__name__
            METRICS.record_error(metric_stage or name)
            raise
        finally:
            elapsed_ms = round((perf_counter() - start) * 1000, 2)
            safe_meta["latency_ms"] = elapsed_ms
            METRICS.record_latency(metric_stage or name, elapsed_ms)
            update_kwargs: dict[str, Any] = {"metadata": filter_metadata(safe_meta)}
            if level:
                update_kwargs["level"] = level
            span.update(**update_kwargs)
