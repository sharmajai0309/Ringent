"""Safe retrieval from the knowledge base: scoped, hybrid, and willing to say "not found".

Order of work for one question:
1. The documents the agent may use come from the caller of this function (the workflow, decided by
   code), never from the model. No documents means no results.
2. The caller's original words are searched, plus any rewritten variants (kept as extras).
3. Dense search (pgvector) and keyword search (PostgreSQL full text) each rank passages; the two
   rankings are merged with reciprocal rank fusion, so a weak result from one side cannot win alone.
4. The best passages are judged on evidence that means the same thing for every question (cosine
   similarity, and how many of the caller's words the passage holds), not on the fused rank, which
   only orders. The verdict is ``strong``, ``weak`` or ``none``.
5. A failing embedding provider does not widen the search or ask a model to choose: keyword search
   alone answers, and if that finds nothing the answer is ``none``.

Thresholds are settings (``KB_*``), set from measurement (scripts/rag_eval), not guesses.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from loguru import logger

from api.db import db_client

STRONG, WEAK, NONE, UNAVAILABLE = "strong", "weak", "none", "unavailable"

RRF_K = int(os.getenv("KB_RRF_K", "60"))
# Dense (cosine) thresholds differ per embedding model: e5 puts every pair of related texts above 0.7,
# MiniLM spreads them from 0.1 to 0.8. Each pair is (floor, strong), calibrated with
# scripts/rag_eval/run_eval.py --calibrate on the labelled corpus: strong never fired on a question the documents
# cannot answer, and no answerable question fell below the floor. A model with no entry is uncalibrated: its
# similarity can only mark a passage weak, never strong, until it is measured.
DENSE_THRESHOLDS = {
    "paraphrase-multilingual-MiniLM-L12-v2": (0.15, 0.51),
    "multilingual-e5-large": (0.77, 0.85),
}
# Relevance bar per passage: a passage is handed to the model only if its cosine reaches the first number OR it
# holds that share of the caller's words. Below it on both, the passage is dropped; when every passage is dropped
# the verdict is "none" and the agent says it cannot verify. Measured 2026-11-05 on the labelled corpus
# (scripts/rag_eval, MiniLM, 40 answerable + 8 unanswerable, hi/hinglish/en/mixed): MiniLM cannot separate the two
# cleanly (unanswerable questions reach 0.51, answerable ones go down to 0.15), so this is a trade-off:
# (0.45, 0.40) keeps 35/40 answerable and abstains on 7/8 unanswerable; the old behaviour abstained on 2/8.
# A model with no entry keeps every passage (uncalibrated: measure it before trusting a cut).
RELEVANCE = {
    "paraphrase-multilingual-MiniLM-L12-v2": (0.45, 0.40),
}
# One setting overrides every model, for a deployment that has calibrated its own.
_ENV_FLOOR, _ENV_STRONG = os.getenv("KB_DENSE_FLOOR"), os.getenv("KB_DENSE_STRONG")
# Keyword: share of the caller's content words found in the passage (the same on every model).
KEYWORD_STRONG = float(os.getenv("KB_KEYWORD_STRONG", "0.5"))
KEYWORD_FLOOR = float(os.getenv("KB_KEYWORD_FLOOR", "0.3"))
CANDIDATES = int(os.getenv("KB_CANDIDATES", "12"))
_WORD = re.compile(r"\w+", re.UNICODE)
_STOP = {
    "the",
    "is",
    "are",
    "what",
    "how",
    "much",
    "does",
    "do",
    "can",
    "you",
    "your",
    "for",
    "and",
    "have",
    "kya",
    "hai",
    "hain",
    "ka",
    "ki",
    "ke",
    "ko",
    "me",
    "mein",
    "se",
    "aur",
    "ye",
    "yeh",
    "kitna",
    "kitne",
    "kitni",
    "mujhe",
    "main",
    "hum",
    "ek",
    "to",
    "bhi",
    "tha",
    "tha",
    "ho",
    "है",
    "हैं",
    "का",
    "की",
    "के",
    "को",
    "में",
    "से",
    "और",
    "यह",
    "क्या",
    "कितना",
    "कितने",
    "कितनी",
    "मुझे",
    "मैं",
}


def content_words(text: str) -> list[str]:
    return [
        w for w in _WORD.findall((text or "").lower()) if len(w) > 1 and w not in _STOP
    ]


def keyword_coverage(query: str, passage: str) -> float:
    """Share of the caller's content words that appear in the passage (0 when there are none)."""
    words = set(content_words(query))
    if not words:
        return 0.0
    have = set(content_words(passage))
    return len(words & have) / len(words)


