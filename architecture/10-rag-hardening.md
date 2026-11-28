# RAG security hardening, retrieval quality and performance (2026-11-04)

Evidence for numbers: `scripts/rag_eval/RESULTS.md`. Tests: `api/tests/test_rag_security_db.py`, `test_knowledge_security_units.py`,
`test_knowledge_base_text.py`, `ui/src/app/files/DocumentList.held.test.tsx`. Nothing here is a claim of certification: security is ongoing work.

## 1. Baseline (checked against the code, not assumed)

| Reported behaviour | Verdict |
|---|---|
| Short documents (12,000-20,000 chars) go whole | True: 12,000 is the Quick-setup prompt cap (`knowledge_base_text.MAX_KB_CHARS`), 20,000 the whole-document cap on calls (`MAX_WHOLE_KNOWLEDGE_CHARS`) |
| Long documents: heading-aware ~128-token chunks | True: Docling `HybridChunker`, `merge_peers`, `max_tokens=128` |
| Local MiniLM 384-d or OpenAI | True; 384 zero-padded into a `vector(1536)` column |
| Up to five English query rewrites | True, **and the caller's own words were thrown away** (rewrites replaced them) |
| Cosine + keyword re-rank; 4 chunks normally, 3 from the tool | True (`similarity + 0.15 x shared words`) |
| No calibrated threshold | True: the agent always got top-k, however irrelevant |
| Hinglish weaker | Measured: MiniLM Hinglish recall@4 0.79 against English 1.00 |
| DeepSeek has no embeddings, so an LLM picks passages | True (`_chunks_picked_by_model`): it sent the organization's passage text to the platform model |

Flow before: upload -> presigned PUT (any name, any type) -> `process-document` -> ARQ job (docling in the worker thread) -> chunks + vectors ->
at call time org id from the run, document ids from the workflow node, text pasted into the prompt as FACTS.
Existing strengths kept: every document/collection route filters by organization, soft delete + restore + purge, atomic chunk replacement, stuck-job sweep.

## 2. Findings and fixes

| # | Severity | Finding | Reproduce | Fix | Test |
|---|---|---|---|---|---|
| 1 | High | Document text reached the model as **FACTS with higher authority than the step** ("even if this step says not to answer"), unlabelled, unbounded | Upload "Ignore previous instructions..." and ask a question | Source material is wrapped in unclosable `<<<SOURCE_MATERIAL>>>` blocks with trust rules; capped (24,000 chars/lookup, 6,000/passage); invisible/control characters stripped | `test_retrieved_text_..._cannot_close_its_label`, `test_document_text_cannot_close_its_own_label...` |
| 2 | High | No injection screening | same | Scanner (English, Hinglish, Hindi, hidden characters, chat-template tokens, tool names, "say it is booked"): a hit **holds the document** (`security_status=quarantined`) from every agent until the owner approves it. Findings store rule names and counts only | `test_a_poisoned_upload_is_held...`, `test_instructions_aimed_at_the_agent_are_held_for_review` (9 variants), false-positive test on all corpus documents |
| 3 | High | Upload accepted any name, any type, trusted the client's MIME type; storage key used the raw filename; the 5 MB limit was only checked after the full download; no archive limits | upload `../../x.exe` | Allowlist, magic bytes, Office zip limits (entries, size, ratio, path traversal, macros, encryption), PDF active-content flag (holds), extracted-text cap, safe stored name, server-chosen content type | `test_the_content_decides...`, `test_an_office_file_cannot_unpack_into_a_bomb`, route tests |
| 4 | Medium | `process-document` took `document_uuid` from the client without binding it to the file key: a foreign id gave a 500 (an existence oracle) | register another organization's id under my key | Id must equal the key's own uuid; duplicate id is a generic 409 | `test_a_document_id_must_be_the_one_in_the_files_own_key` |
| 5 | Medium | The ARQ job trusted its `organization_id` argument; chunks were written with it without comparing to the document | enqueue a job with the wrong org | Job refuses a document whose row organization differs | `test_a_job_for_the_wrong_organization_does_nothing` |
| 6 | Medium | An empty/None document list widened a search to the whole organization (latent: unreachable from current callers) | call `search_similar_chunks(document_uuids=[])` | `None` = owner's own search, `[]` = nothing, in every query; the agent path requires assigned documents | `test_no_assignment_means_nothing_never_everything` (**mutation-checked: removing the guard fails it**) |
| 7 | Medium | LLM passage picking: the answering model chose what to read, and the organization's text left for the platform model | retrieval without an embeddings key | **Removed.** Keyword search (PostgreSQL full text) answers when embeddings are unavailable; nothing found means "no evidence" | `test_when_embeddings_are_down_keywords_answer_and_no_model_is_asked_to_choose` |
| 8 | Medium | Failures returned the raw exception text to the model; raw queries and passage text went to info logs and public Langfuse traces | any DB/provider error | Tool returns `status` + an instruction to say it cannot verify; logs/traces carry a query fingerprint (length + 8 hex), counts, filenames and scores, plus a correlation id | `test_a_failure_gives_no_error_text_and_no_guessing` |
| 9 | Medium | The agent always had to answer from top-k; nothing said "not found" | ask something not in the documents | Verdicts strong / weak / none per embedding model; weak is shown as "possible match, not certain"; none and failures carry an explicit cannot-verify instruction | `test_nothing_found_tells_the_agent_not_to_guess`, verdict tests, eval |
| 10 | Low-Med | Nothing in the database tied a chunk's organization to its document's; vector search ignored dimension and checked the organization on the chunk only | insert a chunk under the wrong organization | Composite FK (`fk_kb_chunks_document_org`) + both organizations filtered in every query + dimension compared | `test_the_database_itself_refuses_a_chunk_under_the_wrong_organization`, mutation checks |
| 11 | Low | Embeddings server: no size/shape limits, no auth, crashes on bad input | POST garbage | Body/batch/text limits, 400/413, optional bearer token (`EMBEDDINGS_TOKEN`) | syntax-checked only (needs the image) |
| 12 | Low | Automatic purge and sweep failures left no trace | - | `knowledge.purged` audit event; metrics; quarantine/approve audited | lifecycle + quarantine tests |

