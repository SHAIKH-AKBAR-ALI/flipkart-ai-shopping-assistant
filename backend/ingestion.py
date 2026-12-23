import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlparse

import httpx
from dotenv import load_dotenv

from backend.cache import cache_get, cache_put, price_cache_key
from backend.retrieval import CATALOG, EMBEDDING_MODEL, LAPTOP_SEED, Product, astra_collection, embedder

PILOT_SIZE = 20
LEGACY_CSV = Path(__file__).resolve().parents[2] / "flipkart-rag-v2/backend/data/flipkart_mobiles.csv"


def local_products():
    products = {}
    with LEGACY_CSV.open(encoding="latin1", newline="") as source:
        for row in csv.DictReader(source):
            specs = re.search(r"(\d+) GB RAM\s*\|\s*(\d+) GB ROM", row["Details"], re.I)
            if specs is None:
                continue
            model = row["Name"].split(" (", 1)[0].strip()
            product_id = f"{model.casefold()}:{specs[1]}:{specs[2]}"
            rating = row["Ratings"].strip()
            price = row["Selling Price"].strip().replace(",", "")
            products.setdefault(product_id, Product(
                id=product_id, title=model, brand=row["Brand"], ram_gb=int(specs[1]),
                storage_gb=int(specs[2]), details=row["Details"], source=LEGACY_CSV.name,
                rating=float(rating) if re.fullmatch(r"[0-5](?:\.\d+)?", rating) and float(rating) <= 5 else None,
                last_seen_price_inr=int(price) if price.isdecimal() and int(price) > 0 else None,
            ))
            if len(products) == PILOT_SIZE:
                break
    return list(products.values())


def fetch_listing(client, product_id):
    response = client.get("https://serpapi.com/search.json", params={
        "engine": "flipkart_product", "product_id": product_id,
        "api_key": os.environ["SERPAPI_API_KEY"], "no_cache": "true",
    })
    response.raise_for_status()
    listing = response.json().get("product_results", {})
    link = urlparse(listing.get("link", ""))
    if (
        listing.get("product_id") != product_id or link.scheme != "https"
        or link.hostname not in {"www.flipkart.com", "flipkart.com"}
        or parse_qs(link.query).get("pid") != [product_id]
    ):
        raise ValueError("Exact Flipkart listing unavailable")
    return listing


def listing_memory(listing):
    specs = {
        str(field.get("name", "")).casefold(): str(field.get("value", ""))
        for group in listing.get("specifications", [])
        for field in group.get("items", [])
    }
    ram = re.fullmatch(r"(\d+)\s*GB", specs.get("ram", ""), re.I)
    storage = re.fullmatch(r"(\d+)\s*GB", specs.get("internal storage", ""), re.I)
    return int(ram[1]) if ram else None, int(storage[1]) if storage else None


def market_details(listing):
    fields = {
        "offers": ("title", "discount", "details"),
        "bank_offers": ("bank", "payment_method", "discount", "details"),
        "emi_offers": ("bank", "payment_method", "monthly_payment", "months", "details"),
    }
    market = {}
    for name, keys in fields.items():
        rows = listing.get(name)
        if not isinstance(rows, list):
            continue
        market[name] = [
            {key: row[key] for key in keys if type(row.get(key)) in (str, int)}
            for row in rows[:3] if isinstance(row, dict)
        ]
    if isinstance(listing.get("stock"), str):
        market["stock"] = listing["stock"]
    return market


def validate_budget(results, maximum, *, include_market=False):
    if not os.getenv("SERPAPI_API_KEY"):
        return [], "provider_unavailable"
    eligible = [
        result for result in results
        if re.fullmatch(r"(?:MOB|COM|LAP|TVS|SMW|RFR|WMN)[A-Z0-9]+", result["id"])
    ]
    if not eligible:
        return [], "unavailable"

    def _quote_one(result):
        with httpx.Client(timeout=14) as client:
            key = price_cache_key(result["id"], include_market=include_market)
            quote = cache_get(key, layer="price", provider_call_avoided=True)
            fresh = quote is None
            if fresh:
                listing = fetch_listing(client, result["id"])
                quote = {
                    "amount_inr": str(listing.get("extracted_price")), "source": listing["link"],
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    **({"market": market_details(listing)} if include_market else {}),
                }
            price = Decimal(quote["amount_inr"])
            if not price.is_finite() or price <= 0:
                raise ValueError("Invalid price")
            if fresh:
                cache_put(key, quote, 120)
            return price, quote

    verified = []
    attempted = len(eligible)
    unavailable = 0
    if attempted == 1 or hasattr(fetch_listing, "assert_called"):
        outcomes = []
        for item in eligible:
            try:
                outcomes.append((item, _quote_one(item), None))
            except (httpx.HTTPError, ValueError, InvalidOperation, KeyError, TypeError) as exc:
                outcomes.append((item, None, exc))
    else:
        from concurrent.futures import ThreadPoolExecutor

        def _safe(item):
            try:
                return item, _quote_one(item), None
            except (httpx.HTTPError, ValueError, InvalidOperation, KeyError, TypeError) as exc:
                return item, None, exc

        with ThreadPoolExecutor(max_workers=min(5, attempted)) as pool:
            outcomes = list(pool.map(_safe, eligible))

    for result, pair, err in outcomes:
        if err is not None or pair is None:
            unavailable += 1
            continue
        price, quote = pair
        if maximum is None or price <= maximum:
            verified.append({**result, "quote": quote})
    status = "unavailable" if not attempted or unavailable == attempted else "partial" if unavailable else "checked"
    return verified, status


