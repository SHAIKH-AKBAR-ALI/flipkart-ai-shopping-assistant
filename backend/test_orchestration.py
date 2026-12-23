import threading
import unittest
from unittest.mock import patch

from langgraph.checkpoint.memory import MemorySaver

from backend.orchestration.graph import MAX_ITERATIONS, build_graph, needs_plan
from backend.orchestration.router import route_intent


class OrchestrationTests(unittest.TestCase):
    def test_multi_step_gaming_laptop_objective_plans_and_never_books(self):
        query = "best gaming laptop under 80000, compare specs, verify price"
        self.assertTrue(needs_plan(query))
        self.assertNotEqual(route_intent(query), "booking")

        laptop_result = {
            "results": [{
                "id": "LAPTEST1",
                "title": "ASUS TUF Gaming F15 (16 GB RAM, 512 GB SSD)",
                "ram_gb": 16,
                "storage_gb": 512,
                "details": "Intel Core i5, RTX 3050",
                "quote": {"amount_inr": "74999", "source": "https://www.flipkart.com/lap1"},
            }],
            "quote_status": "checked",
        }
        graph = build_graph(None)
        with patch("backend.orchestration.graph.search_products", return_value=laptop_result) as mocked:
            state = graph.invoke({"query": query})

        self.assertTrue(state["complete"])
        self.assertFalse(state["replanned"])
        self.assertEqual(state["iterations"], 1)
        self.assertEqual(mocked.call_count, 1)
        self.assertIn("ASUS TUF Gaming F15", state["answer"])
        self.assertIn("74999", state["answer"])
        self.assertNotIn("I could only verify part", state["answer"])

    def test_named_comparison_runs_tasks_in_parallel(self):
        query = "Compare Samsung Galaxy A55 vs POCO X7 under 35000 with price"
        self.assertTrue(needs_plan(query))
        barrier = threading.Barrier(2, timeout=2)

        def parallel_search(args, *, tracer=None):
            # Both worker threads must reach the barrier together, proving parallel execution.
            barrier.wait()
            return {
                "results": [{
                    "id": f"ID-{args.query}",
                    "title": args.query,
                    "ram_gb": 8,
                    "storage_gb": 256,
                    "source": "https://example.com/spec",
                }],
            }

        graph = build_graph(None)
        with patch("backend.orchestration.graph.search_products", side_effect=parallel_search):
            state = graph.invoke({"query": query})

        self.assertEqual(state["tasks"], ["Samsung Galaxy A55", "POCO X7"])
        self.assertEqual(len(state["completed_tasks"]), 2)
        self.assertTrue(state["complete"])
        self.assertIn("Samsung Galaxy A55", state["answer"])
        self.assertIn("POCO X7", state["answer"])

    def test_failure_injection_triggers_reflection_replan_fallback(self):
        query = "best gaming laptop under 80000, compare specs, verify price"
        calls = []

        def flaky_search(args, *, tracer=None):
            calls.append((args.live_price, args.max_price_inr))
            if args.live_price or args.max_price_inr is not None:
                raise TimeoutError("Live quote provider timed out")
            return {
                "results": [{
                    "id": "LAPTEST2",
                    "title": "HP Victus Gaming (16 GB RAM, 512 GB SSD)",
                    "ram_gb": 16,
                    "storage_gb": 512,
                    "source": "https://www.hp.com/in/victus",
                }],
            }

        graph = build_graph(None)
        with patch("backend.orchestration.graph.search_products", side_effect=flaky_search):
            state = graph.invoke({"query": query})

        self.assertTrue(state["replanned"])
        self.assertTrue(state["exhausted"])
        self.assertEqual(state["iterations"], 2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1], (False, None))
        self.assertIn("I could only verify part of the request.", state["answer"])
        self.assertIn("HP Victus Gaming", state["answer"])
        self.assertIn("current price could not be verified", state["answer"].lower())

    def test_persistent_failure_returns_safe_partial_response_within_budget(self):
        query = "Compare Galaxy A55 vs POCO X7 with price"
        graph = build_graph(None)
        with patch("backend.orchestration.graph.search_products", side_effect=RuntimeError("upstream down")):
            state = graph.invoke({"query": query})

        self.assertFalse(state["complete"])
        self.assertTrue(state["replanned"])
        self.assertLessEqual(state["iterations"], MAX_ITERATIONS)
        self.assertIn("I could only verify part of the request.", state["answer"])

    def test_langgraph_checkpointer_persists_state_and_supports_recovery(self):
        query = "best gaming laptop under 80000, compare specs, verify price"
        checkpointer = MemorySaver()
        graph = build_graph(None, checkpointer=checkpointer)
        config = {"configurable": {"thread_id": "sess-1:thread-1"}}
        payload = {
            "results": [{
                "id": "LAPCHK1",
                "title": "Lenovo LOQ Gaming (16 GB RAM, 512 GB SSD)",
                "ram_gb": 16,
                "storage_gb": 512,
                "source": "https://www.lenovo.com/in/loq",
            }],
        }
        with patch("backend.orchestration.graph.search_products", return_value=payload):
            result = graph.invoke({"query": query}, config=config)

        snapshot = graph.get_state(config)
        self.assertEqual(snapshot.values["query"], query)
        self.assertEqual(snapshot.values["answer"], result["answer"])
        self.assertEqual(snapshot.values["iterations"], 1)
        self.assertEqual(len(snapshot.values["completed_tasks"]), 1)


if __name__ == "__main__":
    unittest.main()
