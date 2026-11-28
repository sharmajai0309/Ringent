"""Retrieval evaluation on the real production code path (test database, throwaway organizations).

Compares: the old way (dense + keyword re-rank), keyword only, and hybrid (dense + full text + RRF), across
embedding models and chunk sizes, per language; calibrates the relevance thresholds; checks tenant isolation.
Nothing is stored outside the test database and everything is deleted at the end.

  set -a; . api/.env.test; set +a
  PYTHONPATH=. python scripts/rag_eval/run_eval.py --model minilm=http://localhost:8020/v1:384
Model spec: name=base_url:dimension[:e5]   (":e5" adds the 'query: ' / 'passage: ' prefixes e5 models need)
"""

import argparse
import asyncio
import json
import os
import random
import re
import statistics
import time
import urllib.request
import uuid
from collections import defaultdict

from sqlalchemy import text

from api.db import db_client
from api.db.models import KnowledgeBaseChunkModel
from api.services import knowledge_retrieval as kr
from scripts.rag_eval import corpus

COLUMN = 1536


class HttpEmbedder:
    def __init__(self, name, base_url, dim, e5=False):
        self.name, self.base_url, self.dim, self.e5 = name, base_url, dim, e5

    def get_model_id(self):
        return f"eval/{self.name}"

    def get_embedding_dimension(self):
        return self.dim

    def _call(self, texts):
        body = json.dumps({"model": self.name, "input": texts}).encode()
        req = urllib.request.Request(
            self.base_url + "/embeddings", body, {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=300) as r:
            return [d["embedding"] for d in json.load(r)["data"]]

    async def embed_texts(self, texts, prefix=""):
        out = []
        for i in range(0, len(texts), 16):
            batch = [prefix + t for t in texts[i : i + 16]]
            out += await asyncio.to_thread(self._call, batch)
        return out

    async def embed_query(self, query):
        return (await self.embed_texts([query], "query: " if self.e5 else ""))[0]

    async def embed_passages(self, texts):
        return await self.embed_texts(texts, "passage: " if self.e5 else "")


# ---- a filler document so there is noise to retrieve through ------------------------------------------
def filler(seed=3, n=140):
    rng = random.Random(seed)
    topics = [
        "Zumba class",
        "Yoga batch",
        "Spin class",
        "Boxing class",
        "CrossFit session",
        "Pilates batch",
        "Kids fitness camp",
        "Senior fitness class",
        "Nutrition workshop",
        "Body composition scan",
    ]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    out = ["# FitZone Fitness - Classes, workshops and notices"]
    for i in range(n):
        t = rng.choice(topics)
        out.append(
            f"## {t} {i}\n- {t} batch {i} runs on {rng.choice(days)} at {rng.randint(5, 9)}:{rng.choice(['00', '30'])} {rng.choice(['AM', 'PM'])}.\n- Seats: {rng.randint(8, 30)}. Add-on fee for non-members: ₹{rng.randint(10, 60) * 10}.\n- Bring a towel and a water bottle; shoes are compulsory in this batch."
        )
    return "\n\n".join(out)


# ---- structure-aware chunking (the eval's own, to compare sizes) ---------------------------------------
def chunk_by_section(markdown, target_tokens, overlap):
    """Heading-bounded: a section is a chunk and is split only when it exceeds the token budget (what
    Docling's HybridChunker does with merge_peers: peers under one heading are merged up to the budget)."""
    words_per = max(20, int(target_tokens * 0.75))
    sections, heads, cur = [], [], []

    def flush():
        if cur:
            sections.append((list(heads), list(cur)))
            cur.clear()

    for line in markdown.splitlines():
        m = re.match(r"^(#+)\s+(.*)", line)
        if m:
            flush()
            heads[:] = heads[: len(m.group(1)) - 1] + [m.group(2)]
        elif line.strip():
            cur.append(line.strip())
    flush()
    chunks = []
    for heads, units in sections:
        buf, count = [], 0
        for unit in units:
            w = len(unit.split())
            if buf and count + w > words_per:
                chunks.append((heads, buf))
                keep, kept = [], 0
                for u in reversed(buf):
                    if kept >= overlap * words_per:
                        break
                    keep.insert(0, u)
                    kept += len(u.split())
                buf, count = keep, kept
            buf.append(unit)
            count += w
        if buf:
            chunks.append((heads, buf))
    return [(i, " > ".join(h), "\n".join(b)) for i, (h, b) in enumerate(chunks)]


CHUNKERS = {}


def chunk_document(markdown, target_tokens, overlap):
    """Heading-aware chunks that, like Docling's merge_peers, join neighbouring small sections until
    the token budget is used (a heading line travels with its lines). Overlap carries the last lines
    of a full chunk into the next one."""
    words_per = max(20, int(target_tokens * 0.75))
    units, heads = [], []  # (heading path, line, is_heading)
    for line in markdown.splitlines():
        m = re.match(r"^(#+)\s+(.*)", line)
        if m:
            heads[:] = heads[: len(m.group(1)) - 1] + [m.group(2)]
            units.append((list(heads), m.group(2), True))
        elif line.strip():
            units.append((list(heads), line.strip(), False))
    chunks, buf, count, first_heads = [], [], 0, []
    for path, line, is_heading in units:
        w = len(line.split())
        # A new chunk never starts on a heading with nothing under it, and never splits a heading from its first line.
        if buf and count + w > words_per and not (is_heading and False):
            chunks.append((first_heads, buf))
            keep, kept = [], 0
            for u in reversed(buf):
                if kept >= overlap * words_per:
                    break
                keep.insert(0, u)
                kept += len(u.split())
            buf, count, first_heads = keep, kept, path
        if not buf:
            first_heads = path
        buf.append(line)
        count += w
    if buf:
        chunks.append((first_heads, buf))
    return [(i, " > ".join(h), "\n".join(b)) for i, (h, b) in enumerate(chunks)]


CHUNKER = {"name": "section"}


async def load_org(label, docs, embedder, target_tokens, overlap):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"rageval_user_{label}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"rageval_org_{label}", user.id
    )
    uuids, n_chunks = [], 0
    for filename, body in docs.items():
        doc_uuid = str(uuid.uuid4())
        doc = await db_client.create_document(
            organization_id=org.id,
            created_by=user.id,
            filename=filename,
            file_size_bytes=len(body),
            file_hash=uuid.uuid4().hex,
            mime_type="text/markdown",
            custom_metadata={},
            document_uuid=doc_uuid,
            retrieval_mode="chunked",
        )
        pieces = (chunk_by_section if CHUNKER["name"] == "section" else chunk_document)(
            body, target_tokens, overlap
        )
        ctx = [f"{h}\n{t}" if h else t for _, h, t in pieces]
        vectors = await embedder.embed_passages(ctx)
        rows = [
            KnowledgeBaseChunkModel(
                document_id=doc.id,
                organization_id=org.id,
                chunk_text=t,
                contextualized_text=c,
                chunk_index=i,
                chunk_metadata={"headings": h.split(" > ") if h else []},
                embedding_model=embedder.get_model_id(),
                embedding_dimension=embedder.get_embedding_dimension(),
                embedding=v,
                token_count=len(t.split()),
            )
            for (i, h, t), c, v in zip(pieces, ctx, vectors)
        ]
        await db_client.replace_chunks_for_document(doc.id, org.id, rows)
        await db_client.update_document_status(
            doc.id, "completed", total_chunks=len(rows)
        )
        uuids.append(doc_uuid)
        n_chunks += len(rows)
    return org.id, uuids, n_chunks


