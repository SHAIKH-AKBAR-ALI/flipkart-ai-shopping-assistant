import re
from decimal import Decimal

from backend.retrieval import observation, tokens


GREETING = re.compile(r"^(?:hi|hello|hey|namaste|thanks|thank you)[ .!]*$", re.I)
FOLLOW_UP = re.compile(r"\b(?:it|that one|this one|same model|what about)\b", re.I)
BUDGET = re.compile(
    r"(?:\b(under|below|up to|within|budget(?: of)?|maximum|max)\s*(?:₹|rs\.?\s*|inr\s*)?)"
    r"([\d,]+(?:\.\d{1,2})?)\s*(k\b)?", re.I,
)
STORAGE = re.compile(r"\b(\d+)\s*(gb|tb)\s*(storage|rom|ssd|ram)?\b", re.I)
BRANDS = (
    "Samsung", "Apple", "Motorola", "Realme", "Redmi", "Xiaomi", "POCO", "Vivo",
    "OPPO", "OnePlus", "Google", "Nothing", "iQOO", "Infinix", "Tecno", "CMF",
    "HP", "Lenovo", "Dell", "ASUS", "Acer", "MSI",
    "LG", "Sony", "TCL", "Hisense", "Whirlpool", "Haier", "Bosch", "IFB",
    "boAt", "Noise", "Fire-Boltt", "Amazfit", "Garmin",
)
CATEGORIES = {
    "Mobile": r"phones?|mobiles?|smartphones?",
    "Laptop": r"laptops?|notebooks?",
    "TV": r"tvs?|televisions?",
    "Smartwatch": r"smart\s*watches?|smart\s*watch",
    "Refrigerator": r"refrigerators?|fridges?",
    "Washing Machine": r"washing machines?|washers?",
}
STOP_TERMS = set(tokens(
    "a an the for with and or to me is on in under below budget up within of my should i what "
    "about show give suggest find please best good buy book purchase phone phones mobile mobiles "
    "smartphone smartphones price prices cost pricing specifications specs compare comparison "
    "versus vs model latest 4g 5g gb tb storage rom ram ssd offer offers emi stock check "
    "hey hi hello can you tell need want looking really some top recommend"
))
MODEL_TOKEN = re.compile(r"(?=.*[a-z])(?=.*\d)[a-z0-9]+$")
COMPARE_SPLIT = re.compile(r"\b(?:vs\.?|versus|compared to|compare with)\b", re.I)
COMPARE_PREFIX = re.compile(r"^\s*(?:please\s+)?(?:compare|difference between|diff between)\s+", re.I)
AND_SPLIT = re.compile(r"\s+(?:and|or|,)\s+", re.I)


def resolve_query(message, history):
    if FOLLOW_UP.search(message) and history:
        return f"{message}\nPrevious request: {history[-1]}"[:2000]
    return message


def query_constraints(query):
    constraints = {}
    if budget := BUDGET.search(query):
        amount = Decimal(budget[2].replace(",", "")) * (1000 if budget[3] else 1)
        if amount > 0:
            constraints["max_price_inr"] = amount
            constraints["strict_budget"] = budget[1].casefold() in {"under", "below"}
    for match in STORAGE.finditer(query):
        value = int(match[1]) * (1024 if match[2].lower() == "tb" else 1)
        if (match[3] or "").casefold() != "ram" and (value >= 32 or match[3]):
            constraints["storage_gb"] = value
            break
    brands = [brand for brand in BRANDS if re.search(rf"\b{brand}\b", query, re.I)]
    if len(brands) == 1:
        constraints["brand"] = brands[0]
    categories = [category for category, pattern in CATEGORIES.items() if re.search(rf"\b(?:{pattern})\b", query, re.I)]
    if len(categories) == 1:
        constraints["category"] = categories[0]
    return constraints


def rewrite_query(query):
    cleaned = BUDGET.sub(" ", query)
    kept = [term for term in tokens(cleaned) if term not in STOP_TERMS]
    return " ".join(kept)


def decompose_query(query):
    """Split multi-product comparison queries into sub-queries while preserving constraints."""
    stripped = COMPARE_PREFIX.sub("", query).strip()
    parts = [part.strip(" ?!.") for part in COMPARE_SPLIT.split(stripped) if part.strip(" ?!.")]
    if len(parts) < 2 and COMPARE_PREFIX.search(query):
        parts = [part.strip(" ?!.") for part in AND_SPLIT.split(stripped) if part.strip(" ?!.")]
    if len(parts) < 2:
        return [query]
    cleaned = [rewrite_query(part) or part for part in parts[:4]]
    return [part for part in dict.fromkeys(cleaned) if part]


