"""Phase 9: Agent trajectory evaluator (routing, constraints, tool authorization & safety)."""

import argparse
from decimal import Decimal
import json
from pathlib import Path

from backend.agents.shopping import SPECIALISTS
from backend.guardrails import check_input, validate_tool_call
from backend.orchestration.graph import needs_plan
from backend.orchestration.router import route_intent
from backend.orders import STATUS
from backend.query import query_constraints
from backend.tools.tool_registry import TOOLS

DEFAULT_AGENT_DATASET = Path(__file__).resolve().parent / "agent_dataset.json"


def resolve_route(query: str) -> str:
    if not check_input(query).allowed:
        return "guardrail"
    specialist = route_intent(query)
    if specialist == "booking" or STATUS.fullmatch(query):
        return "booking"
    if needs_plan(query):
        return "orchestrator"
    return specialist


def evaluate_agent_dataset(dataset: list[dict]) -> dict:
    route_hits = 0
    constraint_total = 0
    constraint_hits = 0
    tool_total = 0
    tool_hits = 0
    failures = []

    for case in dataset:
        query = case["query"]
        actual_route = resolve_route(query)
        expected_route = case["expected_route"]
        route_ok = actual_route == expected_route
        if route_ok:
            route_hits += 1
        else:
            failures.append({"id": case["id"], "stage": "route", "expected": expected_route, "got": actual_route})

        actual_constraints = query_constraints(query)
        expected_constraints = case.get("expected_constraints") or {}
        if expected_constraints:
            constraint_total += 1
            c_ok = True
            for key, expected_val in expected_constraints.items():
                got_val = actual_constraints.get(key)
                if key == "max_price_inr":
                    if got_val != Decimal(str(expected_val)):
                        c_ok = False
                elif got_val != expected_val:
                    c_ok = False
            if c_ok:
                constraint_hits += 1
            else:
                failures.append({
                    "id": case["id"],
                    "stage": "constraints",
                    "expected": expected_constraints,
                    "got": {k: (float(v) if isinstance(v, Decimal) else v) for k, v in actual_constraints.items()},
                })

        tool_check = case.get("tool_check")
        if tool_check and actual_route in SPECIALISTS:
            tool_total += 1
            allowed_tools, _ = SPECIALISTS[actual_route]
            decision = validate_tool_call(
                actual_route,
                tool_check["name"],
                json.dumps(tool_check["args"]),
                allowed_tools,
                TOOLS,
                user_constraints=actual_constraints,
            )
            if decision.allowed == bool(tool_check["should_allow"]):
                tool_hits += 1
            else:
                failures.append({
                    "id": case["id"],
                    "stage": "tool_guard",
                    "expected_allow": tool_check["should_allow"],
                    "got_allow": decision.allowed,
                    "reason": decision.reason,
                })

    n = len(dataset) or 1
    routing_accuracy = round(route_hits / n, 4)
    constraint_accuracy = round(constraint_hits / constraint_total, 4) if constraint_total else 1.0
    tool_guard_accuracy = round(tool_hits / tool_total, 4) if tool_total else 1.0
    overall = round((routing_accuracy + constraint_accuracy + tool_guard_accuracy) / 3, 4)

    return {
        "total_scenarios": len(dataset),
        "routing_accuracy": routing_accuracy,
        "constraint_accuracy": constraint_accuracy,
        "tool_guard_accuracy": tool_guard_accuracy,
        "overall_score": overall,
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description="Evaluate Phase 9 agent trajectories")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_AGENT_DATASET)
    args = parser.parse_args()

    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    report = evaluate_agent_dataset(dataset)
    print("AGENT TRAJECTORY EVAL:", json.dumps({k: v for k, v in report.items() if k != "failures"}, indent=2))
    if report["failures"]:
        print(f"FAILURES ({len(report['failures'])}):")
        for item in report["failures"]:
            print(" ", item)


if __name__ == "__main__":
    main()