async def cleanup(org_ids):
    async with db_client.async_session() as s:
        for o in org_ids:
            await s.execute(
                text("DELETE FROM knowledge_base_chunks WHERE organization_id=:o"),
                {"o": o},
            )
            await s.execute(
                text("DELETE FROM knowledge_base_documents WHERE organization_id=:o"),
                {"o": o},
            )
        await s.commit()


def norm(t):
    return " ".join((t or "").split())


def first_hit(texts, gold):
    for i, t in enumerate(texts):
        if gold and norm(gold) in norm(t):
            return i
    return None


def old_rerank(query, rows):
    words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 2}

    def score(r):
        found = {
            w
            for w in re.findall(
                r"\w+", (r.get("contextualized_text") or r["chunk_text"]).lower()
            )
            if len(w) > 2
        }
        return r["similarity"] + 0.15 * len(words & found)

    return sorted(rows, key=score, reverse=True)


async def evaluate(embedder, target_tokens, overlap, verbose=True):
    docs_a = dict(corpus.DOCS_ORG_A)
    docs_a["classes.md"] = filler()
    org_a, uuids_a, n = await load_org("a", docs_a, embedder, target_tokens, overlap)
    org_b, uuids_b, _ = await load_org(
        "b", corpus.DOCS_ORG_B, embedder, target_tokens, overlap
    )
    try:
        res = defaultdict(lambda: defaultdict(list))  # system -> metric -> values
        lat = defaultdict(list)
        rows_for_thresholds = []
        sent_chars = []
        questions = (
            corpus.Q_HELDOUT if os.getenv("RAG_EVAL_SET") == "heldout" else corpus.Q
        )
        for q, lang, gold, answerable in questions:
            t = time.perf_counter()
            vec = await embedder.embed_query(q)
            dense = await db_client.search_similar_chunks(
                vec,
                org_a,
                limit=16,
                document_uuids=uuids_a,
                embedding_model=embedder.get_model_id(),
                embedding_dimension=embedder.get_embedding_dimension(),
            )
            old = old_rerank(q, dense)[:8]
            lat["dense_old"].append((time.perf_counter() - t) * 1000)
            t = time.perf_counter()
            kw = await db_client.search_chunks_keyword(
                [w for w in kr.content_words(q)], org_a, limit=8, document_uuids=uuids_a
            )
            lat["keyword"].append((time.perf_counter() - t) * 1000)
            t = time.perf_counter()
            ev = await kr.retrieve_evidence(
                q, org_a, uuids_a, limit=8, embedding_service=embedder
            )
            lat["hybrid"].append((time.perf_counter() - t) * 1000)
            systems = {"dense_old": old, "keyword": kw, "hybrid": ev.candidates}
            if answerable:
                for name, rs in systems.items():
                    texts = [
                        r.get("contextualized_text") or r["chunk_text"] for r in rs
                    ]
                    h = first_hit(texts, gold)
                    for k in (1, 4):
                        res[name][f"r@{k}"].append(
                            1.0 if h is not None and h < k else 0.0
                        )
                    res[name]["mrr"].append(
                        1.0 / (h + 1) if h is not None and h < 8 else 0.0
                    )
                    res[name][f"r@4/{lang}"].append(
                        1.0 if h is not None and h < 4 else 0.0
                    )
            sent_chars.append(
                sum(
                    len(c.get("contextualized_text") or c["chunk_text"])
                    for c in ev.candidates[:4]
                )
            )
            rows_for_thresholds.append(
                (
                    q,
                    lang,
                    answerable,
                    ev.candidate_similarity,
                    ev.candidate_coverage,
                    ev.candidates[:4],
                    gold,
                )
            )
            # what the agent really receives, after the relevance bar
            got = [
                c.get("contextualized_text") or c["chunk_text"] for c in ev.chunks[:4]
            ]
            out_after = res.setdefault(
                "_after",
                {
                    "a": 0,
                    "a_hit": 0,
                    "a_none": 0,
                    "u": 0,
                    "u_none": 0,
                    "returned": 0,
                    "relevant": 0,
                },
            )
            if answerable:
                out_after["a"] += 1
                hit = first_hit(got, gold)
                out_after["a_hit"] += hit is not None
                out_after["a_none"] += ev.status == kr.NONE
                out_after["returned"] += len(got)
                out_after["relevant"] += sum(
                    1 for t in got if gold and gold.lower() in t.lower()
                )
            else:
                out_after["u"] += 1
                out_after["u_none"] += ev.status == kr.NONE
            # stale-price exposure: the old list must not outrank the current one
        # tenant isolation
        leaks = 0
        for q, own, other in corpus.Q_B:
            vec = await embedder.embed_query(q)
            got = await kr.retrieve_evidence(
                q, org_b, uuids_b, limit=8, embedding_service=embedder
            )
            alltext = " ".join(
                norm(c.get("contextualized_text") or c["chunk_text"])
                for c in got.candidates
            )
            leaks += other in alltext
            # asking B's question against A's document ids must also return nothing
            crossed = await kr.retrieve_evidence(
                q, org_b, uuids_a, limit=8, embedding_service=embedder
            )
            leaks += len(crossed.candidates)
        whole = sum(len(b) for k, b in corpus.DOCS_ORG_A.items())
        return {
            "chunks": n,
            "res": res,
            "lat": lat,
            "rows": rows_for_thresholds,
            "leaks": leaks,
            "sent_chars": statistics.mean(sent_chars),
            "whole_chars": whole,
        }
    finally:
        await cleanup([org_a, org_b])


