"""Phase 9: CI-ready regression suite detecting RAG, RAGAS, and Agent score drops."""

import argparse
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from evals.agent_evaluator import DEFAULT_AGENT_DATASET, evaluate_agent_dataset
from evals.rag_evaluator import DEFAULT_DATASET, evaluate_dataset

DEFAULT_BASELINE = Path(__file__).resolve().parent / "baseline.json"


def run_regression(
    *,
    rag_dataset_path: Path = DEFAULT_DATASET,
    agent_dataset_path: Path = DEFAULT_AGENT_DATASET,
    baseline_path: Path = DEFAULT_BASELINE,
    offline_seed: bool = True,
) -> tuple[bool, dict]:
    rag_dataset = json.loads(rag_dataset_path.read_text(encoding="utf-8"))
    agent_dataset = json.loads(agent_dataset_path.read_text(encoding="utf-8"))
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))

    if offline_seed:
        # Force deterministic seed catalog so CI runs without cloud AstraDB/API keys
        with patch("backend.retrieval.CATALOG", Path("__nonexistent_seed_fallback__.json")):
            rag_report = evaluate_dataset(rag_dataset, use_corrective=True, mode="rerank")
    else:
        rag_report = evaluate_dataset(rag_dataset, use_corrective=True, mode="rerank")

    agent_report = evaluate_agent_dataset(agent_dataset)

    regressions: list[dict] = []
    rag_checks = {
        "recall_at_1": rag_report["recall_at_1"],
        "recall_at_3": rag_report["recall_at_3"],
        "recall_at_5": rag_report["recall_at_5"],
        "mrr": rag_report["mrr"],
        "negative_rejection_rate": rag_report["negative_rejection_rate"],
        "faithfulness": rag_report["ragas"]["faithfulness"],
        "answer_relevance": rag_report["ragas"]["answer_relevance"],
    }
    for metric, threshold in baseline["rag"].items():
        actual = rag_checks.get(metric, 0.0)
        if actual < threshold:
            regressions.append({"suite": "rag", "metric": metric, "actual": actual, "threshold": threshold})

    for metric, threshold in baseline["agent"].items():
        actual = agent_report.get(metric, 0.0)
        if actual < threshold:
            regressions.append({"suite": "agent", "metric": metric, "actual": actual, "threshold": threshold})

    summary = {
        "passed": not regressions,
        "rag": {k: v for k, v in rag_report.items() if k != "failures"},
        "agent": {k: v for k, v in agent_report.items() if k != "failures"},
        "regressions": regressions,
    }
    return not regressions, summary


def main():
    parser = argparse.ArgumentParser(description="Run Phase 9 CI regression evaluation suite")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--live-catalog", action="store_true", help="Evaluate against active catalog.json instead of offline seed")
    args = parser.parse_args()

    passed, summary = run_regression(baseline_path=args.baseline, offline_seed=not args.live_catalog)
    print(json.dumps(summary, indent=2))
    if not passed:
        print(f"\nREGRESSION DETECTED ({len(summary['regressions'])} metric(s) below baseline)", file=sys.stderr)
        sys.exit(1)
    print("\nALL REGRESSION CHECKS PASSED.")


if __name__ == "__main__":
    main()
