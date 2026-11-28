"""Which way of running the tenant-filtered dense query is fastest and still right, on mixed multi-tenant data.

Same synthetic data as bench_load (random words, so tenants' vectors are mixed in the index, which is the hard case
for an approximate index that filters after it scans). Compares ivfflat probes/iterative-scan settings and an exact scan
over the tenant's own rows (btree on organization_id), for a small, a medium and a large tenant."""

import asyncio
import random
import statistics
import time

from sqlalchemy import text

from api.db import db_client

src = open("scripts/rag_eval/bench_load.py").read().replace("asyncio.run(main())", "")
ns = {}
exec(compile(src, "bench_load", "exec"), ns)


async def main():
    rng = random.Random(11)
    made = {}
    try:
        made["small"] = await ns["make_org"]("dm_small", 3, 15, rng)
        made["medium"] = await ns["make_org"]("dm_medium", 300, 12, rng)
        made["large"] = await ns["make_org"]("dm_large", 40, 500, rng)
        for i in range(8):
            made[f"t{i}"] = await ns["make_org"](f"dm_t{i}", 20, 25, rng)
        async with db_client.async_session() as s:
            c = await s.connection()
            await c.exec_driver_sql("ANALYZE knowledge_base_chunks")
        modes = {
            "shipped: probes=10 + iterative relaxed": [
                "set_config('ivfflat.probes','10',true)",
                "set_config('ivfflat.iterative_scan','relaxed_order',true)",
            ],
            "probes=1, no iterative": [
                "set_config('ivfflat.probes','1',true)",
                "set_config('ivfflat.iterative_scan','off',true)",
            ],
            "probes=3 + iterative relaxed": [
                "set_config('ivfflat.probes','3',true)",
                "set_config('ivfflat.iterative_scan','relaxed_order',true)",
            ],
            "exact scan of the tenant's rows": [
                "set_config('enable_indexscan','off',true)"
            ],
        }
        sql = (
            "SELECT c.id FROM knowledge_base_chunks c JOIN knowledge_base_documents d ON c.document_id=d.id "
            "WHERE c.organization_id=$2 AND d.organization_id=$2 AND d.is_active AND d.document_uuid = ANY($3) "
            "AND c.embedding_model=$4 AND c.embedding_dimension=$5 AND c.embedding IS NOT NULL "
            "ORDER BY c.embedding <=> $1::vector LIMIT 12"
        )
        for size in ("small", "medium", "large"):
            org, uuids, probes = made[size]
            us = [u for u, _ in uuids]
            truth = {}
            async with db_client.async_session() as s:
                conn = await s.connection()
                drv = (await conn.get_raw_connection()).driver_connection
                for name, sets in [
                    (
                        "exact scan of the tenant's rows",
                        modes["exact scan of the tenant's rows"],
                    )
                ] + [(k, v) for k, v in modes.items() if not k.startswith("exact")]:
                    ts, recall, short = [], [], 0
                    for p in probes[:25]:
                        lit = "[" + ",".join(str(x) for x in ns["vec"](p)) + "]"
                        async with drv.transaction():
                            await drv.execute("SELECT " + ", ".join(sets))
                            t = time.perf_counter()
                            rows = await drv.fetch(sql, lit, org, us, ns["MODEL"], 384)
                            ts.append((time.perf_counter() - t) * 1000)
                        ids = {r["id"] for r in rows}
                        if name.startswith("exact"):
                            truth[p] = ids
                        else:
                            recall.append(len(ids & truth[p]) / 12)
                            short += len(ids) < 12
                    extra = (
                        ""
                        if name.startswith("exact")
                        else f", recall@12 {statistics.mean(recall):.2f}, under-filled {short}/25"
                    )
                    print(
                        f"{size:7s} {name:40s} median {statistics.median(ts):6.1f} ms, p95 {sorted(ts)[int(len(ts) * 0.95)]:6.1f} ms{extra}"
                    )
    finally:
        async with db_client.async_session() as s:
            for org, _, _ in made.values():
                await s.execute(
                    text("DELETE FROM knowledge_base_chunks WHERE organization_id=:o"),
                    {"o": org},
                )
                await s.execute(
                    text(
                        "DELETE FROM knowledge_base_documents WHERE organization_id=:o"
                    ),
                    {"o": org},
                )
            await s.commit()


asyncio.run(main())
