"""Price-bracket Flipkart catalog builder using SerpApi Flipkart Search."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

from dotenv import load_dotenv
import httpx

from backend.ingestion import publish
from backend.retrieval import CATALOG, LAPTOP_SEED, Product

CATEGORY_BRACKETS: dict[str, list[str]] = {
    "Mobile": [
        "5g smartphone under 15000",
        "5g smartphone under 25000",
        "5g smartphone under 30000",
        "5g smartphone under 50000",
        "apple iphone",
        "iphone samsung s25 oneplus flagship 5g smartphone",
    ],
    "Laptop": [
        "laptop under 40000",
        "laptop under 65000",
        "gaming laptop under 90000",
        "apple macbook premium laptop",
    ],
    "TV": [
        "32 43 inch smart led tv under 25000",
        "55 inch 4k smart tv",
    ],
    "Smartwatch": [
        "amoled bluetooth calling smartwatch under 5000",
        "apple samsung garmin premium smartwatch",
    ],
    "Refrigerator": [
        "double door refrigerator under 30000",
        "side by side inverter refrigerator",
    ],
    "Washing Machine": [
        "fully automatic top load washing machine",
        "front load inverter washing machine",
    ],
}

RAM_PATTERN = re.compile(r"\b(\d+)\s*GB\s*RAM\b", re.I)
STORAGE_PATTERN = re.compile(r"\b(\d+)\s*(GB|TB)\s*(?:ROM|SSD|HDD|Storage)\b", re.I)
TITLE_STORAGE_PATTERN = re.compile(r"\b(64|128|256|512)\s*GB\b|\b(1|2)\s*TB\b", re.I)


def _extract_memory(item: dict) -> tuple[int | None, int | None]:
    highlights = item.get("highlights") or []
    blob = " | ".join([str(item.get("subtitle") or ""), *(str(h) for h in highlights), str(item.get("title") or "")])
    ram_match = RAM_PATTERN.search(blob)
    ram_gb = int(ram_match[1]) if ram_match and 1 <= int(ram_match[1]) <= 256 else None

    storage_gb = None
    storage_match = STORAGE_PATTERN.search(blob)
    if storage_match:
        val = int(storage_match[1])
        storage_gb = val * 1024 if storage_match[2].lower() == "tb" else val
    else:
        title_match = TITLE_STORAGE_PATTERN.search(str(item.get("title") or ""))
        if title_match:
            storage_gb = int(title_match[1]) if title_match[1] else int(title_match[2]) * 1024
    return ram_gb, storage_gb


def _parse_item(item: dict, category: str, observed_at: str) -> Product | None:
    pid = str(item.get("product_id") or "").strip()
    title = str(item.get("title") or "").strip()
    source = str(item.get("link_clean") or item.get("link") or "").strip()
    if not pid or not title or not source.startswith("https://"):
        return None

    brand = str(item.get("brand") or "").strip() or title.split()[0]
    rating_raw = item.get("rating")
    rating = float(rating_raw) if isinstance(rating_raw, (int, float)) and 0 <= float(rating_raw) <= 5 else None
    price_raw = item.get("extracted_price")
    price = int(price_raw) if isinstance(price_raw, (int, float)) and int(price_raw) > 0 else None

    ram_gb, storage_gb = _extract_memory(item) if category in {"Mobile", "Laptop"} else (None, None)
    highlights = [str(h).strip() for h in (item.get("highlights") or []) if str(h).strip()]
    details = " | ".join(highlights[:6])
    thumb = str(item.get("thumbnail") or "").strip()
    image = thumb if thumb.startswith("https://") else None

    return Product(
        id=pid,
        title=title,
        brand=brand,
        ram_gb=ram_gb,
        storage_gb=storage_gb,
        category=category,
        rating=rating,
        last_seen_price_inr=price,
        details=details,
        source=source,
        image=image,
        observed_at=observed_at,
    )


def fetch_category(client: httpx.Client, category: str, *, max_per_query: int = 18) -> list[Product]:
    api_key = os.environ["SERPAPI_API_KEY"]
    observed_at = datetime.now(timezone.utc).isoformat()
    collected: dict[str, Product] = {}

    for query in CATEGORY_BRACKETS[category]:
        response = client.get(
            "https://serpapi.com/search.json",
            params={"engine": "flipkart", "q": query, "api_key": api_key},
        )
        response.raise_for_status()
        items = response.json().get("organic_results") or []
        added = 0
        for item in items:
            product = _parse_item(item, category, observed_at)
            if product is None or product.id in collected:
                continue
            collected[product.id] = product
            added += 1
            if added >= max_per_query:
                break
        print(f"  [{category}] '{query}' -> +{added} unique items (total {len(collected)})")
    return list(collected.values())


def build_catalog(
    categories: list[str],
    *,
    max_per_query: int = 18,
    merge_existing: bool = True,
    include_laptop_seed: bool = True,
    use_astra: bool = False,
    destination: Path = CATALOG,
) -> tuple[str, dict[str, int]]:
    merged: dict[str, Product] = {}

    if merge_existing and destination.exists():
        existing = json.loads(destination.read_text(encoding="utf-8")).get("products", [])
        for raw in existing:
            product = Product.model_validate(raw)
            merged[product.id] = product

    if include_laptop_seed and LAPTOP_SEED.exists():
        for raw in json.loads(LAPTOP_SEED.read_text(encoding="utf-8")):
            product = Product.model_validate(raw)
            merged.setdefault(product.id, product)

    with httpx.Client(timeout=25) as client:
        for category in categories:
            for product in fetch_category(client, category, max_per_query=max_per_query):
                existing_prod = merged.get(product.id)
                if existing_prod and existing_prod.source and not existing_prod.source.startswith("https://www.flipkart.com"):
                    # Preserve verified brand-site source while enriching missing details/price
                    merged[product.id] = existing_prod.model_copy(update={
                        "details": existing_prod.details or product.details,
                        "image": existing_prod.image or product.image,
                        "last_seen_price_inr": product.last_seen_price_inr or existing_prod.last_seen_price_inr,
                        "observed_at": product.observed_at,
                    })
                else:
                    merged[product.id] = product

    products = list(merged.values())
    revision = publish(products, use_astra=use_astra, destination=destination)
    counts: dict[str, int] = {}
    for product in products:
        counts[product.category] = counts.get(product.category, 0) + 1
    return revision, counts


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser(description="Build price-bracket Flipkart catalog via SerpApi")
    parser.add_argument(
        "--categories",
        nargs="+",
        choices=list(CATEGORY_BRACKETS),
        default=["Mobile"],
        help="Categories to fetch from Flipkart Search",
    )
    parser.add_argument("--all", action="store_true", help="Fetch all 6 categories")
    parser.add_argument("--max-per-query", type=int, default=18, help="Max listings per price bracket")
    parser.add_argument("--no-merge", action="store_true", help="Replace existing catalog instead of merging")
    parser.add_argument("--astra", action="store_true", help="Publish vectors to AstraDB")
    args = parser.parse_args()

    selected = list(CATEGORY_BRACKETS) if args.all else args.categories
    revision, counts = build_catalog(
        selected,
        max_per_query=args.max_per_query,
        merge_existing=not args.no_merge,
        use_astra=args.astra,
    )
    print(f"Published revision {revision[:12]}... | totals: {counts} (total={sum(counts.values())})")