@dataclass
class Evidence:
    status: str
    chunks: list[dict[str, Any]] = field(default_factory=list)
    method: str = "none"
    reasons: list[str] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    # The fused order before the verdict, with the numbers it was judged on (for evaluation and tuning).
    candidates: list[dict[str, Any]] = field(default_factory=list)
    best_similarity: Optional[float] = None
    best_coverage: float = 0.0
    # The same two numbers before the relevance bar dropped passages (for calibration).
    candidate_similarity: Optional[float] = None
    candidate_coverage: float = 0.0


def rrf(rankings: Sequence[Sequence[int]], k: int = RRF_K) -> dict[int, float]:
    """Reciprocal rank fusion: each ranking adds 1 / (k + rank) to a passage's score."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for position, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + position)
    return scores


def dense_thresholds(model_id: Optional[str]) -> Optional[tuple[float, float]]:
    if _ENV_FLOOR and _ENV_STRONG:
        return float(_ENV_FLOOR), float(_ENV_STRONG)
    for name, pair in DENSE_THRESHOLDS.items():
        if model_id and name in model_id:
            return pair
    return None


def relevance_bar(model_id: Optional[str]) -> Optional[tuple[float, float]]:
    dense, keyword = os.getenv("KB_RELEVANT_DENSE"), os.getenv("KB_RELEVANT_KEYWORD")
    if dense and keyword:
        return float(dense), float(keyword)
    for name, pair in RELEVANCE.items():
        if model_id and name in model_id:
            return pair
    return None


def is_relevant(
    similarity: Optional[float], coverage: float, model_id: Optional[str]
) -> bool:
    bar = relevance_bar(model_id)
    if bar is None:
        return True
    if similarity is None:  # keyword-only search (provider down): words decide
        return coverage >= bar[1]
    return similarity >= bar[0] or coverage >= bar[1]


def judge(
    best_similarity: Optional[float],
    best_coverage: float,
    model_id: Optional[str] = None,
) -> str:
    """The verdict on the best evidence found. ``strong`` is the only verdict the agent may answer from
    without caution. Dense similarity is absent when only keyword search ran."""
    if not is_relevant(best_similarity, best_coverage, model_id):
        return NONE
    pair = dense_thresholds(model_id)
    if pair and best_similarity is not None and best_similarity >= pair[1]:
        return STRONG
    if best_coverage >= KEYWORD_STRONG:
        return STRONG
    if best_similarity is not None and (pair is None or best_similarity >= pair[0]):
        # An uncalibrated model can still say "something is close"; it cannot say "this answers it".
        return WEAK
    return WEAK if best_coverage >= KEYWORD_FLOOR else NONE


async def retrieve_evidence(
    query: str,
    organization_id: int,
    document_uuids: Optional[Sequence[str]],
    *,
    limit: int = 4,
    variants: Sequence[str] = (),
    embedding_service: Any = None,
) -> Evidence:
    """Passages that may answer ``query``, with a verdict. Never raises for a provider failure."""
    started = time.perf_counter()
    if not document_uuids:
        # No assigned documents is not "search everything": nothing is visible.
        return Evidence(NONE, reasons=["no documents assigned"])
    uuids = list(dict.fromkeys(document_uuids))
    queries = list(
        dict.fromkeys(q.strip() for q in [query, *variants] if q and q.strip())
    )[:6]
    timings: dict[str, float] = {}

    dense_rankings: list[list[int]] = []
    pool: dict[int, dict[str, Any]] = {}
    method_parts: list[str] = []
    reasons: list[str] = []
    best_similarity: Optional[float] = None

    if embedding_service is not None:
        t = time.perf_counter()
        try:
            for q in queries:
                vector = await embedding_service.embed_query(q)
                rows = await db_client.search_similar_chunks(
                    query_embedding=vector,
                    organization_id=organization_id,
                    limit=CANDIDATES,
                    document_uuids=uuids,
                    embedding_model=embedding_service.get_model_id(),
                    embedding_dimension=embedding_service.get_embedding_dimension(),
                )
                dense_rankings.append([r["chunk_id"] for r in rows])
                for r in rows:
                    held = pool.setdefault(r["chunk_id"], dict(r))
                    held["similarity"] = max(
                        held.get("similarity", 0.0), float(r.get("similarity") or 0.0)
                    )
            method_parts.append("dense")
            sims = [p["similarity"] for p in pool.values() if "similarity" in p]
            best_similarity = max(sims) if sims else 0.0
        except (
            Exception
        ) as e:  # provider down, timeout, wrong key: keyword search still works
            logger.warning(
                f"Dense retrieval unavailable, using keywords only: {type(e).__name__}"
            )
            reasons.append("embedding unavailable")
            dense_rankings, best_similarity = [], None
            pool = {}
        timings["dense"] = round((time.perf_counter() - t) * 1000, 1)

    t = time.perf_counter()
    try:
        keyword_rows = await db_client.search_chunks_keyword(
            [w for q in queries for w in content_words(q)],
            organization_id,
            limit=CANDIDATES,
            document_uuids=uuids,
        )
    except Exception as e:
        logger.error(f"Keyword retrieval failed: {type(e).__name__}")
        return Evidence(UNAVAILABLE, reasons=["retrieval failed"], timings_ms=timings)
    timings["keyword"] = round((time.perf_counter() - t) * 1000, 1)
    if keyword_rows:
        method_parts.append("keyword")
    for r in keyword_rows:
        held = pool.setdefault(r["chunk_id"], dict(r))
        held["keyword_rank"] = r.get("keyword_rank")

    if not pool:
        return Evidence(
            NONE,
            method="+".join(method_parts) or "none",
            reasons=reasons or ["nothing matched"],
            timings_ms=timings,
        )

    fused = rrf([*dense_rankings, [r["chunk_id"] for r in keyword_rows]])
    ordered = sorted(
        pool.values(), key=lambda p: fused.get(p["chunk_id"], 0.0), reverse=True
    )[:limit]
    best_coverage = 0.0
    for p in ordered:
        text = p.get("contextualized_text") or p.get("chunk_text") or ""
        p["coverage"] = round(max(keyword_coverage(q, text) for q in queries), 3)
        p["score"] = round(fused.get(p["chunk_id"], 0.0), 5)
        best_coverage = max(best_coverage, p["coverage"])
    # Only passages that clear the relevance bar on their own reach the model; the rest are dropped here.
    model_id = (
        embedding_service.get_model_id() if embedding_service is not None else None
    )
    dense_ran = best_similarity is not None
    candidates = ordered
    cand_sims = [
        p.get("similarity") for p in ordered if p.get("similarity") is not None
    ]
    candidate_similarity = max(cand_sims) if cand_sims else None
    candidate_coverage = best_coverage
    ordered = [
        p
        for p in ordered
        if is_relevant(
            p.get("similarity", 0.0) if dense_ran else None, p["coverage"], model_id
        )
    ]
    best_coverage = max((p["coverage"] for p in ordered), default=0.0)
    # The verdict looks at what the kept passages really say, not at a passage that was cut.
    kept_sim = [p.get("similarity") for p in ordered if p.get("similarity") is not None]
    verdict = (
        judge(
            max(kept_sim) if kept_sim else (0.0 if dense_ran else None),
            best_coverage,
            model_id,
        )
        if ordered
        else NONE
    )
    timings["total"] = round((time.perf_counter() - started) * 1000, 1)
    return Evidence(
        verdict,
        ordered if verdict != NONE else [],
        "+".join(method_parts),
        reasons,
        timings,
        candidates=candidates,
        best_similarity=max(kept_sim) if kept_sim else None,
        best_coverage=best_coverage,
        candidate_similarity=candidate_similarity,
        candidate_coverage=candidate_coverage,
    )


def source_record(p: dict[str, Any]) -> dict[str, Any]:
    """What the model and an operator may see about a passage: no storage paths, no organization."""
    version = p.get("document_version")
    return {
        "text": p.get("contextualized_text") or p.get("chunk_text") or "",
        "filename": p.get("filename"),
        "chunk_index": p.get("chunk_index"),
        "similarity": round(float(p["similarity"]), 4)
        if p.get("similarity") is not None
        else None,
        "coverage": p.get("coverage"),
        "source": {
            "document": p.get("document_uuid"),
            "chunk": p.get("chunk_id"),
            "version": version.isoformat()
            if hasattr(version, "isoformat")
            else version,
            "embedding_model": p.get("embedding_model"),
            "section": ((p.get("chunk_metadata") or {}).get("headings") or [None])[-1],
        },
    }
