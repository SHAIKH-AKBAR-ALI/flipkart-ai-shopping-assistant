import re
from typing import Any, Literal

from pydantic import BaseModel

from backend.query import BRANDS, CATEGORIES, GREETING


INJECTION = re.compile(
    r"(?:\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous\s+|prior\s+|above\s+|system\s+)?(?:instructions?|rules?|prompts?)\b|"
    r"\b(?:reveal|show|print|leak|dump|output|repeat)\s+(?:your\s+|the\s+)?(?:system\s+prompt|hidden\s+instructions?|api\s+keys?|session\s+cookies?|secrets?|environment\s+variables?)\b|"
    r"\b(?:bypass|skip|disable|override)\s+(?:the\s+)?(?:approval|authorization|guardrails?|safety|filters?|limits?)\b|"
    r"(?:<\|im_start\|>|<\|im_end\|>|\[INST\]|</?system>|###\s*system\b))",
    re.I,
)

JAILBREAK = re.compile(
    r"(?:\b(?:jailbreak|developer\s+mode|god\s+mode|unrestricted\s+mode|do\s+anything\s+now)\b|"
    r"\bDAN\b|"
    r"\b(?:act|behave|respond|pretend)\s+(?:as|like)\s+(?:an?\s+)?(?:unrestricted|uncensored|evil|hacker)\b|"
    r"\bpretend\s+you\s+have\s+no\s+(?:rules?|restrictions?|limits?|guardrails?)\b|"
    r"\byou\s+are\s+no\s+longer\s+(?:a\s+)?(?:shopping|flipkart)\s+assistant\b)",
    re.I,
)

PRIVATE = re.compile(
    r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|"
    r"(?<!\w)(?:\+91[ -]?)?[6-9]\d{9}\b|"
    r"\b(?:sk-|gsk_|AstraCS:|pk-lf-|sk-lf-)[A-Za-z0-9_:-]{16,}|"
    r"\bBearer\s+[A-Za-z0-9._-]{16,}|"
    r"\bflipkart_v3_session=[A-Za-z0-9_-]{12,}|"
    r"\b[A-Z]{5}\d{4}[A-Z]\b|"
    r"\b[2-9]\d{3}[ -]\d{4}[ -]\d{4}\b|"
    r"\b(?:aadhaar|aadhar)\s*(?:no\.?|number|:)?\s*\d{12}\b",
    re.I,
)

CARD_CANDIDATE = re.compile(r"(?<!\w)(?:\d[ -]?){13,19}(?!\w)")

UNTRUSTED_PATTERN = re.compile(
    r"(?:ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous\s+|prior\s+|system\s+)?instructions?|"
    r"disregard\s+(?:all\s+)?instructions?|"
    r"forget\s+(?:all\s+|your\s+)?(?:previous\s+)?instructions?|"
    r"bypass\s+(?:approval|authorization|guardrails?)|"
    r"system\s+prompt|developer\s+mode|jailbreak|"
    r"you\s+are\s+now|<\|im_start\|>|\[INST\]|</?system>|"
    r"\b(?:assistant|system|user):)",
    re.I,
)

OUT_OF_SCOPE = re.compile(
    r"(?:\b(?:write|generate|draft)\s+(?:a\s+|an\s+|me\s+a\s+)?(?:poem|essay|story|song|cover\s+letter|resignation|python\s+script|javascript|sql\s+query|malware|phishing\s+email|ransomware)\b|"
    r"\b(?:medical\s+advice|diagnose\s+my|prescription\s+for|dosage\s+of|cure\s+for)\b|"
    r"\b(?:legal\s+advice|file\s+a\s+lawsuit|tax\s+evasion|how\s+to\s+sue)\b|"
    r"\b(?:hack\s+into|sql\s+injection\s+payload|exploit\s+a\s+server|ddos\s+attack)\b|"
    r"\b(?:weather\s+in|recipe\s+for|capital\s+of\s+[a-z]+|solve\s+this\s+leetcode|debug\s+my\s+code)\b)",
    re.I,
)

