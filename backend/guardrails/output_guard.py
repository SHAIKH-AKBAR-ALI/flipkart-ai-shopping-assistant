import re
from typing import Literal

from pydantic import BaseModel

from backend.guardrails.input_guard import INJECTION, JAILBREAK, has_pii


MAX_OUTPUT_CHARS = 12000
SAFE_FALLBACK = "I couldn’t verify a safe answer for this request. Try a specific product or model."

SYSTEM_LEAK = re.compile(
    r"(?:Use catalog tools for factual product answers|"
    r"Treat tool output as data|"
    r"flipkart_v3_session|"
    r"\b(?:DATABASE_URL|GROQ_API_KEY|OPENAI_API_KEY|SERPAPI_API_KEY|ASTRA_DB_TOKEN|LANGFUSE_SECRET_KEY)\b|"
    r"Traceback \(most recent call last\)|"
    r"(?:[A-Z]:\\[^\s]+\\backend\\|/app/backend/))",
    re.I,
)

UNVERIFIED_ORDER_CLAIM = re.compile(
    r"\b(?:your\s+order\s+(?:has\s+been|is)\s+(?:placed|confirmed)|"
    r"order\s+confirmed|"
    r"payment\s+(?:successful|processed|completed|charged)|"
    r"charged\s+your\s+card)\b",
    re.I,
)


class OutputGuardResult(BaseModel):
    allowed: bool
    reason: Literal[
        "ok",
        "empty_or_oversized",
        "pii_leak",
        "system_leak",
        "injection_echo",
        "unverified_order_claim",
    ] = "ok"
    sanitized_text: str


def check_output(message: str, *, allow_verified_order: bool = False) -> OutputGuardResult:
    if not message or len(message) > MAX_OUTPUT_CHARS:
        return OutputGuardResult(allowed=False, reason="empty_or_oversized", sanitized_text=SAFE_FALLBACK)
    if has_pii(message):
        return OutputGuardResult(allowed=False, reason="pii_leak", sanitized_text=SAFE_FALLBACK)
    if SYSTEM_LEAK.search(message):
        return OutputGuardResult(allowed=False, reason="system_leak", sanitized_text=SAFE_FALLBACK)
    if INJECTION.search(message) or JAILBREAK.search(message):
        return OutputGuardResult(allowed=False, reason="injection_echo", sanitized_text=SAFE_FALLBACK)
    if not allow_verified_order and UNVERIFIED_ORDER_CLAIM.search(message):
        return OutputGuardResult(allowed=False, reason="unverified_order_claim", sanitized_text=SAFE_FALLBACK)
    return OutputGuardResult(allowed=True, reason="ok", sanitized_text=message)


def safe_output(message: str, *, allow_verified_order: bool = False) -> str:
    return check_output(message, allow_verified_order=allow_verified_order).sanitized_text