def check_constraints(product, *, brand=None, category=None, storage_gb=None, min_rating=None, **_ignored):
    if brand and product.get("brand", "").casefold() != brand.casefold():
        return False
    if category and product.get("category", "").casefold() != category.casefold():
        return False
    if storage_gb is not None and product.get("storage_gb") != storage_gb:
        return False
    if min_rating is not None:
        rating = product.get("rating")
        if rating is None or rating < min_rating:
            return False
    return True


def relevant(query, product):
    if query.casefold() == product.get("id", "").casefold():
        return True
    title_terms = set(tokens(product["title"]))
    product_query = BUDGET.sub("", STORAGE.sub("", query))
    terms = set(tokens(product_query)) - STOP_TERMS
    models = {term for term in terms if MODEL_TOKEN.fullmatch(term)}
    if re.search(r"\b(?:iphone|pixel|galaxy)\s+\d+\b", product_query, re.I):
        models.update(re.findall(r"\b(?:iphone|pixel|galaxy)\s+(\d+)\b", product_query, re.I))
    if models and not models.issubset(title_terms):
        return False
    generic = set(tokens(" ".join(category for category in CATEGORIES))) | {
        "laptops", "notebooks", "tvs", "televisions", "smartwatches", "fridges", "washers",
    }
    terms = {term for term in terms - generic if not term[0].isdigit()}
    evidence = title_terms | set(tokens(product.get("details", ""))) | set(tokens(product.get("brand", "")))
    return not terms or bool(terms & evidence)


def evaluate_retrieval(query, results, **filters):
    matches = [
        row for row in results
        if relevant(query, row) and check_constraints(row, **filters)
    ]
    if not matches:
        return {
            "matches": [],
            "evidence": "insufficient",
            "retrieval_confidence": "low",
            "confidence_score": 0.0,
        }
    query_terms = set(tokens(rewrite_query(query)))
    top_text = set(tokens(f"{matches[0].get('title', '')} {matches[0].get('brand', '')} {matches[0].get('details', '')}"))
    overlap = len(query_terms & top_text) / len(query_terms) if query_terms else 0.7
    score = round(min(1.0, 0.5 * overlap + 0.5 * min(len(matches) / 3, 1.0)), 3)
    confidence = "high" if score >= 0.7 else "medium" if score >= 0.4 else "low"
    return {
        "matches": matches,
        "evidence": "matched",
        "retrieval_confidence": confidence,
        "confidence_score": score,
    }


def corrective_search(retrieve, query, *, tracer=None, max_retries=2, **filters):
    """Bounded corrective retrieval: evaluate -> rewrite/decompose on miss -> preserve hard filters."""
    with observation(tracer, "evaluate"):
        result = retrieve(query, tracer=tracer, **filters)
        if "revision" not in result:
            return result
        evaluation = evaluate_retrieval(query, result["results"], **filters)
        matches = evaluation["matches"]
        retry_count = 0
        rewritten_query = None

        # Retry 1: noise-stripped rewrite preserving all hard constraints.
        if not matches and retry_count < max_retries:
            candidate = rewrite_query(query)
            if candidate and candidate != " ".join(tokens(query)):
                retry_count += 1
                rewritten_query = candidate
                result = retrieve(candidate, tracer=tracer, **filters)
                evaluation = evaluate_retrieval(candidate, result["results"], **filters)
                matches = evaluation["matches"]

        # Retry 2: decompose multi-entity queries (e.g., comparisons) without relaxing filters.
        if not matches and retry_count < max_retries:
            sub_queries = decompose_query(query)
            if len(sub_queries) > 1:
                retry_count += 1
                rewritten_query = " | ".join(sub_queries)
                merged = {}
                for sub in sub_queries:
                    sub_res = retrieve(sub, tracer=tracer, **filters)
                    sub_eval = evaluate_retrieval(sub, sub_res.get("results", []), **filters)
                    for row in sub_eval["matches"]:
                        merged.setdefault(row["id"], row)
                matches = list(merged.values())[:filters.get("limit", 5)]
                evaluation = {
                    "matches": matches,
                    "evidence": "matched" if matches else "insufficient",
                    "retrieval_confidence": "medium" if matches else "low",
                    "confidence_score": 0.65 if matches else 0.0,
                }

        return {
            **result,
            "results": matches,
            "evidence": evaluation["evidence"],
            "retrieval_confidence": evaluation["retrieval_confidence"],
            "confidence_score": evaluation["confidence_score"],
            "retried": retry_count > 0,
            "retry_count": retry_count,
            "rewritten_query": rewritten_query,
            "external_lookup_recommended": evaluation["evidence"] == "insufficient",
        }
