# RAG evaluation results (2026-11-04)

Measured on a laptop (Docker, 4 GB VM), PostgreSQL 17 + pgvector 0.8.7, with `scripts/rag_eval/*`. The corpus is small and synthetic
(`corpus.py`: 4 real-looking documents plus a 140-item filler document, 48 questions: 40 answerable, 8 not in any document, 2 cross-tenant).
Numbers show direction, not production accuracy: re-run with real customer questions before relying on them.

## Retrieval quality (section-bounded 128-token chunks, top 4)

| Model | System | recall@1 | recall@4 | MRR | Hinglish @4 | Hindi @4 | median ms |
|---|---|---|---|---|---|---|---|
| MiniLM (today, 384-d) | dense + keyword re-rank (old) | 0.82 | 0.90 | 0.86 | 0.79 | 1.00 | 14 |
| MiniLM | keyword only (PostgreSQL full text) | 0.60 | 0.65 | 0.62 | 0.71 | 0.10 | 2 |
| MiniLM | **hybrid (dense + full text, RRF)** | 0.85 | **0.93** | 0.87 | 0.79 | 1.00 | 16 |
| paraphrase-multilingual-mpnet-base-v2 (768-d, 1.0 GB) | old | 0.82 | 0.93 | 0.88 | 0.79 | 1.00 | 22 |
| mpnet | hybrid | 0.82 | 0.90 | 0.85 | 0.79 | 1.00 | 24 |
| multilingual-e5-large (1024-d, 2.2 GB, 1.7 GiB RAM) | old | 0.88 | 0.97 | 0.92 | 0.93 | 1.00 | 54 |
| e5-large | hybrid | 0.90 | **0.97** | 0.93 | 0.93 | 1.00 | 58 |

Mixed Hindi-English questions: keyword-only 1.00, dense-only 0.75, hybrid 1.00. Cross-tenant leaks: 0 on every run.
`bge-m3` was not evaluated: the embedding server (fastembed 0.7.3) does not list it, and no OpenAI key with credit was available.

## Abstention (shipped thresholds, `knowledge_retrieval.DENSE_THRESHOLDS`)

| Model | answerable not "none" | answerable "strong" and correct | unanswerable "strong" | unanswerable "none" |
|---|---|---|---|---|
| MiniLM | 40/40 | 30/40 | 0/8 | 2/8 |
| e5-large | 40/40 | 30/40 | 0/8 | 1/8 |

Calibration rule: never "strong" on a question the documents cannot answer; then lose as few answerable questions as possible. So most
unanswerable questions come back "weak" (partial match, the agent is told to verify or hand over), not "none". The 8 unanswerable questions are
too few to trust the exact thresholds; collect real "not in the documents" questions and re-run `run_eval.py --calibrate`.
Cosine ranges differ by model (e5 scores unrelated text 0.75-0.85, MiniLM 0.15-0.5): thresholds are per model and an uncalibrated model can
never be "strong" by similarity.

## Chunking

Heading-bounded chunks (what Docling's `merge_peers` does, i.e. production): budgets of 96, 128 and 256 tokens gave identical hybrid recall@4 0.93;
48 tokens 0.90 (facts split). Merging across headings (128 / 256 / 400 / 600 tokens) was worse: 0.82 / 0.78 / 0.82 / 0.82, and sent 2.5-8x
more text per question (2,035 to 7,092 characters against 821). Overlap (10-20%) changed nothing. No change to the chunker was justified;
parent-child retrieval was not built because larger context did not help on this corpus.

## pgvector (scripts/rag_eval/bench_pgvector.py, bench_dense_modes.py)

* Clustered 30,000 vectors, 20 tenants: exact, ivfflat (probes 1 / 10 / iterative) and hnsw all gave recall@4 1.000 and 4-5 ms when the planner
  chose the tenant btree. Forced onto the vector index, hnsw without iterative scan under-filled 4/120 queries (recall 0.933) and with iterative scan
  recall 0.956; ivfflat stayed 1.000. No evidence supports replacing ivfflat.
* Mixed multi-tenant data (random vectors, 8 + 3 tenants, ~50,000 passages): the planner scans the tenant's own rows exactly whatever the ivfflat
  setting. Cost follows the tenant's size: 0.7 ms (45 passages), 13 ms (3,600), 110 ms (20,000). Vectors are stored 1536 wide (384 real).

## Load (scripts/rag_eval/bench_load.py, two runs each; machine was shared, so ranges)

| Scenario | p50 | p95 |
|---|---|---|
| small business, 45 passages | 5 ms | 7-14 ms |
| medium, 3,600 passages / 300 documents | 13-36 ms | 35-58 ms |
| medium, 16 at once | 48-252 ms | 311-489 ms |
| large, 20,000 passages / 40 documents | 203-382 ms | 326-541 ms |
| large, 16 at once | 1.2-1.8 s | 2.1-2.9 s |
| 8 organizations at once (32 concurrent, 320 queries) | 99-122 ms | 218-272 ms |
| embedding provider down (keyword only) | 5-12 ms, 30/30 answered | |
| slow provider (+400 ms) | 433-486 ms (the delay shows through) | |
| document replaced 15 times while 3 searchers ran | 0 empty results, 0 errors (about 58 queries) | |

The large-organization numbers are the weak spot: dense search cost grows with the tenant's own passages (1536-wide vectors). Keep each step's documents
narrow, or move to 384-wide storage (halfvec / smaller column) before onboarding organizations above roughly 10,000 passages.

## Embedding cache

Uncached embedding call (local MiniLM over HTTP): 12.3 ms median. Cached: 0.002 ms. In a loop of 5 repeated questions the hit rate is 98%; a real
hit rate was not measured (no production traffic). Only vectors are cached (key: organization, model, SHA-256 of the question; 10 minutes; 2,048 entries).

## Short vs long documents

All four real test documents whole: 2,184 characters per question. Searched: 821 characters per question at the same recall. `KB_WHOLE_MAX_DOCS` (5) and
`KB_WHOLE_MAX_CHARS` (20,000) decide when a step gets whole documents; above either it searches.