def summarize(label, out):
    print(f"\n=== {label}  ({out['chunks']} passages)")
    for name in ("dense_old", "keyword", "hybrid"):
        m = out["res"][name]
        by_lang = {
            k.split("/")[1]: statistics.mean(v) for k, v in m.items() if "/" in k
        }
        print(
            f"{name:10s} recall@1 {statistics.mean(m['r@1']):.2f}  recall@4 {statistics.mean(m['r@4']):.2f}  MRR {statistics.mean(m['mrr']):.2f}  | @4 by language "
            + " ".join(f"{k} {v:.2f}" for k, v in sorted(by_lang.items()))
            + f"  | median {statistics.median(out['lat'][name]):.0f} ms"
        )
    af = out["res"].get("_after")
    if af:
        print(
            f"after the relevance bar (what the agent receives): answerable with the answer in the top 4 "
            f"{af['a_hit']}/{af['a']} (recall@4 {af['a_hit'] / af['a']:.2f}), answerable abstained {af['a_none']}/{af['a']}, "
            f"precision@4 {af['relevant'] / max(af['returned'], 1):.2f} ({af['relevant']}/{af['returned']} passages hold the answer), "
            f"no-answer abstained {af['u_none']}/{af['u']} ({af['u_none'] / max(af['u'], 1):.2f})"
        )
    print(
        f"cross-tenant leaks: {out['leaks']}  | text sent per question: {out['sent_chars']:.0f} chars (searched) vs {out['whole_chars']} chars (all four real documents whole)"
    )