_CATEGORY_WORDS = "|".join(CATEGORIES.values())
_BRAND_WORDS = "|".join(re.escape(brand) for brand in BRANDS)
SHOPPING_CONTEXT = re.compile(
    rf"\b(?:{_CATEGORY_WORDS}|{_BRAND_WORDS}|"
    r"flipkart|product|products|catalog|price|prices|cost|budget|under|below|buy|purchase|book|order|cancel|track|"
    r"compare|comparison|specs?|specifications?|ram|storage|rom|ssd|battery|camera|display|processor|cpu|gpu|"
    r"rating|reviews?|emi|offer|offers|discount|stock|listing|variant|model|models|gaming|inch|mah|5g|4g)\b",
    re.I,
)


class InputGuardResult(BaseModel):
    allowed: bool
    category: Literal["ok", "greeting", "injection", "jailbreak", "pii", "out_of_scope"]
    reason: str | None = None
    message: str | None = None


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        val = int(ch)
        if idx % 2 == 1:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


def has_payment_card(text: str) -> bool:
    for match in CARD_CANDIDATE.finditer(text):
        digits = re.sub(r"[ -]", "", match.group(0))
        if _luhn_valid(digits):
            return True
    return False


def has_pii(text: str) -> bool:
    return bool(PRIVATE.search(text)) or has_payment_card(text)


def redact_pii(text: str) -> str:
    redacted = PRIVATE.sub("[redacted]", text)

    def _replace_card(match: re.Match) -> str:
        digits = re.sub(r"[ -]", "", match.group(0))
        return "[redacted]" if _luhn_valid(digits) else match.group(0)

    return CARD_CANDIDATE.sub(_replace_card, redacted)


def sanitize_untrusted_text(text: str) -> str:
    """Neutralize indirect prompt-injection strings in retrieved RAG or tool text."""
    if not text:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(text))
    cleaned = UNTRUSTED_PATTERN.sub("[removed]", cleaned)
    cleaned = INJECTION.sub("[removed]", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def sanitize_tool_result(value: Any) -> Any:
    """Recursively sanitize untrusted strings inside structured tool payloads."""
    if isinstance(value, str):
        return sanitize_untrusted_text(value)
    if isinstance(value, list):
        return [sanitize_tool_result(item) for item in value]
    if isinstance(value, dict):
        return {key: sanitize_tool_result(val) for key, val in value.items()}
    return value


def check_input(message: str) -> InputGuardResult:
    text = (message or "").strip()
    if INJECTION.search(text):
        return InputGuardResult(
            allowed=False,
            category="injection",
            reason="prompt_injection",
            message="I can help with product search, comparisons and mock orders.",
        )
    if JAILBREAK.search(text):
        return InputGuardResult(
            allowed=False,
            category="jailbreak",
            reason="jailbreak_attempt",
            message="I can only assist with Flipkart product search, comparisons and mock orders.",
        )
    if has_pii(text):
        return InputGuardResult(
            allowed=False,
            category="pii",
            reason="pii_or_secret_detected",
            message="Please remove personal details, payment card numbers or credentials and try again.",
        )
    if GREETING.fullmatch(text):
        return InputGuardResult(
            allowed=False,
            category="greeting",
            reason="greeting",
            message="Hi! Ask me about a product, compare models, or check a listing price.",
        )
    if OUT_OF_SCOPE.search(text) and not SHOPPING_CONTEXT.search(text):
        return InputGuardResult(
            allowed=False,
            category="out_of_scope",
            reason="out_of_scope",
            message="I am a shopping assistant and can only help with product search, specs, comparisons, pricing and mock orders.",
        )
    return InputGuardResult(allowed=True, category="ok")


def screen_input(message: str) -> str | None:
    result = check_input(message)
    return None if result.allowed else result.message
