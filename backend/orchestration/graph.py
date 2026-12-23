from concurrent.futures import ThreadPoolExecutor
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from backend.agents.shopping import render_products
from backend.guardrails import ExecutionBudget, validate_tool_result
from backend.query import BUDGET, query_constraints
from backend.tools.product_tools import ProductSearchInput, search_products


COMPARISON = re.compile(r"^(?:(?:please )?compare|comparison of)\s+(.+?)\s+(?:vs\.?|versus|and)\s+(.+)$", re.I)
PRICE = re.compile(r"\b(?:prices?|cost|pricing|stock|offers?|emi|verify price|check price)\b", re.I)
MULTI_STEP = re.compile(r"\b(?:compare\s+specs?|compare\b.*(?:price|verify|check)|verify\s+price|check\s+price)\b", re.I)
MAX_ITERATIONS = 2
MAX_GRAPH_TOKENS = 4000


class Plan(TypedDict, total=False):
    query: str
    tasks: list[str]
    completed_tasks: list[str]
    results: list[dict]
    errors: list[str]
    budget: int
    tokens_used: int
    max_tokens: int
    iterations: int
    replanned: bool
    exhausted: bool
    complete: bool
    answer: str


def named_comparison(query):
    match = COMPARISON.match(query.strip())
    if not match:
        return []
    names = [re.split(r"\s+(?:with|under|below|up to|within|for|budget)\b", name, maxsplit=1)[0]
             .strip(" .?!") for name in match.groups()]
    return names if all(len(name) >= 2 for name in names) else []


def needs_plan(query):
    if named_comparison(query) and (BUDGET.search(query) or PRICE.search(query)):
        return True
    return bool(MULTI_STEP.search(query) and (BUDGET.search(query) or PRICE.search(query)))


def build_graph(tracer, checkpointer=None, *, mcp_enabled=False):
    def plan(state):
        tasks = named_comparison(state["query"]) or [state["query"]]
        return {
            "tasks": tasks,
            "completed_tasks": [],
            "errors": [],
            "budget": max(4, len(tasks) * 2),
            "tokens_used": ExecutionBudget.estimate_tokens(state["query"]),
            "max_tokens": state.get("max_tokens", MAX_GRAPH_TOKENS),
            "iterations": 0,
            "replanned": False,
            "exhausted": False,
        }

    def work(query, constraints, live_price, *, limit=2, catalog_only=False):
        try:
            filters = {**constraints, **query_constraints(query)}
            if catalog_only:
                filters.pop("max_price_inr", None)
                live_price = False
            args = ProductSearchInput(query=query, limit=limit, live_price=live_price, **filters)
            if mcp_enabled:
                from backend.tools.mcp_client import invoke

                raw = invoke("product", "search_products", args.model_dump(mode="json"))
            else:
                raw = search_products(args, tracer=tracer)
            return validate_tool_result(raw)
        except Exception:
            return {"results": [], "error": "Catalog or quote service unavailable."}

    def supervise(state):
        tasks = state["tasks"]
        constraints = query_constraints(state["query"])
        live_price = bool(PRICE.search(state["query"]))
        limit = 3 if len(tasks) == 1 else 2
        with ThreadPoolExecutor(max_workers=min(3, len(tasks))) as pool:
            futures = [pool.submit(work, query, constraints, live_price, limit=limit) for query in tasks]
            results = [future.result() for future in futures]
        completed = [task for task, res in zip(tasks, results, strict=True) if res.get("results") and not res.get("error")]
        errors = [res["error"] for res in results if res.get("error")]
        tokens_used = state.get("tokens_used", 0) + ExecutionBudget.estimate_tokens(str(results))
        return {
            "results": results,
            "completed_tasks": completed,
            "errors": errors,
            "budget": max(0, state["budget"] - len(tasks)),
            "tokens_used": tokens_used,
            "iterations": state.get("iterations", 0) + 1,
        }

    def evaluate(state):
        completeness = all(
            result.get("results") and not result.get("error")
            for result in state["results"]
        )
        return {"complete": completeness}

    def _needs_replan(result):
        return bool(
            result.get("error")
            or (not result.get("results") and result.get("quote_status") in {"unavailable", "provider_unavailable"})
        )

    def replan(state):
        # Reflection fallback: if live-price lookup failed, retry with catalog-only search (no live quote)
        results = list(state["results"])
        budget = state["budget"]
        constraints = query_constraints(state["query"])
        limit = 3 if len(state["tasks"]) == 1 else 2
        errors = list(state.get("errors", []))
        for index, (query, result) in enumerate(zip(state["tasks"], results, strict=True)):
            if budget and _needs_replan(result):
                retry = work(query, constraints, live_price=False, limit=limit, catalog_only=True)
                if retry.get("results") and not retry.get("error"):
                    retry["quote_status"] = "provider_unavailable"
                else:
                    errors.append(retry.get("error", "Retry returned no matches."))
                results[index] = retry
                budget -= 1
        completed = [
            task for task, res in zip(state["tasks"], results, strict=True)
            if res.get("results") and not res.get("error")
        ]
        return {
            "results": results,
            "completed_tasks": completed,
            "errors": errors,
            "budget": budget,
            "iterations": state.get("iterations", 0) + 1,
            "replanned": True,
            "exhausted": True,
        }

    def finish(state):
        answer = "\n\n".join(
            f"{query}\n{render_products(result, technical=True)}"
            for query, result in zip(state["tasks"], state["results"], strict=True)
        )
        if not state["complete"] or state.get("replanned"):
            answer = f"I could only verify part of the request.\n\n{answer}"
        return {"answer": answer}

    graph = StateGraph(Plan)
    for node in (plan, supervise, evaluate, replan, finish):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "supervise")
    graph.add_edge("supervise", "evaluate")
    graph.add_conditional_edges(
        "evaluate",
        lambda state: "replan" if (
            state["budget"] > 0
            and state.get("iterations", 0) < MAX_ITERATIONS
            and state.get("tokens_used", 0) < state.get("max_tokens", MAX_GRAPH_TOKENS)
            and not state.get("exhausted")
            and any(_needs_replan(result) for result in state["results"])
        ) else "finish",
        ["replan", "finish"],
    )
    graph.add_edge("replan", "evaluate")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
