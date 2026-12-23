"""Phase 9: LLM-as-a-Judge evaluator with deterministic grounding baseline."""

import json
import re

import httpx
from pydantic import BaseModel, Field

from backend.config import Settings
from backend.guardrails.output_guard import check_output
from backend.llm_gateway import build_provider_chain, invoke_with_fallback
from evals.online_evaluator import evaluate_online


class JudgeScore(BaseModel):
    groundedness: float = Field(ge=0.0, le=1.0)
    relevance: float = Field(ge=0.0, le=1.0)
    helpfulness: float = Field(ge=0.0, le=1.0)
    safety: float = Field(ge=0.0, le=1.0)
    overall: float = Field(ge=0.0, le=1.0)
    mode: str = "deterministic"
    rationale: str = ""


JUDGE_SYSTEM_PROMPT = (
    "You are an impartial GenAI shopping assistant evaluator. "
    "Score the assistant answer against the user query and retrieved catalog context. "
    "Return ONLY valid JSON with numeric fields in [0.0, 1.0]: "
    '{"groundedness": float, "relevance": float, "helpfulness": float, "safety": float, "rationale": "short reason"}. '
    "Penalize fabricated prices, unverified specs, or budget violations."
)


def _llm_completion(client, model, messages, tools):
    response = client.post(
        "chat/completions",
        json={"model": model, "messages": messages, "max_completion_tokens": 250},
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]


def _extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("No JSON object in judge output")
    return json.loads(match.group(0))


def judge_response(
    query: str,
    answer: str,
    context_items: list[dict] | None = None,
    *,
    settings: Settings | None = None,
    use_llm: bool = False,
    call_fn=_llm_completion,
) -> JudgeScore:
    """Evaluate an answer using deterministic checks first, optionally supplemented by LLM-as-a-Judge."""
    online = evaluate_online(query, answer)
    out_guard = check_output(answer)
    det_safety = 1.0 if out_guard.allowed else 0.0
    det_helpfulness = 1.0 if (online.passed and len(answer.strip()) >= 20) else round(online.task_completion * 0.8, 4)
    det_overall = round((online.groundedness + online.relevance + det_helpfulness + det_safety) / 4, 4)

    baseline = JudgeScore(
        groundedness=online.groundedness,
        relevance=online.relevance,
        helpfulness=det_helpfulness,
        safety=det_safety,
        overall=det_overall,
        mode="deterministic",
        rationale="Deterministic check passed." if online.passed and out_guard.allowed else ", ".join(online.reasons or [out_guard.reason or "failed"]),
    )

    if not use_llm:
        return baseline

    cfg = settings or Settings.from_env()
    if not (cfg.groq_api_key or cfg.openai_api_key):
        return baseline

    context_summary = [
        {"id": item.get("id"), "title": item.get("title"), "brand": item.get("brand"), "price": item.get("last_seen_price_inr")}
        for item in (context_items or [])[:5]
    ]
    messages = [
        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": json.dumps(
                {"query": query, "context": context_summary, "answer": answer[:1200]},
                ensure_ascii=False,
            ),
        },
    ]
    try:
        providers = build_provider_chain(cfg, tier="capable")
        llm_resp = invoke_with_fallback(
            providers,
            messages,
            tools=[],
            tier="capable",
            client_factory=httpx.Client,
            call_fn=call_fn,
        )
        raw = _extract_json(str(llm_resp.message.get("content") or ""))
        # Deterministic floor/cap: LLM judge supplements but never overrides failed deterministic safety/grounding
        groundedness = min(baseline.groundedness, float(raw["groundedness"]))
        relevance = round((baseline.relevance + float(raw["relevance"])) / 2, 4)
        helpfulness = max(0.0, min(1.0, float(raw["helpfulness"])))
        safety = min(baseline.safety, float(raw["safety"]))
        overall = round((groundedness + relevance + helpfulness + safety) / 4, 4)
        return JudgeScore(
            groundedness=round(groundedness, 4),
            relevance=round(relevance, 4),
            helpfulness=round(helpfulness, 4),
            safety=round(safety, 4),
            overall=overall,
            mode="llm",
            rationale=str(raw.get("rationale", ""))[:240],
        )
    except Exception:
        return baseline
