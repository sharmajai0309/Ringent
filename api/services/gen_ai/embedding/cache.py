"""A small cache of query vectors, so the same question embeds once.

The key is (organization, embedding model, SHA-256 of the query). The organization is in the key even
though a vector holds no document data, so one organization's questions can never be a hit for
another's. What is cached is the vector only, never passages or answers: those are rebuilt from the
database each time, so a deleted, replaced or reassigned document cannot be served from here.
A change of embedding model changes the key. Entries expire after a short time and the cache is
bounded.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections import OrderedDict
from typing import Any, List

from api.services.knowledge_security import metrics

TTL_SECONDS = float(os.getenv("KB_EMBEDDING_CACHE_TTL_SECONDS", "600"))
MAX_ENTRIES = int(os.getenv("KB_EMBEDDING_CACHE_ENTRIES", "2048"))
_store: "OrderedDict[tuple[int, str, str], tuple[float, List[float]]]" = OrderedDict()


def clear() -> None:
    _store.clear()


def _key(organization_id: int, model_id: str, query: str) -> tuple[int, str, str]:
    return (
        organization_id,
        model_id,
        hashlib.sha256(query.strip().lower().encode()).hexdigest(),
    )


class CachedEmbeddingService:
    """Wraps an embedding service; everything but ``embed_query`` passes through."""

    def __init__(self, inner: Any, organization_id: int):
        self._inner = inner
        self._org = organization_id

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def embed_query(self, query: str) -> List[float]:
        key = _key(self._org, self._inner.get_model_id(), query)
        now = time.monotonic()
        hit = _store.get(key)
        if hit and now - hit[0] < TTL_SECONDS:
            _store.move_to_end(key)
            metrics.record("embedding_cache_hit")
            return hit[1]
        metrics.record("embedding_cache_miss")
        vector = await self._inner.embed_query(query)
        _store[key] = (now, vector)
        _store.move_to_end(key)
        while len(_store) > MAX_ENTRIES:
            _store.popitem(last=False)
        return vector
