import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from backend.guardrails.input_guard import INJECTION, JAILBREAK, has_pii, sanitize_tool_result


WRITE_TOOLS = frozenset({
    "create_order",
    "cancel_order",
    "delete_order",
    "place_order",
    "update_order",
    "charge_payment",
})

MAX_TOOL_RESULT_CHARS = 8000


class ToolGuardDecision(BaseModel):
    allowed: bool
    reason: str | None = None
    validated_args: Any = None
    error_message: str | None = None


class ExecutionBudget(BaseModel):
    max_iterations: int = Field(default=3, ge=1)
    max_tool_calls: int = Field(default=2, ge=1)
    max_tokens: int = Field(default=4000, ge=256)
    iterations_used: int = 0
    tool_calls_used: int = 0
    tokens_used: int = 0

    @staticmethod
    def estimate_tokens(text: str) -> int:
        if not text:
            return 0
        return max(1, (len(text) + 3) // 4)

    def can_iterate(self) -> bool:
        return self.iterations_used < self.max_iterations and self.tokens_used < self.max_tokens

    def can_call_tool(self) -> bool:
        return self.tool_calls_used < self.max_tool_calls and self.tokens_used < self.max_tokens

    def record_iteration(self) -> None:
        self.iterations_used += 1

    def record_tool_call(self) -> None:
        self.tool_calls_used += 1

    def record_text(self, text: str) -> None:
        self.tokens_used += self.estimate_tokens(text)

    @property
    def exhausted(self) -> bool:
        return (
            self.iterations_used >= self.max_iterations
            or self.tokens_used >= self.max_tokens
        )


def authorize_tool(specialist: str, tool_name: str, allowed_tools: tuple[str, ...]) -> ToolGuardDecision:
    if tool_name in WRITE_TOOLS:
        return ToolGuardDecision(
            allowed=False,
            reason="write_requires_hitl_approval",
            error_message="Tool is unavailable: order write actions require explicit user approval.",
        )
    if tool_name not in allowed_tools:
        return ToolGuardDecision(
            allowed=False,
            reason="tool_not_authorized",
            error_message="Tool is unavailable for this specialist.",
        )
    return ToolGuardDecision(allowed=True)


def validate_tool_call(
    specialist: str,
    tool_name: str,
    raw_arguments: str | dict[str, Any],
    allowed_tools: tuple[str, ...],
    registry: dict[str, tuple[type[BaseModel], Any, str]],
    *,
    user_constraints: dict[str, Any] | None = None,
    market_requested: bool = False,
    price_requested: bool = False,
) -> ToolGuardDecision:
    auth = authorize_tool(specialist, tool_name, allowed_tools)
    if not auth.allowed:
        return auth
    if tool_name not in registry:
        return ToolGuardDecision(
            allowed=False,
            reason="unknown_tool",
            error_message="Tool is unavailable.",
        )

    raw_text = raw_arguments if isinstance(raw_arguments, str) else json.dumps(raw_arguments)
    if INJECTION.search(raw_text) or JAILBREAK.search(raw_text) or has_pii(raw_text):
        return ToolGuardDecision(
            allowed=False,
            reason="unsafe_tool_arguments",
            error_message="Tool arguments failed safety validation.",
        )

    schema = registry[tool_name][0]
    constraints = user_constraints or {}
    try:
        args = (
            schema.model_validate_json(raw_arguments)
            if isinstance(raw_arguments, str)
            else schema.model_validate(raw_arguments)
        )
        if tool_name == "search_products":
            merged = {
                **args.model_dump(),
                **constraints,
                "market_details": bool(market_requested),
                "live_price": bool(price_requested),
            }
            if merged.get("limit", 5) > 10:
                merged["limit"] = 10
            args = schema.model_validate(merged)
        if tool_name == "compare_products" and "max_price_inr" in constraints:
            return ToolGuardDecision(
                allowed=False,
                reason="budget_comparison_requires_search",
                error_message="Use product search for a budget-qualified comparison.",
            )
    except ValidationError:
        return ToolGuardDecision(
            allowed=False,
            reason="schema_validation_failed",
            error_message="Tool arguments failed validation.",
        )
    return ToolGuardDecision(allowed=True, validated_args=args)


def validate_tool_result(result: dict[str, Any], *, max_chars: int = MAX_TOOL_RESULT_CHARS) -> dict[str, Any]:
    """Sanitize untrusted strings in tool outputs and bound payload size."""
    sanitized = sanitize_tool_result(result)
    serialized = json.dumps(sanitized, default=str)
    if len(serialized) > max_chars and isinstance(sanitized, dict) and isinstance(sanitized.get("results"), list):
        trimmed = dict(sanitized)
        trimmed["results"] = sanitized["results"][:3]
        trimmed["truncated"] = True
        return trimmed
    return sanitized
