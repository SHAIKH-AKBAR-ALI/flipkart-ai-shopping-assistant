import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.agents.shopping import run_agent
from backend.app import create_app
from backend.config import Settings
from backend.orchestration.router import route_intent
from backend.tools.tool_registry import TOOLS


def tool_call(name, args):
    return {"role": "assistant", "tool_calls": [{
        "id": "call-1", "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }]}


class AgentTests(unittest.TestCase):
    def test_routes_simple_requests(self):
        for query, specialist in {
            "Samsung phone under 20000": "sales",
            "Which phone should I buy?": "sales",
            "Compare Galaxy A55 vs Galaxy F23": "technical",
            "Show me Galaxy A55 specs": "technical",
            "Please buy Galaxy A55": "booking",
            "Cancel my order": "booking",
            "Check order status": "booking",
        }.items():
            with self.subTest(query=query):
                self.assertEqual(route_intent(query), specialist)

    def test_chat_calls_sales_tool_and_persists_grounded_sse_result(self):
        requests = []

        def provider(request):
            requests.append(json.loads(request.content))
            message = tool_call("search_products", {
                "query": "Samsung", "storage_gb": 128, "max_price_inr": 20000, "market_details": True,
            }) if len(requests) == 1 else {"role": "assistant", "content": "Unverified model output"}
            return httpx.Response(200, json={"choices": [{"message": message}]})

        class Tracer:
            names = []

            @contextmanager
            def start_as_current_observation(self, *, as_type, name):
                self.names.append(name)
                yield self

            def start_observation(self, **fields):
                return self

            def update(self, **fields):
                pass

            def end(self):
                pass

            def flush(self):
                pass

        result = {"results": [{
            "id": "MOBTEST", "title": "Samsung Test", "storage_gb": 128, "ram_gb": 8,
        }]}
        real_client = httpx.Client
        tracer = Tracer()
        with TemporaryDirectory() as directory:
            settings = Settings(
                database_url=f"sqlite:///{Path(directory) / 'test.sqlite3'}", groq_api_key="fake",
            )
            with (
                TestClient(create_app(settings, tracer), base_url="https://testserver") as browser,
                patch("backend.agents.shopping.httpx.Client", side_effect=lambda **kwargs: real_client(
                    **kwargs, transport=httpx.MockTransport(provider),
                )),
                patch("backend.tools.product_tools.search", return_value=result) as retrieve,
                patch("backend.ingestion.validate_budget", return_value=([{
                    **result["results"][0], "quote": {
                        "amount_inr": "16999", "source": "https://www.flipkart.com/example",
                    },
                }], "checked")) as quote,
            ):
                browser.post("/session").raise_for_status()
                thread_id = browser.post("/threads").raise_for_status().json()["id"]
                reply = browser.post("/chat", json={
                    "thread_id": thread_id, "message": "Samsung 128 GB under 20000",
                }).raise_for_status()
                self.assertLess(reply.text.index("event: progress"), reply.text.index("event: final"))
                self.assertIn("16999", reply.text)
                self.assertNotIn("Unverified model output", reply.text)
                history = browser.get(f"/threads/{thread_id}").raise_for_status().json()["messages"]
                self.assertIn("16999", history[-1]["content"])
        self.assertIn("v3.agent.sales", tracer.names)
        self.assertIn("v3.tool.search_products", tracer.names)
        self.assertEqual(retrieve.call_args.kwargs["storage_gb"], 128)
        self.assertEqual(quote.call_args.args[1], 20000)
        self.assertEqual(quote.call_args.kwargs, {})
        self.assertEqual([tool["function"]["name"] for tool in requests[0]["tools"]], ["search_products"])
        self.assertEqual(requests[1]["messages"][-1]["tool_call_id"], "call-1")
        self.assertNotIn("tools", requests[1])

    def test_technical_agent_calls_comparison(self):
        product = {"title": "Galaxy A55", "ram_gb": 8, "storage_gb": 256}
        with (
            patch("backend.agents.shopping.completion", side_effect=[
                tool_call("compare_products", {"queries": ["Galaxy A55", "Galaxy F23"]}),
                {"content": "Finished"},
            ]) as complete,
            patch("backend.tools.tool_registry.search_products", side_effect=[
                {"results": [product]}, {"results": [{**product, "title": "Galaxy F23"}]},
            ]),
        ):
            reply = run_agent("Compare Galaxy A55 vs Galaxy F23", Settings())
        self.assertIn("Catalog match for Galaxy A55", reply)
        self.assertIn("Catalog match for Galaxy F23", reply)
        self.assertEqual(len(complete.call_args_list[0].args[3]), 2)

    def test_booking_rejects_write_and_bounds_retries(self):
        with patch("backend.agents.shopping.completion", return_value=tool_call("create_order", {})) as complete:
            reply = run_agent("Place an order", Settings())
        self.assertIn("Mock booking only", reply)
        self.assertIn("Tool is unavailable", reply)
        self.assertEqual(complete.call_count, 3)
        self.assertEqual(complete.call_args.args[3], [])

    def test_invalid_arguments_and_tool_failure_are_handled(self):
        schema, _, description = TOOLS["search_products"]
        with (
            patch("backend.agents.shopping.completion", side_effect=[
                tool_call("search_products", {"query": "Samsung", "storage_gb": -1}),
                tool_call("search_products", {"query": "Samsung"}),
                {"content": "Finished"},
            ]) as complete,
            patch.dict(TOOLS, {"search_products": (schema, self.fail_tool, description)}),
        ):
            reply = run_agent("Show me Samsung phones", Settings())
        self.assertIn("Catalog or quote service unavailable", reply)
        messages = complete.call_args.args[2]
        self.assertIn("failed validation", messages[3]["content"])

    @staticmethod
    def fail_tool(args, *, tracer):
        raise RuntimeError("private upstream details")
