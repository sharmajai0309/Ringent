"""Filtered vector search on pgvector: exact vs ivfflat vs hnsw, with an organization filter.

Synthetic multi-tenant data (each organization's passages cluster around its own topics, 384
real dimensions zero-padded to 1536 like the app's local model). Everything lives in a temp table
that is dropped at the end. Prints recall@4 against exact search, and latency.

Run: set -a; . api/.env.test; set +a; PYTHONPATH=. python scripts/rag_eval/bench_pgvector.py
"""

import asyncio
import random
import statistics
import time

import asyncpg

from api import constants

ORGS, PER_ORG, TOPICS, DIM, REAL = 20, 1500, 12, 1536, 384
QUERIES_PER_ORG = 6


def vec(center, noise, rng):
    v = [c + rng.gauss(0, noise) for c in center]
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v] + [0.0] * (DIM - REAL)


def lit(v):
    return "[" + ",".join(f"{x:.5f}" for x in v) + "]"


async def timed(conn, sql, *args, n=5):
    ts = []
    for _ in range(n):
        t = time.perf_counter()
        rows = await conn.fetch(sql, *args)
        ts.append((time.perf_counter() - t) * 1000)
    return rows, statistics.median(ts)


async def main():
    rng = random.Random(7)
    url = constants.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(url)
    await conn.execute("SET maintenance_work_mem = '512MB'")
    await conn.execute("DROP TABLE IF EXISTS bench_chunks")
    await conn.execute(
        f"CREATE TABLE bench_chunks (id serial primary key, org int, emb vector({DIM}))"
    )
    topics = [[rng.gauss(0, 1) for _ in range(REAL)] for _ in range(ORGS * TOPICS)]
    rows, queries = [], []
    for org in range(ORGS):
        for i in range(PER_ORG):
            rows.append((org, lit(vec(topics[org * TOPICS + i % TOPICS], 0.35, rng))))
        for q in range(QUERIES_PER_ORG):
            queries.append(
                (org, lit(vec(topics[org * TOPICS + q % TOPICS], 0.35, rng)))
            )
    await conn.executemany(
        "INSERT INTO bench_chunks (org, emb) VALUES ($1, $2::vector)", rows
    )
    await conn.execute("CREATE INDEX bench_org ON bench_chunks (org)")
    await conn.execute("ANALYZE bench_chunks")
    print(
        f"{ORGS} organizations x {PER_ORG} passages = {ORGS * PER_ORG} vectors, {len(queries)} queries, k=4"
    )

    sql = (
        "SELECT id FROM bench_chunks WHERE org = $1 ORDER BY emb <=> $2::vector LIMIT 4"
    )
    truth = {}
    exact_ms = []
    for org, q in queries:
        await conn.execute("SET enable_indexscan = off")
        r, ms = await timed(conn, sql, org, q, n=1)
        truth[(org, q)] = {x["id"] for x in r}
        exact_ms.append(ms)
    await conn.execute("RESET enable_indexscan")
    print(
        f"exact (btree on org, no vector index): median {statistics.median(exact_ms):.1f} ms"
    )

    async def measure(label, setup=()):
        for s in setup:
            await conn.execute(s)
        recalls, lat, short = [], [], 0
        for org, q in queries:
            r, ms = await timed(conn, sql, org, q, n=3)
            got = {x["id"] for x in r}
            recalls.append(len(got & truth[(org, q)]) / 4)
            lat.append(ms)
            short += len(got) < 4
        print(
            f"{label}: recall@4 {statistics.mean(recalls):.3f}, median {statistics.median(lat):.1f} ms, p95 {sorted(lat)[int(len(lat) * 0.95)]:.1f} ms, under-filled {short}/{len(queries)}"
        )

    await conn.execute(
        "CREATE INDEX bench_ivf ON bench_chunks USING ivfflat (emb vector_cosine_ops) WITH (lists = 100)"
    )
    await measure(
        "ivfflat lists=100 probes=1 (today's settings)", ["SET ivfflat.probes = 1"]
    )
    await measure("ivfflat lists=100 probes=10", ["SET ivfflat.probes = 10"])
    await measure(
        "ivfflat probes=10 + iterative_scan=relaxed_order",
        ["SET ivfflat.iterative_scan = relaxed_order", "SET ivfflat.max_probes = 100"],
    )
    await conn.execute("DROP INDEX bench_ivf")
    t = time.perf_counter()
    await conn.execute(
        "CREATE INDEX bench_hnsw ON bench_chunks USING hnsw (emb vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    print(f"hnsw build: {time.perf_counter() - t:.1f} s")
    await measure(
        "hnsw ef_search=40, no iterative scan",
        ["SET hnsw.iterative_scan = off", "SET hnsw.ef_search = 40"],
    )
    await measure(
        "hnsw ef_search=40 + iterative_scan=relaxed_order",
        ["SET hnsw.iterative_scan = relaxed_order", "SET hnsw.max_scan_tuples = 20000"],
    )
    await measure(
        "hnsw ef_search=100 + iterative_scan=relaxed_order",
        ["SET hnsw.ef_search = 100"],
    )
    print(
        "--- forced: the planner is made to use the vector index (what happens on a big table), org filter applied after the scan"
    )
    await conn.execute("DROP INDEX bench_hnsw")
    await conn.execute("DROP INDEX bench_org")
    await conn.execute("SET enable_seqscan = off")
    await conn.execute("SET enable_bitmapscan = off")
    await conn.execute(
        "CREATE INDEX bench_ivf ON bench_chunks USING ivfflat (emb vector_cosine_ops) WITH (lists = 100)"
    )
    await measure(
        "ivfflat probes=1 (today)",
        ["SET ivfflat.probes = 1", "SET ivfflat.iterative_scan = off"],
    )
    await measure("ivfflat probes=10", ["SET ivfflat.probes = 10"])
    await measure(
        "ivfflat probes=10 + iterative_scan=relaxed_order",
        ["SET ivfflat.iterative_scan = relaxed_order", "SET ivfflat.max_probes = 100"],
    )
    await conn.execute("DROP INDEX bench_ivf")
    await conn.execute(
        "CREATE INDEX bench_hnsw ON bench_chunks USING hnsw (emb vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    await measure(
        "hnsw ef_search=40, no iterative scan",
        ["SET hnsw.iterative_scan = off", "SET hnsw.ef_search = 40"],
    )
    await measure(
        "hnsw ef_search=40 + iterative_scan=relaxed_order",
        ["SET hnsw.iterative_scan = relaxed_order", "SET hnsw.max_scan_tuples = 20000"],
    )
    await measure(
        "hnsw ef_search=100 + iterative_scan=relaxed_order",
        ["SET hnsw.ef_search = 100"],
    )
    await conn.execute("DROP TABLE bench_chunks")
    await conn.close()


asyncio.run(main())
