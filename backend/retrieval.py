from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
import json
import os
import re

from pydantic import BaseModel, Field

from backend.cache import cache_get, cache_put, retrieval_cache_key

ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path(os.getenv("CATALOG_PATH", ROOT / "catalog.json"))
SEED = ROOT / "verified-variants.json"
LAPTOP_SEED = ROOT / "laptop-seed.json"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


class Product(BaseModel):
    id: str
    title: str
    brand: str
    storage_gb: int | None = Field(default=None, gt=0)
    ram_gb: int | None = Field(default=None, gt=0)
    category: str = "Mobile"
    rating: float | None = Field(default=None, ge=0, le=5)
    last_seen_price_inr: int | None = Field(default=None, gt=0)
    details: str = ""
    source: str
    image: str | None = None
    observed_at: str | None = None

    @property
    def text(self):
        parts = [self.title, self.brand, self.category]
        if self.ram_gb is not None:
            parts.append(f"{self.ram_gb} GB RAM")
        if self.storage_gb is not None:
            parts.append(f"{self.storage_gb} GB storage")
        if self.details:
            parts.append(self.details)
        return " ".join(parts)


def tokens(text):
    return re.findall(r"[^\W_]+", text.casefold())


def fuse(*rankings):
    scores = {}
    for ranking in rankings:
        for rank, product_id in enumerate(dict.fromkeys(ranking), start=1):
            scores[product_id] = scores.get(product_id, 0) + 1 / (60 + rank)
    return sorted(scores, key=lambda product_id: (-scores[product_id], product_id)), scores


def observation(tracer, name):
    if tracer is None:
        return nullcontext()
    return tracer.start_as_current_observation(as_type="span", name=f"v3.retrieval.{name}")


@lru_cache(maxsize=1)
def embedder():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(EMBEDDING_MODEL, device="cpu")


@lru_cache(maxsize=1)
def reranker():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(RERANKER_MODEL, device="cpu")


def astra_collection():
    from astrapy import DataAPIClient

    database = DataAPIClient().get_database(
        os.environ["ASTRA_DB_API_ENDPOINT"], token=os.environ["ASTRA_DB_APPLICATION_TOKEN"],
        keyspace=os.getenv("ASTRA_DB_KEYSPACE", "default_keyspace"),
    )
    return database.get_collection(os.environ["ASTRA_DB_COLLECTION"])


@lru_cache(maxsize=2)
def load_index(snapshot):
    from rank_bm25 import BM25Okapi

    data = json.loads(snapshot)
    products = [Product.model_validate(record) for record in data["products"]]
    return data, products, BM25Okapi([tokens(product.text) for product in products])


def active_snapshot(catalog=CATALOG, *, category=None):
    if catalog.exists():
        snapshot = catalog.read_bytes()
        data, products, _ = load_index(snapshot)
        has_category = category != "Laptop" or any(product.category == "Laptop" for product in products)
        if has_category and (data["dense"] != "astra" or all(
            os.getenv(key) for key in ("ASTRA_DB_API_ENDPOINT", "ASTRA_DB_APPLICATION_TOKEN", "ASTRA_DB_COLLECTION")
        )):
            return snapshot
    elif catalog != CATALOG:
        return catalog.read_bytes()
    from hashlib import sha256

    seed = SEED.read_bytes()
    laptops = LAPTOP_SEED.read_bytes()
    return json.dumps({
        "revision": f"seed-{sha256(seed + laptops).hexdigest()}",
        "dense": "lexical",
        "products": json.loads(seed) + json.loads(laptops),
    }).encode()


def search(query, *, brand=None, storage_gb=None, min_rating=None, category=None, limit=5, tracer=None, catalog=CATALOG, mode="rerank"):
    with observation(tracer, "catalog"):
        data, products, bm25 = load_index(active_snapshot(catalog, category=category))
    cache_filters = {
        "brand": brand, "storage_gb": storage_gb, "min_rating": min_rating,
        "category": category, "limit": limit, "mode": mode,
    }
    cache_key = retrieval_cache_key(data["revision"], query, cache_filters)
    cached = cache_get(cache_key, layer="retrieval")
    if cached is not None:
        return cached
    eligible = {
        product.id: product for product in products
        if (brand is None or product.brand.casefold() == brand.casefold())
        and (category is None or product.category.casefold() == category.casefold())
        and (storage_gb is None or product.storage_gb == storage_gb)
        and (min_rating is None or (product.rating is not None and product.rating >= min_rating))
    }
    if not eligible:
        return {"revision": data["revision"], "results": []}

    dense = []
    with observation(tracer, "dense"):
        if data["dense"] != "lexical":
            vector = embedder().encode(query, normalize_embeddings=True).tolist()
        if data["dense"] == "astra":
            astra_filter = {"revision": data["revision"]}
            astra_limit = 20
            if len(eligible) <= 100:
                astra_filter["product_id"] = {"$in": list(eligible)}
            else:
                astra_limit = 60
            rows = astra_collection().find(
                astra_filter,
                sort={"$vector": vector}, projection={"product_id": True}, limit=astra_limit,
            )
            dense = [row["product_id"] for row in rows if row["product_id"] in eligible][:20]
        elif data["dense"] == "local":
            scores = {
                product_id: sum(a * b for a, b in zip(vector, data["vectors"][product_id], strict=True))
                for product_id in eligible
            }
            dense = sorted(scores, key=scores.get, reverse=True)[:20]

    with observation(tracer, "bm25"):
        query_tokens = tokens(query)
        matches = [
            (product.id, score) for product, score in zip(products, bm25.get_scores(query_tokens), strict=True)
            if product.id in eligible and (
                set(query_tokens).intersection(tokens(product.text)) or query.casefold() == product.id.casefold()
            )
        ]
        sparse = [product_id for product_id, _ in sorted(
            matches, key=lambda item: (item[0].casefold() != query.casefold(), -item[1]),
        )[:20]]

    with observation(tracer, "fusion"):
        ranked, fusion_scores = fuse(dense, sparse)
        ranked = ranked[:max(20, limit)]
    if data["dense"] == "lexical":
        final = [(product_id, fusion_scores[product_id]) for product_id in sparse[:limit]]
    elif mode == "dense":
        final = [(product_id, fusion_scores[product_id]) for product_id in dense[:limit]]
    elif mode == "hybrid":
        final = [(product_id, fusion_scores[product_id]) for product_id in ranked[:limit]]
    else:
        with observation(tracer, "rerank"):
            scores = reranker().predict([(query, eligible[product_id].text) for product_id in ranked]) if ranked else []
            final = sorted(zip(ranked, scores, strict=True), key=lambda item: -item[1])[:limit]
    exact = next((product_id for product_id in eligible if product_id.casefold() == query.casefold()), None)
    if exact is not None:
        final = [(exact, 1.0), *((product_id, score) for product_id, score in final if product_id != exact)][:limit]
        fusion_scores.setdefault(exact, 0.0)

    payload = {
        "revision": data["revision"],
        "results": [
            {**eligible[product_id].model_dump(), "fusion_score": fusion_scores[product_id], "score": float(score)}
            for product_id, score in final
        ],
    }
    cache_put(cache_key, payload, int(os.getenv("CACHE_TTL_RETRIEVAL", "300")))
    return payload
