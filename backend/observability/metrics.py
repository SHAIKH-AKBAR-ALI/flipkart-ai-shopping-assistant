from collections import defaultdict
from threading import Lock


class MetricsCollector:
    """Thread-safe in-memory operational metrics for LLMOps and observability."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._counters: dict[str, int] = defaultdict(int)
            self._prompt_tokens = 0
            self._completion_tokens = 0
            self._total_cost_usd = 0.0
            self._latencies: dict[str, list[float]] = defaultdict(list)

    def inc(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self._counters[name] += amount

    def record_cache(self, layer: str, *, hit: bool, provider_call_avoided: bool = False) -> None:
        with self._lock:
            self._counters[f"cache.{layer}.{'hit' if hit else 'miss'}"] += 1
            if hit and provider_call_avoided:
                self._counters["cache.provider_calls_avoided"] += 1

    def record_llm(
        self,
        *,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cost_usd: float,
        latency_ms: float,
        retries: int = 0,
        fallback_used: bool = False,
    ) -> None:
        with self._lock:
            self._counters["llm.calls"] += 1
            self._counters[f"llm.provider.{provider}"] += 1
            if retries:
                self._counters["llm.retries"] += retries
            if fallback_used:
                self._counters["llm.fallbacks"] += 1
            self._prompt_tokens += max(0, int(prompt_tokens))
            self._completion_tokens += max(0, int(completion_tokens))
            self._total_cost_usd += max(0.0, float(cost_usd))
            self._latencies["llm.gateway"].append(float(latency_ms))

    def record_latency(self, stage: str, latency_ms: float) -> None:
        with self._lock:
            bucket = self._latencies[stage]
            bucket.append(float(latency_ms))
            if len(bucket) > 500:
                del bucket[:-500]

    def record_error(self, stage: str) -> None:
        with self._lock:
            self._counters["errors.total"] += 1
            self._counters[f"errors.{stage}"] += 1

    def snapshot(self) -> dict:
        with self._lock:
            latency_summary = {}
            for stage, values in self._latencies.items():
                if not values:
                    continue
                latency_summary[stage] = {
                    "count": len(values),
                    "avg_ms": round(sum(values) / len(values), 2),
                    "max_ms": round(max(values), 2),
                }
            hits = sum(v for k, v in self._counters.items() if k.startswith("cache.") and k.endswith(".hit"))
            misses = sum(v for k, v in self._counters.items() if k.startswith("cache.") and k.endswith(".miss"))
            total_cache = hits + misses
            return {
                "counters": dict(self._counters),
                "cache": {
                    "hits": hits,
                    "misses": misses,
                    "hit_rate": round(hits / total_cache, 4) if total_cache else 0.0,
                    "provider_calls_avoided": self._counters.get("cache.provider_calls_avoided", 0),
                },
                "tokens": {
                    "prompt": self._prompt_tokens,
                    "completion": self._completion_tokens,
                    "total": self._prompt_tokens + self._completion_tokens,
                    "estimated_cost_usd": round(self._total_cost_usd, 6),
                },
                "latency_ms": latency_summary,
            }


METRICS = MetricsCollector()