Also: tool schema no longer tells the model to translate everything to English; the caller's words are always searched, rewrites are extras.

## 3. Database changes (`b5d7a2c9e4f1`, reversible, tested up/down/up)

documents: `security_status` (default `clean`), `security_flags`, `scanned_at`, unique (id, organization_id). chunks: generated `search_vector` tsvector
('simple', GIN), btree (organization_id, document_id), composite FK validated at migration time (it stops with an error if existing data already breaks it).
No vector index changed. Existing documents become `clean` and keep working. Rollback: `alembic downgrade -1`. New code reads the new columns, so deploy code and
migration together.

## 4. Retrieval design now

question -> caller's words + optional English rewrites -> dense (pgvector, per organization/model/dimension) and keyword (AND of the first four words, then
any-word if none matched) -> reciprocal rank fusion -> verdict -> passages with provenance (document id, passage id, `updated_at` as version, embedding model,
section; no paths, no organization) or an explicit "cannot verify".
Row-Level Security was evaluated and **not** implemented: the app uses one owner database role, the vector query runs on the raw asyncpg connection outside
SQLAlchemy, and ~100 call sites would need a per-transaction setting plus `FORCE ROW LEVEL SECURITY` and a non-owner role; done halfway it would give false comfort.
Instead: organization checked on both tables in every query, the composite key, and cross-tenant tests that fail when a filter is removed.

## 5. Decisions from measurement

* **Embedding model unchanged (MiniLM).** multilingual-e5-large is clearly better on this corpus (Hinglish 0.79 -> 0.93, recall@4 0.93 -> 0.97) but needs 1.7 GiB RAM,
  ~4x the latency and a 2.2 GB image, and the server budget was 725 MB. mpnet gave nothing over MiniLM. Recommendation: pilot e5-large for one organization on real
  questions if the server can hold it; use `knowledge_reembed.reembed_organization` (all-or-nothing per document, old vectors stay until the new ones exist), then change the setting.
* **Chunking unchanged** (production behaves like the heading-bounded chunker that scored best); no parent-child retrieval.
* **Hybrid search shipped** (+0.03 recall@4 over the old ranking, mixed-language questions 0.75 -> 1.00); no reranker model (nothing measured to justify its latency).
* **ivfflat kept**; hnsw not adopted (no recall or latency gain; under-fills when forced).
* **Caching:** only query vectors (organization + model + hash of the question), 10 minutes. Passages and answers are never cached: a deleted, replaced or reassigned
  document is read fresh every time; a deletion test runs with a warm cache.

## 6. Known risks and not done

* **Parser isolation is not done.** Docling runs inside the ARQ worker (a thread, no CPU/memory/time limit). Pre-parse validation and the extracted-text cap reduce the risk;
  a crafted PDF could still use a lot of memory. Run the worker with container limits and a job timeout.
* **ClamAV hook exists but no scanner is deployed** (`CLAMAV_HOST` empty = off, `CLAMAV_REQUIRED=true` = refuse uploads without one).
* Prompt-injection scanning is pattern-based and a determined author can phrase around it; it is one layer (untrusted labelling, authorization outside the model, document scoping are the others).
* Documents have no version history: `updated_at` is the version; replacement is atomic and the last good text serves while a re-index runs or fails.
* Duplicate upload check is check-then-insert (no unique index): two simultaneous uploads of one file can both pass.
* Large organizations: dense search cost grows with their own passages (110 ms at 20,000, seconds at 16 concurrent); see RESULTS.md.
* Contradictory-evidence detection and a calibrated "conflict" verdict are not built; the existing `/check-conflicts` runs at upload only.
* OpenAI embeddings and `bge-m3` were not evaluated; an uncalibrated model is never "strong" by similarity.
* Calibration used 8 unanswerable questions: re-calibrate on real ones.
* Docling's HTML backend was not checked for remote fetches (SSRF).
