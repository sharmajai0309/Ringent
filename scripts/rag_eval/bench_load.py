"""Retrieval under load on the production code path (test database, throwaway organizations, deleted at the end).

Synthetic passages (random words from a 3,000-word vocabulary, hashed bag-of-words vectors), so this measures
the database and the retrieval code, not an embedding model. Scenarios: one small business, a medium organization
(hundreds of documents), a large one (20,000 passages), many organizations at once, a slow embedding provider, a
provider that is down, and documents replaced while they are being searched.

  set -a; . api/.env.test; set +a; PYTHONPATH=. python scripts/rag_eval/bench_load.py
"""

import asyncio
import hashlib
import random
import re
import statistics
import time
import uuid

from sqlalchemy import text

from api.db import db_client
from api.db.models import KnowledgeBaseChunkModel
from api.services import knowledge_retrieval as kr

DIM = 384
VOCAB = [f"w{i}" for i in range(3000)]
MODEL = "bench/bow"


def vec(s):
    v = [0.0] * DIM
    for w in re.findall(r"\w+", s.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return [x / n for x in v] + [0.0] * (1536 - DIM)


class Embedder:
    def __init__(self, delay=0.0, fail=False):
        self.delay, self.fail = delay, fail

    def get_model_id(self):
        return MODEL

    def get_embedding_dimension(self):
        return DIM

    async def embed_query(self, q):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("down")
        return vec(q)


async def make_org(label, docs, chunks_per_doc, rng):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"bench_u_{label}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"bench_o_{label}", user.id
    )
    uuids, probes = [], []
    for d in range(docs):
        doc_uuid = str(uuid.uuid4())
        doc = await db_client.create_document(
            organization_id=org.id,
            created_by=user.id,
            filename=f"d{d}.md",
            file_size_bytes=1,
            file_hash=uuid.uuid4().hex,
            mime_type="text/markdown",
            custom_metadata={},
            document_uuid=doc_uuid,
        )
        rows = []
        for c in range(chunks_per_doc):
            words = [rng.choice(VOCAB) for _ in range(60)]
            t = " ".join(words)
            if c == 0:
                probes.append(" ".join(words[:6]))
            rows.append(
                KnowledgeBaseChunkModel(
                    document_id=doc.id,
                    organization_id=org.id,
                    chunk_text=t,
                    contextualized_text=t,
                    chunk_index=c,
                    chunk_metadata={},
                    embedding_model=MODEL,
                    embedding_dimension=DIM,
                    embedding=vec(t),
                    token_count=60,
                )
            )
        await db_client.replace_chunks_for_document(doc.id, org.id, rows)
        await db_client.update_document_status(
            doc.id, "completed", total_chunks=len(rows)
        )
        uuids.append((doc_uuid, doc.id))
    return org.id, uuids, probes


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


async def timed_queries(org, uuids, probes, n, concurrency, embedder):
    sem = asyncio.Semaphore(concurrency)
    lat, ok = [], 0
    legs = {"dense": [], "keyword": []}

    async def one(i):
        nonlocal ok
        async with sem:
            t = time.perf_counter()
            ev = await kr.retrieve_evidence(
                probes[i % len(probes)],
                org,
                [u for u, _ in uuids],
                limit=4,
                embedding_service=embedder,
            )
            lat.append((time.perf_counter() - t) * 1000)
            for k in legs:
                if k in ev.timings_ms:
                    legs[k].append(ev.timings_ms[k])
            ok += ev.status in (kr.STRONG, kr.WEAK) and bool(ev.chunks)

    t0 = time.perf_counter()
    await asyncio.gather(*(one(i) for i in range(n)))
    timed_queries.last_legs = {k: statistics.median(v) for k, v in legs.items() if v}
    return lat, ok, n / (time.perf_counter() - t0)


