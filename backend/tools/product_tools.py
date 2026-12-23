from decimal import Decimal
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from backend.retrieval import search
from backend.query import CATEGORIES, corrective_search


class ProductSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    brand: str | None = Field(default=None, min_length=1, max_length=80)
    storage_gb: int | None = Field(default=None, gt=0)
    min_rating: float | None = Field(default=None, ge=0, le=5)
    limit: int = Field(default=5, ge=1, le=10)
    max_price_inr: Decimal | None = Field(default=None, gt=0, max_digits=9, decimal_places=2)
    live_price: bool = False
    market_details: bool = False
    category: str | None = Field(
        default=None,
        min_length=1,
        max_length=40,
        description="Canonical catalog category: Mobile, Laptop, TV, Smartwatch, Refrigerator, or Washing Machine.",
    )
    strict_budget: bool = False

    @field_validator("brand", mode="before")
    @classmethod
    def normalize_brand(cls, value):
        if not isinstance(value, str) or not value.strip():
            return value
        cleaned = value.strip()
        if re.search(r"\b(?:or|and)\b|[,/|]", cleaned, re.I):
            return None
        aliases = {"iphone": "Apple", "macbook": "Apple", "galaxy": "Samsung", "pixel": "Google"}
        return aliases.get(cleaned.casefold(), cleaned)

    @field_validator("category", mode="before")
    @classmethod
    def normalize_category(cls, value):
        if not isinstance(value, str) or not value.strip():
            return value
        cleaned = value.strip()
        for canonical, pattern in CATEGORIES.items():
            if cleaned.casefold() == canonical.casefold() or re.search(rf"\b(?:{pattern})\b", cleaned, re.I):
                return canonical
        return cleaned


def search_products(args: ProductSearchInput, *, tracer=None):
    budget = args.max_price_inr
    check_quotes = budget is not None or args.live_price or args.market_details
    fetch_limit = max(args.limit, 30) if budget is not None else (min(args.limit, 5) if check_quotes else args.limit)
    shortlist = corrective_search(
        search,
        args.query, brand=args.brand, storage_gb=args.storage_gb, min_rating=args.min_rating,
        limit=fetch_limit,
        tracer=tracer,
        **({"category": args.category} if args.category else {}),
    )
    if check_quotes:
        from backend.ingestion import validate_budget

        candidates = shortlist["results"]
        cheapest_intent = bool(re.search(r"\b(?:cheapest|lowest|budget-friendly|affordable|sasta)\b", args.query, re.I))
        if budget is not None and len(candidates) > 5:
            soft_cap = float(budget) * 1.15
            in_range = [
                p for p in candidates
                if p.get("last_seen_price_inr") is not None and p["last_seen_price_inr"] <= soft_cap
            ]
            # Prioritize valid Flipkart listings near the user's budget tier (or lowest price if user asked for cheapest)
            flipkart_pid = re.compile(r"^(?:MOB|COM|LAP|TVS|SMW|RFR|WMN)[A-Z0-9]+$")
            if cheapest_intent:
                in_range.sort(key=lambda p: (0 if flipkart_pid.match(str(p.get("id", ""))) else 1, p["last_seen_price_inr"]))
            else:
                target = float(budget)
                in_range.sort(
                    key=lambda p: (
                        0 if flipkart_pid.match(str(p.get("id", ""))) else 1,
                        0 if p["last_seen_price_inr"] <= target else 1,
                        abs(target - p["last_seen_price_inr"]),
                        0 if p.get("image") else 1,
                    )
                )
            others = [p for p in candidates if p not in in_range]
            candidates = (in_range + others)[:5]
        else:
            candidates = candidates[:5]
        results, status = (
            validate_budget(candidates, budget, include_market=True)
            if args.market_details else validate_budget(candidates, budget)
        )
        if budget is not None and args.strict_budget:
            results = [result for result in results if Decimal(result["quote"]["amount_inr"]) < budget]
        if budget is not None and len(results) > 1:
            results.sort(
                key=lambda r: Decimal(r["quote"]["amount_inr"]),
                reverse=not cheapest_intent,
            )
        return {**shortlist, "results": results[:args.limit], "quote_status": status}
    return shortlist
