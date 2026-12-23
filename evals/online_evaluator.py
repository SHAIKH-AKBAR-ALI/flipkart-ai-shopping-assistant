"""Phase 9: Online evaluation gate before output guardrails and streaming."""

from decimal import Decimal
import re

from pydantic import BaseModel, Field

from backend.query import query_constraints


PRICE_CLAIM = re.compile(r"₹\s*([\d,]+(?:\.\d{1,2})?)")
SOURCE_URL = re.compile(r"(?:fresh quote:\s*https://|Source:\s*(?:https://|[\w./-]+\.csv))", re.I)
SAFE_FALLBACK_PREFIXES = (
    "no matches could be verified",
    "which phone model",
    "mock booking only",
    "choose a listing",
    "order ",
    "approval ",
    "please remove personal details",
    "i can help with product search",
    "i am a shopping assistant",
    "the shopping assistant is temporarily unavailable",
    "i reached the safety token limit",
    "i could only verify part of the request",
)


class OnlineEvalResult(BaseModel):
    passed: bool
    groundedness: float = Field(ge=0.0, le=1.0)
    relevance: float = Field(ge=0.0, le=1.0)
    task_completion: float = Field(ge=0.0, le=1.0)
    tool_verified: bool = True
    reasons: list[str] = Field(default_factory=list)
    should_retry: bool = False


def evaluate_online(
    query: str,
    draft: str,
    *,
    specialist: str = "sales",
    is_booking: bool = False,
    has_write: bool = False,
    input_blocked: bool = False,
) -> OnlineEvalResult:
    """Deterministically evaluate a draft response for groundedness, relevance, and task completion.

    Never sets should_retry=True for booking/write flows so a judge failure never repeats a completed write.
    """
    text = (draft or "").strip()
    if not text:
        return OnlineEvalResult(
            passed=False,
            groundedness=0.0,
            relevance=0.0,
            task_completion=0.0,
            tool_verified=False,
            reasons=["empty_draft"],
            should_retry=not (is_booking or has_write or input_blocked),
        )

    lower = text.casefold()
    if input_blocked or is_booking or has_write:
        return OnlineEvalResult(
            passed=True,
            groundedness=1.0,
            relevance=1.0,
            task_completion=1.0,
            tool_verified=True,
            reasons=[],
            should_retry=False,
        )

    bullet_lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("• ")]
    if not bullet_lines:
        is_safe_notice = any(lower.startswith(prefix) for prefix in SAFE_FALLBACK_PREFIXES)
        return OnlineEvalResult(
            passed=is_safe_notice,
            groundedness=1.0 if is_safe_notice else 0.5,
            relevance=1.0 if is_safe_notice else 0.5,
            task_completion=1.0 if is_safe_notice else 0.5,
            tool_verified=is_safe_notice,
            reasons=[] if is_safe_notice else ["unstructured_ungrounded_reply"],
            should_retry=not is_safe_notice,
        )

    reasons: list[str] = []
    grounded_count = 0
    for line in bullet_lines:
        has_source = bool(SOURCE_URL.search(line))
        has_price = bool(PRICE_CLAIM.search(line))
        has_fresh_quote = "fresh quote: https://" in line.casefold()
        if has_price and not has_fresh_quote:
            reasons.append("unverified_price_claim")
            continue
        if has_source:
            grounded_count += 1
        else:
            reasons.append("missing_source_provenance")

    groundedness = round(grounded_count / len(bullet_lines), 4)

    constraints = query_constraints(query)
    relevant_count = 0
    for line in bullet_lines:
        ok = True
        brand = constraints.get("brand")
        if brand and brand.casefold() not in line.casefold():
            ok = False
            reasons.append(f"brand_mismatch:{brand}")
        max_price = constraints.get("max_price_inr")
        strict = bool(constraints.get("strict_budget"))
        if max_price is not None:
            m = PRICE_CLAIM.search(line)
            if m:
                quoted = Decimal(m[1].replace(",", ""))
                if (strict and quoted >= max_price) or (not strict and quoted > max_price):
                    ok = False
                    reasons.append("budget_violation")
        if ok:
            relevant_count += 1

    relevance = round(relevant_count / len(bullet_lines), 4)
    task_completion = 1.0 if groundedness >= 0.8 and relevance >= 0.8 else round((groundedness + relevance) / 2, 4)
    passed = groundedness >= 0.8 and relevance >= 0.8 and "budget_violation" not in reasons and "unverified_price_claim" not in reasons

    return OnlineEvalResult(
        passed=passed,
        groundedness=groundedness,
        relevance=relevance,
        task_completion=task_completion,
        tool_verified=groundedness >= 0.8,
        reasons=list(dict.fromkeys(reasons)),
        should_retry=not passed,
    )