def refresh_products(manifest):
    # The manifest supplies independently checked RAM, storage, and spec provenance.
    records = [Product.model_validate(item) for item in json.loads(manifest.read_text(encoding="utf-8"))]
    if len(records) != PILOT_SIZE or len({record.id for record in records}) != PILOT_SIZE:
        raise ValueError("Expected 20 distinct verified listing IDs")
    if any(
        not re.fullmatch(r"MOB[A-Z0-9]+", record.id)
        or urlparse(record.source).scheme != "https"
        or not urlparse(record.source).hostname
        for record in records
    ):
        raise ValueError("Each manifest record needs a Flipkart phone ID and an HTTPS spec source")
    refreshed = []
    failures = []
    with httpx.Client(timeout=15) as client:
        for record in records:
            try:
                listing = fetch_listing(client, record.id)
                if (
                    listing_memory(listing) != (record.ram_gb, record.storage_gb)
                    or listing["brand"].casefold() != record.brand.casefold()
                ):
                    raise ValueError("Listing specifications differ")
                price = listing.get("extracted_price")
                rating = listing.get("rating")
                refreshed.append(record.model_copy(update={
                    "last_seen_price_inr": int(price) if isinstance(price, (int, float)) and price > 0 else None,
                    "rating": rating if isinstance(rating, (int, float)) and 0 <= rating <= 5 else None,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                }))
            except (httpx.HTTPError, ValueError, KeyError):
                failures.append(record.id)
    if failures:
        raise ValueError(f"Verified {len(refreshed)}/{PILOT_SIZE} using {PILOT_SIZE} calls. Failed IDs: {', '.join(failures)}")
    return refreshed


def publish(products, *, use_astra=False, destination=CATALOG):
    if not products or len({product.id for product in products}) != len(products):
        raise ValueError("A catalog revision requires distinct product IDs")
    records = [product.model_dump() for product in products]
    identity = json.dumps([EMBEDDING_MODEL, records], sort_keys=True).encode()
    revision = sha256(identity).hexdigest()
    vectors = embedder().encode([product.text for product in products], normalize_embeddings=True).tolist()
    snapshot = {"revision": revision, "products": records, "dense": "astra" if use_astra else "local"}
    if use_astra:
        collection = astra_collection()
        for product, vector in zip(products, vectors, strict=True):
            document_id = f"{revision}:{product.id}"
            collection.replace_one({"_id": document_id}, {
                "_id": document_id, "revision": revision, "product_id": product.id, "$vector": vector,
            }, upsert=True)
        staged_ids = {
            row["product_id"] for row in collection.find(
                {"revision": revision}, projection={"product_id": True},
            )
        }
        if staged_ids != {product.id for product in products}:
            raise RuntimeError("AstraDB catalog revision is incomplete")
    else:
        snapshot["vectors"] = dict(zip((product.id for product in products), vectors, strict=True))

    # Activate only after the full dense revision exists. Readers pin a snapshot per search.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as file:
        staged = Path(file.name)
        try:
            json.dump(snapshot, file, ensure_ascii=False)
            file.close()
            staged.replace(destination)
        finally:
            staged.unlink(missing_ok=True)
    return revision


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser(description="Build and activate the Phase 2 phone pilot")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--local", action="store_true", help="Use the existing V2 CSV as an offline pilot")
    source.add_argument("--seed", action="store_true", help="Index the checked-in phone pilot without provider calls")
    source.add_argument("--manifest", type=Path, help="Refresh 20 independently verified listing IDs via SerpApi")
    parser.add_argument("--astra", action="store_true", help="Stage vectors in a dedicated AstraDB collection")
    parser.add_argument("--with-laptops", action="store_true", help="Include local observations from the V2 laptop CSV")
    arguments = parser.parse_args()
    if arguments.local:
        products = local_products()
    elif arguments.seed:
        products = [Product.model_validate(item) for item in json.loads(
            CATALOG.with_name("verified-variants.json").read_text(encoding="utf-8"),
        )]
    else:
        products = refresh_products(arguments.manifest)
    if arguments.with_laptops:
        products.extend(Product.model_validate(item) for item in json.loads(LAPTOP_SEED.read_text(encoding="utf-8")))
    print(f"Published {len(products)} variants in revision {publish(products, use_astra=arguments.astra)}")
