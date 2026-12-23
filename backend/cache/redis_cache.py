from functools import lru_cache
from hashlib import sha256
import json
from os import getenv
from time import monotonic
from typing import Any

from backend.observability.metrics import METRICS


@lru_cache(maxsize=4)
def redis_client(url: str):
    from redis import Redis

    return Redis.from_url(url, decode_responses=True, socket_timeout=0.25, socket_connect_timeout=0.25)


def _normalize_query(query: str) -> str:
    return " ".join((query or "").casefold().split())


def retrieval_cache_key(revision: str, query: str, filters: dict[str, Any] | None = None) -> str:
    payload = json.dumps({"q": _normalize_query(query), "f": filters or {}}, sort_keys=True, default=str)
    digest = sha256(payload.encode()).hexdigest()[:24]
    return f"v3:retrieval:{revision}:{digest}"


def price_cache_key(listing_id: str, *, include_market: bool = False, provider: str = "serpapi", region: str = "in") -> str:
    return f"v3:quote:{provider}:{region}:{listing_id}:{int(include_market)}"


def response_cache_key(session_id: str, revision: str, query: str) -> str:
    session_hash = sha256(session_id.encode()).hexdigest()[:12]
    query_hash = sha256(_normalize_query(query).encode()).hexdigest()[:24]
    return f"v3:response:{session_hash}:{revision}:{query_hash}"


def is_response_cacheable(
    query: str,
    *,
    specialist: str | None = None,
    has_live_price: bool = False,
    has_market_details: bool = False,
) -> bool:
    """Never cache write/booking flows or volatile live-price/stock/offer queries."""
    if not query or specialist == "booking" or has_live_price or has_market_details:
        return False
    return True


class MemoryTTLBackend:
    """Lightweight TTL cache backend for local testing and Redis-free unit tests."""

    def __init__(self, max_entries: int = 512) -> None:
        self._store: dict[str, tuple[float, str]] = {}
        self._max_entries = max_entries

    def get(self, key: str) -> str | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: str, *, ex: int) -> None:
        if ex <= 0:
            return
        if len(self._store) >= self._max_entries:
            now = monotonic()
            expired = [k for k, (exp, _) in self._store.items() if now >= exp]
            for k in expired:
                self._store.pop(k, None)
            if len(self._store) >= self._max_entries:
                self._store.pop(next(iter(self._store)))
        self._store[key] = (monotonic() + ex, value)

    def delete(self, key: str) -> int:
        return 1 if self._store.pop(key, None) is not None else 0

    def delete_prefix(self, prefix: str) -> int:
        keys = [k for k in self._store if k.startswith(prefix)]
        for k in keys:
            self._store.pop(k, None)
        return len(keys)


class RedisCache:
    """Scoped Redis cache with graceful degradation and hit/miss metrics."""

    def __init__(self, url: str | None = None, *, backend: Any | None = None) -> None:
        self._url = url
        self._backend = backend

    def _client(self):
        if self._backend is not None:
            return self._backend
        url = self._url or getenv("REDIS_URL")
        return redis_client(url) if url else None

    def get_json(self, key: str, *, layer: str = "generic", provider_call_avoided: bool = False) -> Any | None:
        client = self._client()
        if client is None:
            return None
        try:
            raw = client.get(key)
            if raw is None:
                METRICS.record_cache(layer, hit=False)
                return None
            payload = json.loads(raw)
            METRICS.record_cache(layer, hit=True, provider_call_avoided=provider_call_avoided)
            return payload
        except Exception:
            METRICS.record_cache(layer, hit=False)
            return None

    def set_json(self, key: str, payload: Any, ttl: int) -> bool:
        client = self._client()
        if client is None or ttl <= 0:
            return False
        try:
            client.set(key, json.dumps(payload, default=str), ex=ttl)
            return True
        except Exception:
            return False

    def delete(self, key: str) -> int:
        client = self._client()
        if client is None:
            return 0
        try:
            return int(client.delete(key) or 0)
        except Exception:
            return 0

    def invalidate_prefix(self, prefix: str) -> int:
        client = self._client()
        if client is None:
            return 0
        try:
            if hasattr(client, "delete_prefix"):
                return client.delete_prefix(prefix)
            removed = 0
            for key in client.scan_iter(match=f"{prefix}*"):
                removed += int(client.delete(key) or 0)
            return removed
        except Exception:
            return 0


def cache_get(key: str, *, layer: str | None = None, provider_call_avoided: bool = False) -> Any | None:
    url = getenv("REDIS_URL")
    if not url:
        return None
    cache = RedisCache(url)
    if layer:
        return cache.get_json(key, layer=layer, provider_call_avoided=provider_call_avoided)
    try:
        raw = redis_client(url).get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


def cache_put(key: str, payload: Any, ttl: int) -> None:
    url = getenv("REDIS_URL")
    if url and ttl > 0:
        RedisCache(url).set_json(key, payload, ttl)