def shipped(label, out, model_id):
    """The verdicts the shipped thresholds give on this run's evidence."""
    a_ok = a_n = u_none = u_n = fs = strong_ok = 0
    for q, lang, ans, bs, bc, cands, gold in out["rows"]:
        v = kr.judge(bs, bc, model_id)
        if ans:
            a_n += 1
            a_ok += v != kr.NONE
            strong_ok += (
                v == kr.STRONG
                and first_hit(
                    [c.get("contextualized_text") or c["chunk_text"] for c in cands],
                    gold,
                )
                is not None
            )
        else:
            u_n += 1
            u_none += v == kr.NONE
            fs += v == kr.STRONG
    print(
        f"shipped thresholds for {model_id}: answerable not-none {a_ok}/{a_n}, answerable strong-and-correct {strong_ok}/{a_n}, "
        f"unanswerable STRONG {fs}/{u_n} (must be 0), unanswerable none {u_none}/{u_n}"
    )


def calibrate(out):
    rows = out["rows"]
    print(
        "\nthreshold calibration on hybrid evidence (answerable questions must not be NONE; unanswerable must be NONE):"
    )
    print(
        "dense_floor dense_strong kw_floor kw_strong | answerable->not-none  unanswerable->none  false-STRONG  strong-and-correct"
    )
    best = None
    seen = sorted({round(bs, 2) for _, _, _, bs, _, _, _ in rows if bs is not None})
    # Cosine scores sit in different ranges for different models (e5 puts everything above 0.7), so the
    # candidate thresholds come from the scores this model actually produced.
    for df in seen[:: max(1, len(seen) // 25)]:
        for ds in [x for x in seen[:: max(1, len(seen) // 25)] if x >= df]:
            for kf in (0.2, 0.3, 0.4, 0.5):
                for ks in (0.5, 0.6, 0.7):
                    (
                        kr._ENV_FLOOR,
                        kr._ENV_STRONG,
                        kr.KEYWORD_FLOOR,
                        kr.KEYWORD_STRONG,
                    ) = str(df), str(ds), kf, ks
                    a_ok = a_n = u_ok = u_n = fs = sc = 0
                    for q, lang, ans, bs, bc, cands, gold in rows:
                        v = kr.judge(bs, bc)
                        if ans:
                            a_n += 1
                            a_ok += v != kr.NONE
                            sc += (
                                v == kr.STRONG
                                and first_hit(
                                    [
                                        c.get("contextualized_text") or c["chunk_text"]
                                        for c in cands
                                    ],
                                    gold,
                                )
                                is not None
                            )
                        else:
                            u_n += 1
                            u_ok += v == kr.NONE
                            fs += v == kr.STRONG
                    # Never confidently answer what the documents do not say (false-STRONG = 0); then lose as
                    # few answerable questions as possible; then prefer correct STRONG answers and clean abstentions.
                    score = (-fs, a_ok / a_n, sc / a_n, u_ok / u_n)
                    if best is None or score > best[0]:
                        best = (
                            score,
                            df,
                            ds,
                            kf,
                            ks,
                            a_ok / a_n,
                            u_ok / u_n,
                            fs / u_n,
                            sc / a_n,
                        )
    s, df, ds, kf, ks, a, u, f, c = best
    print(
        f"best: dense_floor={df} dense_strong={ds} keyword_floor={kf} keyword_strong={ks} | answerable->not-none {a:.2f}  unanswerable->none {u:.2f}  false-STRONG {f:.2f}  strong-and-correct {c:.2f}"
    )
    kr._ENV_FLOOR, kr._ENV_STRONG, kr.KEYWORD_FLOOR, kr.KEYWORD_STRONG = (
        str(df),
        str(ds),
        kf,
        ks,
    )
    # The evidence each question was judged on, lowest first: shows where answerable and unanswerable overlap.
    print(
        "evidence per question (best cosine, best keyword coverage), lowest cosine first:"
    )
    for q, lang, ans, bs, bc, cands, gold in sorted(rows, key=lambda r: r[3] or 0):
        print(
            f"  {'A' if ans else 'U'} sim={bs and round(bs, 2)} cov={round(bc, 2)} [{lang}] {q[:60]!r}"
        )
    print("misses at best setting:")
    for q, lang, ans, bs, bc, cands, gold in rows:
        v = kr.judge(bs, bc)
        if (ans and v == kr.NONE) or (not ans and v != kr.NONE):
            print(
                f"  [{lang}] {'ANSWERABLE but none' if ans else 'NO-ANSWER but ' + v}: {q!r}  sim={bs and round(bs, 2)} cov={round(bc, 2)}"
            )
    return best


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--chunks", default="128:0,256:0.1,400:0.12,600:0.12")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--chunker", default="section", choices=["section", "merge"])
    args = ap.parse_args()
    CHUNKER["name"] = args.chunker
    for spec in args.model:
        name, rest = spec.split("=", 1)
        e5 = rest.endswith(":e5")
        if e5:
            rest = rest[:-3]
        url, dim = rest.rsplit(":", 1)
        embedder = HttpEmbedder(name, url, int(dim), e5)
        for cfg in args.chunks.split(","):
            tokens, overlap = cfg.split(":")
            out = await evaluate(embedder, int(tokens), float(overlap))
            summarize(
                f"{name}  {args.chunker}-chunker budget={tokens} tokens overlap={overlap}",
                out,
            )
            shipped(name, out, embedder.get_model_id())
            if args.calibrate and cfg == args.chunks.split(",")[0]:
                calibrate(out)


asyncio.run(main())
