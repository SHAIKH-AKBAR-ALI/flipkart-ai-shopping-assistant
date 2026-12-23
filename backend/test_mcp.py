import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select

from backend.agents.shopping import run_agent
from backend.app import create_app
from backend.config import Settings
from backend.database import orders
from backend.tools.mcp_client import discover_tools, invoke


class MCPTests(unittest.TestCase):
    def test_tool_discovery_across_all_three_mcp_servers(self):
        self.assertEqual(
            set(discover_tools("product")),
            {"search_products", "compare_products", "get_specs"},
        )
        self.assertEqual(
            set(discover_tools("market")),
            {"get_live_price", "get_offers", "check_stock"},
        )
        order_tools = set(discover_tools("order"))
        self.assertEqual(order_tools, {"get_order_status", "get_approval"})
        self.assertNotIn("create_order", order_tools)
        self.assertNotIn("cancel_order", order_tools)

    def test_product_mcp_stdio_search_specs_and_compare(self):
        search_res = invoke("product", "search_products", {"query": "Samsung Galaxy A55", "limit": 2})
        self.assertTrue(search_res["results"])
        self.assertIn("Galaxy A55", search_res["results"][0]["title"])

        specs_res = invoke("product", "get_specs", {"query": "Samsung Galaxy A55"})
        self.assertTrue(specs_res["results"])
        self.assertTrue(specs_res["results"][0].get("source"))

        compare_res = invoke(
            "product",
            "compare_products",
            {"queries": ["Samsung Galaxy A55", "POCO X7"]},
        )
        self.assertEqual(len(compare_res["comparisons"]), 2)

        with self.assertRaises(ValueError):
            invoke("product", "unknown_tool", {})

    def test_market_mcp_returns_unavailable_without_provider_key(self):
        env_without_key = {k: v for k, v in os.environ.items() if k != "SERPAPI_API_KEY"}
        with patch.dict(os.environ, env_without_key, clear=True):
            price_res = invoke("market", "get_live_price", {"listing_id": "MOBGYT2H76JPBMXB"})
            self.assertEqual(price_res["status"], "provider_unavailable")
            self.assertIsNone(price_res["quote"])

            stock_res = invoke("market", "check_stock", {"listing_id": "MOBGYT2H76JPBMXB"})
            self.assertEqual(stock_res["status"], "provider_unavailable")
            self.assertIsNone(stock_res["stock"])

    def test_agent_uses_mcp_when_enabled(self):
        tool_call = {
            "role": "assistant",
            "tool_calls": [{
                "id": "call-mcp-1",
                "type": "function",
                "function": {
                    "name": "search_products",
                    "arguments": json.dumps({"query": "Samsung Galaxy A55"}),
                },
            }],
        }
        mcp_payload = {
            "results": [{
                "id": "MOBGYT2H76JPBMXB",
                "title": "Samsung Galaxy A55 5G (Awesome Iceblue, 256 GB)",
                "ram_gb": 12,
                "storage_gb": 256,
                "source": "https://www.samsung.com/in/example",
            }],
        }
        with (
            patch("backend.agents.shopping.completion", side_effect=[tool_call, {"content": "Done"}]),
            patch("backend.tools.mcp_client.invoke", return_value=mcp_payload) as mocked_mcp,
        ):
            reply = run_agent("Show me Samsung Galaxy A55", Settings(mcp_enabled=True))
        mocked_mcp.assert_called_once()
        self.assertEqual(mocked_mcp.call_args.args[:2], ("product", "search_products"))
        self.assertIn("Samsung Galaxy A55 5G", reply)

    def test_order_approval_idempotency_and_session_ownership(self):
        with TemporaryDirectory() as directory:
            db_url = f"sqlite:///{Path(directory) / 'orders.sqlite3'}"
            app = create_app(Settings(database_url=db_url))
            with (
                TestClient(app, base_url="https://testserver") as browser_a,
                TestClient(app, base_url="https://testserver") as browser_b,
            ):
                browser_a.post("/session").raise_for_status()
                browser_b.post("/session").raise_for_status()
                thread_id = browser_a.post("/threads").raise_for_status().json()["id"]

                # Repeated buy proposal for same listing does not duplicate pending approvals
                browser_a.post("/chat", json={"thread_id": thread_id, "message": "buy MOBGYT2H76JPBMXB"}).raise_for_status()
                browser_a.post("/chat", json={"thread_id": thread_id, "message": "buy MOBGYT2H76JPBMXB"}).raise_for_status()
                thread_state = browser_a.get(f"/threads/{thread_id}").raise_for_status().json()
                self.assertEqual(len(thread_state["approvals"]), 1)
                approval_id = thread_state["approvals"][0]["id"]

                # Approving twice is idempotent and creates only one order
                first = browser_a.post(
                    f"/threads/{thread_id}/approvals/{approval_id}",
                    json={"decision": "approve"},
                )
                second = browser_a.post(
                    f"/threads/{thread_id}/approvals/{approval_id}",
                    json={"decision": "approve"},
                )
                self.assertEqual(first.status_code, 200)
                self.assertEqual(second.status_code, 200)
                self.assertEqual(second.json()["state"], "approved")

                # Conflicting decision after approval is rejected
                conflict = browser_a.post(
                    f"/threads/{thread_id}/approvals/{approval_id}",
                    json={"decision": "reject"},
                )
                self.assertEqual(conflict.status_code, 409)

                # Owner can read order; another session cannot
                own_order = browser_a.get(f"/orders/{approval_id}")
                self.assertEqual(own_order.status_code, 200)
                self.assertEqual(own_order.json()["status"], "created")
                self.assertEqual(own_order.json()["listing_id"], "MOBGYT2H76JPBMXB")

                other_order = browser_b.get(f"/orders/{approval_id}")
                self.assertEqual(other_order.status_code, 404)

            engine = create_engine(db_url)
            try:
                with engine.connect() as conn:
                    order_count = conn.scalar(select(func.count()).select_from(orders))
                self.assertEqual(order_count, 1)
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
