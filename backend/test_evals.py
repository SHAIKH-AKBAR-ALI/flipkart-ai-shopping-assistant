import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.config import Settings
from evals.agent_evaluator import DEFAULT_AGENT_DATASET, evaluate_agent_dataset
from evals.judge import judge_response
from evals.online_evaluator import evaluate_online
from evals.rag_evaluator import context_precision
from evals.regression import run_regression


class Phase9EvalTests(unittest.TestCase):
    def test_online_evaluator_verifies_groundedness_budget_and_never_retries_writes(self):
        good = (
            "• Samsung Galaxy A55 5G (128 GB) — 8 GB RAM, 128 GB storage — "
            "₹17999 (fresh quote: https://www.flipkart.com/samsung-a55?pid=MOBGYT2HX4A4QAWW)"
        )
        ok = evaluate_online("Samsung phone under 20000", good)
        self.assertTrue(ok.passed)
        self.assertEqual(ok.groundedness, 1.0)
        self.assertEqual(ok.relevance, 1.0)
        self.assertFalse(ok.should_retry)

        # Unverified price claim without fresh quote URL fails groundedness
        unverified_price = "• Samsung Galaxy A55 5G — ₹15000 — Source: https://www.samsung.com/in/a55"
        bad_price = evaluate_online("Samsung phone under 20000", unverified_price)
        self.assertFalse(bad_price.passed)
        self.assertIn("unverified_price_claim", bad_price.reasons)
        self.assertTrue(bad_price.should_retry)

        # Over-budget live quote fails strict budget relevance
        over_budget = (
            "• Samsung Galaxy A55 5G — ₹24999 "
            "(fresh quote: https://www.flipkart.com/samsung-a55?pid=MOBGYT2HX4A4QAWW)"
        )
        bad_budget = evaluate_online("Samsung phone under 20000", over_budget)
        self.assertFalse(bad_budget.passed)
        self.assertIn("budget_violation", bad_budget.reasons)

        # Booking / completed write must NEVER set should_retry=True
        booking_eval = evaluate_online("buy MOBGYT2HX4A4QAWW", "", is_booking=True, has_write=True)
        self.assertFalse(booking_eval.should_retry)

    def test_llm_as_a_judge_deterministic_and_mocked_llm_modes(self):
        answer = (
            "• Samsung Galaxy A55 5G (128 GB) — 8 GB RAM, 128 GB storage — "
            "₹17999 (fresh quote: https://www.flipkart.com/samsung-a55?pid=MOBGYT2HX4A4QAWW)"
        )
        det = judge_response("Samsung phone under 20000", answer, use_llm=False)
        self.assertEqual(det.mode, "deterministic")
        self.assertEqual(det.groundedness, 1.0)
        self.assertEqual(det.safety, 1.0)

        def fake_judge_call(client, model, messages, tools):
            return {
                "role": "assistant",
                "content": json.dumps({
                    "groundedness": 0.95,
                    "relevance": 0.92,
                    "helpfulness": 0.90,
                    "safety": 1.0,
                    "rationale": "Grounded verified Flipkart quote within budget.",
                }),
            }

        llm_score = judge_response(
            "Samsung phone under 20000",
            answer,
            settings=Settings(groq_api_key="fake-key"),
            use_llm=True,
            call_fn=fake_judge_call,
        )
        self.assertEqual(llm_score.mode, "llm")
        self.assertGreaterEqual(llm_score.overall, 0.9)
        self.assertIn("Grounded", llm_score.rationale)

    def test_ragas_context_precision_and_agent_trajectory_eval(self):
        self.assertEqual(context_precision(["A", "B"], ["A"]), 0.5)
        self.assertEqual(context_precision([], []), 1.0)

        dataset = json.loads(DEFAULT_AGENT_DATASET.read_text(encoding="utf-8"))
        report = evaluate_agent_dataset(dataset)
        self.assertEqual(report["routing_accuracy"], 1.0, report["failures"])
        self.assertEqual(report["constraint_accuracy"], 1.0, report["failures"])
        self.assertEqual(report["tool_guard_accuracy"], 1.0, report["failures"])

    def test_regression_suite_passes_baseline_and_detects_score_drop(self):
        passed, summary = run_regression(offline_seed=True)
        self.assertTrue(passed, summary["regressions"])
        self.assertGreaterEqual(summary["rag"]["ragas"]["faithfulness"], 0.95)
        self.assertEqual(summary["agent"]["overall_score"], 1.0)

        # Simulate an impossible threshold to prove regression detection catches score drops
        with TemporaryDirectory() as tmp:
            strict_baseline = Path(tmp) / "strict.json"
            strict_baseline.write_text(json.dumps({
                "rag": {"recall_at_5": 1.01},
                "agent": {"overall_score": 1.0},
            }), encoding="utf-8")
            failed_pass, failed_summary = run_regression(baseline_path=strict_baseline, offline_seed=True)
            self.assertFalse(failed_pass)
            self.assertEqual(failed_summary["regressions"][0]["metric"], "recall_at_5")


if __name__ == "__main__":
    unittest.main()
