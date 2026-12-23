from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.cache import (
    MemoryTTLBackend,
    RedisCache,
    is_response_cacheable,
    price_cache_key,
    response_cache_key,
    retrieval_cache_key,
)
from backend.config import Settings
from backend.guardrails import SAFE_FALLBACK
from backend.llm_gateway import (
    ProviderConfig,
    RetryPolicy,
    build_provider_chain,
    invoke_with_fallback,
    select_model_tier,
)
from backend.observability import METRICS, filter_metadata, trace_span
from backend.retrieval import active_snapshot, load_index


class FakeSpan:
    def __init__(self, name, records):
        self.name = name
        self.records = records
        self.metadata = {}

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def update(self, *, metadata=None, level=None):
        if metadata:
            self.metadata.update(metadata)
        self.records.append((self.name, dict(self.metadata), level))

    def end(self):
        return None


class FakeTracer:
    def __init__(self):
        self.records = []

    def start_observation(self, *, as_type="span", name=""):
        return FakeSpan(name, self.records)

    def start_as_current_observation(self, *, as_type="span", name=""):
        return FakeSpan(name, self.records)

    def flush(self):
        return None


class LLMOpsTests(unittest.TestCase):
    def setUp(self):
        METRICS.reset()

    def test_model_routing_selects_fast_vs_capable_tiers(self):
        self.assertEqual(select_model_tier("classification"), "fast")
        self.assertEqual(select_model_tier("rewrite"), "fast")
        self.assertEqual(select_model_tier("booking"), "fast")
        self.assertEqual(select_model_tier("sales", query="Samsung Galaxy A55"), "fast")
        self.assertEqual(select_model_tier("sales", query="Best phone under 20000"), "capable")
        self.assertEqual(select_model_tier("technical", query="Compare A55 vs POCO X7"), "capable")
        self.assertEqual(select_model_tier("planning"), "capable")

        settings = Settings(groq_api_key="g-key", openai_api_key="o-key")
        fast_chain = build_provider_chain(settings, tier="fast")
        capable_chain = build_provider_chain(settings, tier="capable")
        self.assertEqual(fast_chain[0].model, settings.groq_fast_model)
        self.assertEqual(capable_chain[0].model, settings.agent_model)
        self.assertEqual(fast_chain[1].name, "openai")

    def test_gateway_retries_transient_errors_and_falls_back_to_secondary_provider(self):
        attempts = []
        sleeps = []

        def transport_handler(request: httpx.Request) -> httpx.Response:
            attempts.append(str(request.url))
            if "groq.com" in str(request.url):
                return httpx.Response(503, request=request, json={"error": "overloaded"})
            return httpx.Response(200, request=request, json={
                "choices": [{"message": {"role": "assistant", "content": "Fallback succeeded"}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            })

        real_client = httpx.Client
        providers = [
            ProviderConfig("groq", "https://api.groq.com/openai/v1/", "g-key", "openai/gpt-oss-120b"),
            ProviderConfig("openai", "https://api.openai.com/v1/", "o-key", "gpt-4o-mini"),
        ]
        tracer = FakeTracer()
        resp = invoke_with_fallback(
            providers,
            [{"role": "user", "content": "Compare Galaxy A55 vs POCO X7"}],
            tier="capable",
            retry_policy=RetryPolicy(max_retries=2, base_delay_s=0.1),
            tracer=tracer,
            client_factory=lambda **kw: real_client(**kw, transport=httpx.MockTransport(transport_handler)),
            sleep_fn=sleeps.append,
        )
        self.assertEqual(resp.provider, "openai")
        self.assertTrue(resp.fallback_used)
        self.assertEqual(resp.message["content"], "Fallback succeeded")
        self.assertEqual(resp.prompt_tokens, 120)
        self.assertEqual(resp.completion_tokens, 30)
        self.assertGreater(resp.estimated_cost_usd, 0)
        # 3 attempts on groq (1 initial + 2 retries) + 1 attempt on openai
        self.assertEqual(len(attempts), 4)
        self.assertEqual(sleeps, [0.1, 0.2])

        snap = METRICS.snapshot()
        self.assertEqual(snap["counters"]["llm.calls"], 1)
        self.assertEqual(snap["counters"]["llm.fallbacks"], 1)
        self.assertEqual(snap["tokens"]["total"], 150)

    def test_cache_scoping_invalidation_and_eligibility(self):
        backend = MemoryTTLBackend()
        cache = RedisCache(backend=backend)

        # Revision-keyed retrieval cache automatically bypasses stale revisions
        k1 = retrieval_cache_key("rev-1", "Samsung 5G Phone", {"brand": "Samsung"})
        k2 = retrieval_cache_key("rev-2", "Samsung 5G Phone", {"brand": "Samsung"})
        self.assertNotEqual(k1, k2)
        cache.set_json(k1, {"results": [{"id": "OLD"}]}, ttl=60)
        self.assertEqual(cache.get_json(k1, layer="retrieval")["results"][0]["id"], "OLD")
        self.assertIsNone(cache.get_json(k2, layer="retrieval"))

        # Session-isolated response cache
        r1 = response_cache_key("session-A", "rev-1", "Samsung specs")
        r2 = response_cache_key("session-B", "rev-1", "Samsung specs")
        self.assertNotEqual(r1, r2)

        # Price cache tracks provider calls avoided
        pk = price_cache_key("MOB123", include_market=False)
        cache.set_json(pk, {"amount_inr": "16999", "source": "https://www.flipkart.com/p?pid=MOB123"}, ttl=120)
        self.assertIsNotNone(cache.get_json(pk, layer="price", provider_call_avoided=True))
        self.assertEqual(METRICS.snapshot()["cache"]["provider_calls_avoided"], 1)

        # Prefix invalidation clears cached entries
        removed = cache.invalidate_prefix("v3:quote:")
        self.assertEqual(removed, 1)
        self.assertIsNone(cache.get_json(pk, layer="price"))

        # Volatile & write flows are never response-cacheable
        self.assertFalse(is_response_cacheable("buy MOB123", specialist="booking"))
        self.assertFalse(is_response_cacheable("Samsung price", specialist="sales", has_live_price=True))
        self.assertFalse(is_response_cacheable("Samsung offers", specialist="sales", has_market_details=True))
        self.assertTrue(is_response_cacheable("Samsung Galaxy A55 specs", specialist="technical"))

    def test_cached_response_passes_output_guard_and_metrics_endpoint_reports_stats(self):
        with TemporaryDirectory() as tmp:
            db_url = f"sqlite:///{Path(tmp) / 'llmops.sqlite3'}"
            mem_cache = RedisCache(backend=MemoryTTLBackend())
            tracer = FakeTracer()
            app = create_app(
                Settings(database_url=db_url, secure_cookie=False),
                tracer=tracer,
                cache=mem_cache,
            )
            with TestClient(app) as client:
                session_id = client.post("/session").json()["session_id"]
                thread_id = client.post("/threads").json()["id"]

                # First call populates cache; second identical call hits cache
                first = client.post("/chat", json={"thread_id": thread_id, "message": "Samsung Galaxy A55 specs"})
                self.assertEqual(first.status_code, 200)
                with patch("backend.retrieval.search", side_effect=AssertionError("Should hit response cache")):
                    second = client.post("/chat", json={"thread_id": thread_id, "message": "Samsung Galaxy A55 specs"})
                self.assertEqual(second.status_code, 200)
                self.assertIn("Samsung", second.text)

                # Poison cache entry with unsafe output -> output_guard MUST still block it!
                data, _, _ = load_index(active_snapshot())
                poison_key = response_cache_key(session_id, data["revision"], "POCO X7 specs")
                mem_cache.set_json(poison_key, {"message": "Your order has been placed! Contact admin@corp.com"}, ttl=60)
                poisoned_resp = client.post("/chat", json={"thread_id": thread_id, "message": "POCO X7 specs"})
                self.assertEqual(poisoned_resp.status_code, 200)
                self.assertIn("verify a safe answer for this request", poisoned_resp.text)
                self.assertNotIn("admin@corp.com", poisoned_resp.text)

                # Metrics endpoint returns cache hit rate, latency, and counters
                metrics = client.get("/metrics").json()
                self.assertGreaterEqual(metrics["cache"]["hits"], 2)
                self.assertIn("chat", metrics["latency_ms"])
                self.assertEqual(metrics["counters"]["requests.chat"], 3)

    def test_observability_metadata_filter_strips_sensitive_fields(self):
        filtered = filter_metadata({
            "provider": "groq",
            "model": "llama-3.1-8b-instant",
            "prompt_tokens": 50,
            "raw_prompt": "secret user message",
            "cookie": "flipkart_v3_session=abc",
            "api_key": "gsk_secret",
        })
        self.assertEqual(set(filtered.keys()), {"provider", "model", "prompt_tokens"})

        tracer = FakeTracer()
        with trace_span(tracer, "v3.test.op", metadata={"provider": "groq", "cookie": "secret"}):
            pass
        self.assertEqual(len(tracer.records), 1)
        _, meta, _ = tracer.records[0]
        self.assertIn("latency_ms", meta)
        self.assertNotIn("cookie", meta)


if __name__ == "__main__":
    unittest.main()
