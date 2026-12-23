from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values, load_dotenv

from backend.ingestion import fetch_listing, listing_memory

PILOT = Path(__file__).resolve().parents[1] / "flipkart-pilot-results.json"


def listing_path(url):
    return urlsplit(url).path.rsplit("/", 1)[-1]


def product_ids(value):
    if isinstance(value, list):
        for entry in value:
            yield from product_ids(entry)
    elif isinstance(value, dict):
        if value.get("@type") == "Product" and re.fullmatch(r"MOB[A-Z0-9]+", str(value.get("sku", ""))):
            yield value["sku"]
        for entry in value.values():
            yield from product_ids(entry)


def resolve_id(client, listing_url):
    url = urlsplit(listing_url)
    if url.scheme != "https" or url.hostname not in {"www.flipkart.com", "flipkart.com"}:
        return None
    response = client.get("https://serpapi.com/search.json", params={
        "engine": "extract", "url": listing_url, "api_key": os.environ["SERPAPI_API_KEY"],
    })
    response.raise_for_status()
    data = response.json()
    final_url = data.get("page_information", {}).get("final_url", listing_url)
    ids = set(product_ids(data.get("json_ld", [])))
    if listing_path(final_url) == listing_path(listing_url) and len(ids) == 1:
        return ids.pop()
    return None


def verify(client, row):
    try:
        product_id = row.get("id") or resolve_id(client, row["listing_url"])
        if product_id is None:
            return row
        listing = fetch_listing(client, product_id)
        if listing_path(listing["link"]) != listing_path(row["listing_url"]):
            return {**row, "status": "listing_mismatch"}
        ram, storage = listing_memory(listing)
        price = listing.get("extracted_price")
        row = {key: value for key, value in row.items() if key != "retry_error"}
        return {
            **row, "id": product_id, "title": listing["title"], "brand": listing["brand"],
            "status": "price_observed" if isinstance(price, (int, float)) and price > 0 else "price_unavailable",
            "ram_gb": ram, "storage_gb": storage,
            "price_inr": price, "stock": listing.get("stock"), "rating": listing.get("rating"),
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
    except (httpx.HTTPError, KeyError, ValueError) as error:
        response = getattr(error, "response", None)
        return {**row, "retry_error": response.status_code if response is not None else type(error).__name__}


if __name__ == "__main__":
    load_dotenv(PILOT.parent / ".env")
    legacy = dotenv_values(PILOT.parents[1] / "flipkart-rag-v2/backend/.env")
    key = os.getenv("SERPAPI_API_KEY") or legacy.get("SERPAPI_API_KEY")
    if not key or not key.strip():
        raise SystemExit("Set SERPAPI_API_KEY before running the pilot")
    os.environ["SERPAPI_API_KEY"] = key.strip()
    rows = json.loads(PILOT.read_text(encoding="utf-8"))
    with httpx.Client(timeout=22) as client, ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda row: verify(client, row), rows))
    PILOT.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Exact IDs:", sum(bool(row.get("id")) for row in rows))
    print("Observed prices:", sum(row["status"] == "price_observed" for row in rows))
    print("RAM and storage:", sum(bool(row.get("ram_gb") and row.get("storage_gb")) for row in rows))