async def main():
    rng = random.Random(11)
    made = []
    try:
        print("loading data...")
        small = await make_org("small", 3, 15, rng)
        medium = await make_org(
            "medium", 300, 12, rng
        )  # 3,600 passages in 300 documents
        large = await make_org("large", 40, 500, rng)  # 20,000 passages
        others = [await make_org(f"tenant{i}", 20, 25, rng) for i in range(8)]
        made = [small[0], medium[0], large[0]] + [o[0] for o in others]
        async with db_client.async_session() as s:
            conn = await s.connection()
            await conn.exec_driver_sql("ANALYZE knowledge_base_chunks")
        e = Embedder()
        for name, (org, uuids, probes), n, c in [
            ("small business (45 passages), 1 at a time", small, 60, 1),
            ("medium (3,600 passages / 300 documents), 1 at a time", medium, 60, 1),
            ("medium, 16 at once", medium, 160, 16),
            ("large (20,000 passages / 40 documents), 1 at a time", large, 60, 1),
            ("large, 16 at once", large, 160, 16),
        ]:
            lat, ok, qps = await timed_queries(org, uuids, probes, n, c, e)
            print(
                f"{name}: p50 {statistics.median(lat):.0f} ms, p95 {pct(lat, 0.95):.0f} ms, {qps:.0f} queries/s, answered {ok}/{n}  [median per leg: {timed_queries.last_legs}]"
            )
        # many organizations at once
        sem_tasks = []
        t0 = time.perf_counter()
        lat_all = []
        for org, uuids, probes in others:
            sem_tasks.append(timed_queries(org, uuids, probes, 40, 4, e))
        results = await asyncio.gather(*sem_tasks)
        for lat, ok, _ in results:
            lat_all += lat
        total = sum(len(l) for l, _, _ in results)
        print(
            f"8 organizations at once (4 concurrent each, {total} queries): p50 {statistics.median(lat_all):.0f} ms, p95 {pct(lat_all, 0.95):.0f} ms, "
            f"{total / (time.perf_counter() - t0):.0f} queries/s, answered {sum(o for _, o, _ in results)}/{total}"
        )
        # embedding provider problems
        org, uuids, probes = medium
        lat, ok, _ = await timed_queries(org, uuids, probes, 30, 4, Embedder(delay=0.4))
        print(
            f"slow embedding provider (+400 ms): p50 {statistics.median(lat):.0f} ms (the provider's delay shows through; the enricher stops waiting at 1.5 s)"
        )
        lat, ok, _ = await timed_queries(org, uuids, probes, 30, 4, Embedder(fail=True))
        print(
            f"embedding provider down: p50 {statistics.median(lat):.0f} ms, answered from keywords {ok}/30"
        )
        # replacement while searching
        org, uuids, probes = small
        doc_uuid, doc_id = uuids[0]
        stop = False
        errors = empties = queries = 0

        async def replacer():
            nonlocal stop
            for i in range(15):
                rows = [
                    KnowledgeBaseChunkModel(
                        document_id=doc_id,
                        organization_id=org,
                        chunk_text=probes[0] + f" v{i}",
                        contextualized_text=probes[0] + f" v{i}",
                        chunk_index=0,
                        chunk_metadata={},
                        embedding_model=MODEL,
                        embedding_dimension=DIM,
                        embedding=vec(probes[0] + f" v{i}"),
                        token_count=8,
                    )
                ]
                await db_client.replace_chunks_for_document(doc_id, org, rows)
            stop = True

        async def searcher():
            nonlocal errors, empties, queries
            while not stop:
                try:
                    ev = await kr.retrieve_evidence(
                        probes[0],
                        org,
                        [doc_uuid],
                        limit=4,
                        embedding_service=Embedder(),
                    )
                    queries += 1
                    empties += not ev.chunks
                except Exception:
                    errors += 1

        await asyncio.gather(replacer(), searcher(), searcher(), searcher())
        print(
            f"document replaced 15 times while 3 searchers ran: {queries} queries, {empties} empty results, {errors} errors"
        )
    finally:
        async with db_client.async_session() as s:
            for o in made:
                await s.execute(
                    text("DELETE FROM knowledge_base_chunks WHERE organization_id=:o"),
                    {"o": o},
                )
                await s.execute(
                    text(
                        "DELETE FROM knowledge_base_documents WHERE organization_id=:o"
                    ),
                    {"o": o},
                )
            await s.commit()
        print("cleaned up")


asyncio.run(main())
