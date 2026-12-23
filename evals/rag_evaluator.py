import argparse
import json
from pathlib import Path

from backend.agents.shopping import render_products
from backend.query import corrective_search, query_constraints, resolve_query
from backend.retrieval import search
from evals.online_evaluator import evaluate_online

DEFAULT_DATASET = Path(__file__).resolve().parent / "golden_dataset.json"


def recall_at_k(retrieved_ids: list[str], expected_ids: list[str], k: int) -> float:
    if not expected_ids:
        return 1.0 if not retrieved_ids[:k] else 0.0
    return 1.0 if any(pid in expected_ids for pid in retrieved_ids[:k]) else 0.0


def context_precision(retrieved_ids: list[str], expected_ids: list[str]) -> float:
    """RAGAS-style Context Precision: fraction of retrieved candidates that are in the expected set."""
    if not expected_ids:
        return 1.0 if not retrieved_ids else 0.0
    if not retrieved_ids:
        return 0.0
    expected = set(expected_ids)
    hits = sum(1 for pid in retrieved_ids if pid in expected)
    return round(hits / len(retrieved_ids), 4)


def reciprocal_rank(retrieved_ids: list[str], expected_ids: list[str]) -> float:
    if not expected_ids:
        return 1.0 if not retrieved_ids else 0.0
    expected = set(expected_ids)
    for rank, pid in enumerate(retrieved_ids, start=1):
        if pid in expected:
            return 1.0 / rank
    return 0.0


def evaluate_dataset(dataset: list[dict], *, use_corrective: bool = True, limit: int = 5, mode: str = "rerank") -> dict:
    positive_r1, positive_r3, positive_r5, positive_mrr = [], [], [], []
    precisions, faithfulness_scores, relevance_scores = [], [], []
    negative_rejected = 0
    negative_total = 0
    retried_count = 0
    failures = []

    for case in dataset:
        query = resolve_query(case["query"], case.get("history", []))
        filters = {
            key: value for key, value in query_constraints(query).items()
            if key in {"brand", "storage_gb", "category", "min_rating"}
        }
        if use_corrective:
            output = corrective_search(search, query, limit=limit, mode=mode, **filters)
            if output.get("retried"):
                retried_count += 1
        else:
            output = search(query, limit=limit, mode=mode, **filters)

        retrieved_ids = [row["id"] for row in output.get("results", [])]
        expected_ids = case["expected_ids"]
        rendered = render_products(output)
        online = evaluate_online(query, rendered)
        faithfulness_scores.append(online.groundedness)
        relevance_scores.append(online.relevance)

        if expected_ids:
            r1 = recall_at_k(retrieved_ids, expected_ids, 1)
            r3 = recall_at_k(retrieved_ids, expected_ids, 3)
            r5 = recall_at_k(retrieved_ids, expected_ids, 5)
            mrr = reciprocal_rank(retrieved_ids, expected_ids)
            positive_r1.append(r1)
            positive_r3.append(r3)
            positive_r5.append(r5)
            positive_mrr.append(mrr)
            precisions.append(context_precision(retrieved_ids, expected_ids))
            if r5 == 0.0:
                failures.append({"id": case["id"], "query": case["query"], "expected": expected_ids, "got": retrieved_ids})
        else:
            negative_total += 1
            if not retrieved_ids:
                negative_rejected += 1
            else:
                failures.append({"id": case["id"], "query": case["query"], "expected": [], "got": retrieved_ids})

    pos_n = len(positive_r5) or 1
    total_n = len(dataset) or 1
    return {
        "total_queries": len(dataset),
        "positive_queries": len(positive_r5),
        "negative_queries": negative_total,
        "recall_at_1": round(sum(positive_r1) / pos_n, 4),
        "recall_at_3": round(sum(positive_r3) / pos_n, 4),
        "recall_at_5": round(sum(positive_r5) / pos_n, 4),
        "mrr": round(sum(positive_mrr) / pos_n, 4),
        "negative_rejection_rate": round(negative_rejected / negative_total, 4) if negative_total else 1.0,
        "retry_trigger_count": retried_count,
        "ragas": {
            "faithfulness": round(sum(faithfulness_scores) / total_n, 4),
            "answer_relevance": round(sum(relevance_scores) / total_n, 4),
            "context_precision": round(sum(precisions) / pos_n, 4),
            "context_recall": round(sum(positive_r5) / pos_n, 4),
        },
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description="Evaluate Phase 3 retrieval metrics on golden_dataset.json")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--mode", choices=("dense", "hybrid", "rerank"), default="rerank")
    parser.add_argument("--compare-raw", action="store_true", help="Compare raw search vs corrective search")
    args = parser.parse_args()

    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    if args.compare_raw:
        raw = evaluate_dataset(dataset, use_corrective=False, mode=args.mode)
        print("RAW SEARCH:", json.dumps({k: v for k, v in raw.items() if k != "failures"}, indent=2))
    corrective = evaluate_dataset(dataset, use_corrective=True, mode=args.mode)
    print("CORRECTIVE RAG:", json.dumps({k: v for k, v in corrective.items() if k != "failures"}, indent=2))
    if corrective["failures"]:
        print(f"FAILURES ({len(corrective['failures'])}):")
        for item in corrective["failures"]:
            print(" ", item)


if __name__ == "__main__":
    main()
