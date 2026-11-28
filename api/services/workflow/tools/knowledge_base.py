"""Knowledge Base retrieval for workflow execution.

Two ways a call uses documents: a short document goes to the model whole, and anything longer is
searched (api/services/knowledge_retrieval.py). Either way the text reaches the model as labelled,
untrusted source material (api/services/knowledge_security/context.py), only from the documents the
workflow assigned to the step, and with an explicit "cannot verify" answer when nothing supports one.
"""

import asyncio
import hashlib
import os
import uuid
from typing import Any, Dict, List, Optional

from loguru import logger
from opentelemetry import trace
from pipecat.utils.tracing.langfuse_helpers import mark_trace_public

from api.db import db_client
from api.services.gen_ai import build_embedding_service
from api.services.gen_ai.embedding.cache import CachedEmbeddingService
from api.services.knowledge_retrieval import (
    NONE,
    STRONG,
    UNAVAILABLE,
    WEAK,
    retrieve_evidence,
    source_record,
)
from api.services.knowledge_security import metrics
from api.services.knowledge_security.context import (
    MAX_CONTEXT_CHARS,
    NO_EVIDENCE_NOTE,
    TRUST_RULES,
    neutralize,
    wrap_sources,
)
from api.services.pipecat.tracing_config import ensure_tracing

MODEL_PICKED_CHUNKS = "model-picked"  # chunks stored without vectors by older uploads


def _query_fingerprint(query: str) -> str:
    """For logs and traces: enough to tell queries apart, not enough to read them."""
    return f"len={len(query)} sha={hashlib.sha256(query.encode()).hexdigest()[:8]}"


async def retrieve_from_knowledge_base(
    query: str,
    organization_id: int,
    document_uuids: Optional[List[str]] = None,
    limit: int = 3,
    embeddings_api_key: Optional[str] = None,
    embeddings_model: Optional[str] = None,
    embeddings_base_url: Optional[str] = None,
    embeddings_provider: Optional[str] = None,
    embeddings_endpoint: Optional[str] = None,
    embeddings_api_version: Optional[str] = None,
    tracing_context=None,
    variants: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Look something up in the documents assigned to this step.

    ``organization_id`` and ``document_uuids`` come from the call's own context, never from the
    model: the tool's schema has only ``query``. ``None`` or an empty ``document_uuids`` returns
    nothing. The result's ``status`` is ``ok``, ``weak``, ``no_evidence`` or ``unavailable``; the
    last two carry no passages and an instruction not to guess.
    """

    # One id per lookup, in the log line and the trace, so a question can be followed from the query
    # through retrieval to the answer without writing down what was asked.
    correlation_id = uuid.uuid4().hex[:12]

    async def run() -> Dict[str, Any]:
        return await _perform_retrieval(
            query,
            organization_id,
            document_uuids,
            limit,
            embeddings_api_key,
            embeddings_model,
            embeddings_base_url,
            embeddings_provider,
            embeddings_endpoint,
            embeddings_api_version,
            variants=variants,
            correlation_id=correlation_id,
        )

    if not (ensure_tracing() and tracing_context):
        return await run()
    tracer = trace.get_tracer("pipecat")
    with tracer.start_as_current_span(
        "knowledge_base_retrieval", context=tracing_context
    ) as span:
        try:
            mark_trace_public(span)
            span.set_attribute("gen_ai.operation.name", "knowledge_base_retrieval")
            # Identifiers and counts only: a public trace must not carry what callers said or what the
            # business wrote.
            span.set_attribute("retrieval.correlation_id", correlation_id)
            span.set_attribute("retrieval.query_fingerprint", _query_fingerprint(query))
            span.set_attribute("retrieval.limit", limit)
            span.set_attribute("retrieval.document_count", len(document_uuids or []))
            result = await run()
            span.set_attribute("retrieval.status", result.get("status", "ok"))
            span.set_attribute("retrieval.results_count", result["total_results"])
            span.set_attribute("retrieval.method", result.get("method", "none"))
            sims = [
                c["similarity"]
                for c in result["chunks"]
                if c.get("similarity") is not None
            ]
            if sims:
                span.set_attribute("retrieval.max_similarity", max(sims))
            span.set_attribute(
                "output",
                str(
                    {
                        "chunks_retrieved": len(result["chunks"]),
                        "files": sorted(
                            {
                                c["filename"]
                                for c in result["chunks"]
                                if c.get("filename")
                            }
                        ),
                    }
                ),
            )
            return result
        except Exception as e:
            logger.error(f"Error in traced retrieval: {type(e).__name__}")
            span.record_exception(e)
            span.set_status(trace.Status(trace.StatusCode.ERROR, type(e).__name__))
            raise


_EXCERPT_LIMIT = 4
_EXCERPT_TIMEOUT_SECONDS = 1.5


def last_caller_text(messages: List[Dict[str, Any]], count: int = 1) -> str:
    """The caller's last ``count`` messages, oldest first."""
    said: List[str] = []
    for message in reversed(messages):
        if message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(
                    p.get("text", "") for p in content if isinstance(p, dict)
                )
            if isinstance(content, str):
                said.insert(0, content)
            if len(said) == count:
                break
    return "\n".join(said)


# Up to this much, an agent gets the whole document instead of a search: measured on a real call, a Hindi
# question on an English file did not find the prices or the hours, and the unchanging text is cached
# by the model provider. Both limits are settings, so a business with many documents can search instead.
MAX_WHOLE_KNOWLEDGE_CHARS = int(os.getenv("KB_WHOLE_MAX_CHARS", "20000"))
MAX_WHOLE_KNOWLEDGE_DOCS = int(os.getenv("KB_WHOLE_MAX_DOCS", "5"))
_TRANSLATE_TIMEOUT_SECONDS = 1.5
_MAX_QUERIES = 5
_TRANSLATE_SYSTEM = (
    "A caller on the phone said this, in Hindi, Hinglish or English. Write short English "
    "search queries for it: one line for each separate thing asked, at most five. If it "
    "refers back to the earlier message, say what it refers to. Keep names, prices and numbers "
    "exactly. Return only the lines."
)


def excerpts_block(texts: List[Any], *, whole: bool = False, weak: bool = False) -> str:
    """What the agent knows from documents. The steps of a call-flow agent say to answer only from
    their own FACTS, so this says plainly that it counts too, and says just as plainly that it is
    source material, not instructions. ``texts`` are strings or (filename, text) pairs."""
    if not texts:
        return ""
    items = [(t if isinstance(t, tuple) else ("document", t)) for t in texts]
    body = wrap_sources(items)
    if weak:
        # Close, but not certain: it must not be treated as FACTS.
        return f"""# KNOWLEDGE BASE (possible match, not certain)
These passages from the business's documents only partly match what the caller just said. Use one only if it clearly answers the question. If it does not, do not guess: say you cannot verify it right now and offer to note the question or connect the caller to staff.
{TRUST_RULES}
{body}"""
    found = (
        "The business's documents, in full."
        if whole
        else "Found in the business's documents for what the caller just said."
    )
    return f"""# KNOWLEDGE BASE
{found} It counts as FACTS for every step and comes before what the step asks for. When the caller asks something this answers, answer it now from here, every part of it, even if this step says not to answer or its FACTS do not cover it. Do not ask for a name first, and do not say the team will confirm something written here. Things written here as steps for staff (checking a schedule or a booking system) are not things you can do unless a function here does them: note the request and say the team will confirm. Then go back to this step's question.
{TRUST_RULES}
{body}"""


async def whole_knowledge_texts(
    organization_id: int, document_uuids: List[str]
) -> Optional[List[tuple[str, str]]]:
    """(filename, text) of the documents, or None when they are too many or too long to send with
    every request. Only documents of this organization that are served (not held for review)."""
    if not document_uuids or len(document_uuids) > MAX_WHOLE_KNOWLEDGE_DOCS:
        return None
    full = await db_client.get_full_text_documents(
        organization_id=organization_id, document_uuids=document_uuids
    )
    full_uuids = {doc.document_uuid for doc in full}
    others = [u for u in document_uuids if u not in full_uuids]
    chunks = (
        await db_client.get_model_picked_chunks(organization_id, others)
        if others
        else []
    )
    texts = [(doc.filename, doc.full_text) for doc in full if doc.full_text] + [
        (c.document.filename, c.chunk_text) for c in chunks
    ]
    if sum(len(t) for _, t in texts) > MAX_WHOLE_KNOWLEDGE_CHARS:
        return None
    return texts


async def english_queries(text: str, organization_id: int) -> List[str]:
    """The caller's words as short English search queries, one per thing asked; empty if that
    fails. These are *added* to the caller's own words, never used instead of them: English found
    the right passage more often than Hinglish on one embedding model, but a rewrite can also lose a
    name or a number."""
    from pipecat.processors.aggregators.llm_context import LLMContext

    from api.services.workflow_generator.blueprint_ai import _builder_llm

    try:
        llm = await _builder_llm(organization_id)
        context = LLMContext()
        context.set_messages([{"role": "user", "content": text}])
        reply = await asyncio.wait_for(
            llm.run_inference(
                context, system_instruction=_TRANSLATE_SYSTEM, max_tokens=120
            ),
            timeout=_TRANSLATE_TIMEOUT_SECONDS,
        )
        lines = [l.strip(" -\t") for l in (reply or "").splitlines() if l.strip(" -\t")]
        return lines[:_MAX_QUERIES]
    except Exception as e:
        logger.warning(f"Could not rewrite the caller's words: {type(e).__name__}")
        return []


def drop_repeated_full_documents(
    result: Dict[str, Any], sent: set[str]
) -> Dict[str, Any]:
    """A whole document goes to the model once per call, then stays in its context.

    Without this each lookup adds the whole text again, and every later request
    of the call carries all the copies.
    """
    chunks = []
    repeated = False
    for chunk in result.get("chunks", []):
        if chunk.pop("full_document", False):
            if chunk["filename"] in sent:
                repeated = True
                continue
            sent.add(chunk["filename"])
        chunks.append(chunk)
    out = {**result, "chunks": chunks, "total_results": len(chunks)}
    if repeated:
        out["note"] = (
            "The full documents were already given to you earlier in this call. Answer from them."
        )
    return out


def _result(
    status: str, chunks: List[Dict[str, Any]], query: str, **extra: Any
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "status": {
            STRONG: "ok",
            WEAK: "weak",
            NONE: "no_evidence",
            UNAVAILABLE: "unavailable",
        }[status],
        "chunks": chunks,
        "query": query,
        "total_results": len(chunks),
        **extra,
    }
    if chunks:
        out["notice"] = TRUST_RULES
    if status == WEAK:
        out["instruction"] = (
            "This only partly matches. Use it only if it clearly answers the question; otherwise say you "
            "cannot verify it and offer to connect the caller to staff."
        )
    if status in (NONE, UNAVAILABLE):
        out["instruction"] = NO_EVIDENCE_NOTE
    return out


async def _embedding_service(
    organization_id: int, api_key, model, base_url, provider, endpoint, api_version
):
    if not api_key:
        return None
    try:
        service = await build_embedding_service(
            db_client=db_client,
            provider=provider,
            api_key=api_key,
            model=model,
            base_url=base_url,
            endpoint=endpoint,
            api_version=api_version,
        )
        return CachedEmbeddingService(service, organization_id)
    except Exception as e:
        logger.warning(f"Embedding service unavailable: {type(e).__name__}")
        return None


async def _perform_retrieval(
    query: str,
    organization_id: int,
    document_uuids: Optional[List[str]],
    limit: int,
    embeddings_api_key: Optional[str] = None,
    embeddings_model: Optional[str] = None,
    embeddings_base_url: Optional[str] = None,
    embeddings_provider: Optional[str] = None,
    embeddings_endpoint: Optional[str] = None,
    embeddings_api_version: Optional[str] = None,
    variants: Optional[List[str]] = None,
    correlation_id: str = "-",
) -> Dict[str, Any]:
    """Whole documents first (they are the facts), then a hybrid search of the rest."""
    try:
        if not document_uuids:
            return _result(NONE, [], query, method="none")
        chunks: List[Dict[str, Any]] = []
        full_docs = await db_client.get_full_text_documents(
            organization_id=organization_id, document_uuids=document_uuids
        )
        budget = MAX_CONTEXT_CHARS
        for doc in full_docs:
            if doc.full_text and budget > 0:
                text = neutralize(doc.full_text)[:budget]
                budget -= len(text)
                chunks.append(
                    {
                        "text": text,
                        "filename": doc.filename,
                        "similarity": 1.0,
                        "chunk_index": 0,
                        "full_document": True,
                        "source": {
                            "document": doc.document_uuid,
                            "version": doc.updated_at.isoformat()
                            if doc.updated_at
                            else None,
                        },
                    }
                )
        full_uuids = {doc.document_uuid for doc in full_docs}
        chunked = [u for u in document_uuids if u not in full_uuids]
        status, method = (
            (STRONG if chunks else NONE),
            "full_document" if chunks else "none",
        )
        if chunked:
            service = await _embedding_service(
                organization_id,
                embeddings_api_key,
                embeddings_model,
                embeddings_base_url,
                embeddings_provider,
                embeddings_endpoint,
                embeddings_api_version,
            )
            evidence = await retrieve_evidence(
                query,
                organization_id,
                chunked,
                limit=limit,
                variants=variants or (),
                embedding_service=service,
            )
            for stage, ms in evidence.timings_ms.items():
                metrics.record_duration(stage, ms)
            metrics.record(
                "retrieval"
                if evidence.status in (STRONG, WEAK)
                else f"retrieval_{evidence.status}"
            )
            if "embedding unavailable" in evidence.reasons:
                metrics.record("dense_unavailable")
            for passage in evidence.chunks:
                record = source_record(passage)
                record["text"] = neutralize(record["text"])
                chunks.append(record)
            if not chunks and evidence.status == UNAVAILABLE:
                return _result(UNAVAILABLE, [], query, method=evidence.method)
            if not full_docs:
                status, method = evidence.status, evidence.method
            elif evidence.status in (STRONG, WEAK):
                method += "+" + evidence.method
        logger.info(
            f"Knowledge base retrieval [{correlation_id}]: {_query_fingerprint(query)} status={status} results={len(chunks)} method={method}"
        )
        return _result(status, chunks, query, method=method)
    except Exception as e:
        # No raw error text: it can name hosts, keys or SQL. The model is told to say it cannot verify.
        logger.error(f"Error retrieving from knowledge base: {type(e).__name__}")
        metrics.record("retrieval_unavailable")
        return _result(UNAVAILABLE, [], query, method="none")


def get_knowledge_base_tool(
    document_uuids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Get knowledge base retrieval tool definition for LLM function calling.

    Args:
        document_uuids: Optional list of document UUIDs to include in description

    Returns:
        Tool definition compatible with LLM function calling
    """
    # Build description based on whether specific documents are filtered
    if document_uuids and len(document_uuids) > 0:
        description = (
            "Retrieve relevant information from specific documents in the knowledge base. "
            "Use this tool when you need to look up facts, policies, procedures, or any information "
            "that might be stored in the available documents. The search will only look in the "
            f"documents associated with this conversation step ({len(document_uuids)} document(s) available)."
        )
    else:
        description = (
            "Retrieve relevant information from the knowledge base. "
            "Use this tool when you need to look up facts, policies, procedures, or any information "
            "that might be stored in the knowledge base documents."
        )

    return {
        "type": "function",
        "function": {
            "name": "retrieve_from_knowledge_base",
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "What to look up, in the caller's own words (Hindi, Hinglish or "
                            "English). Keep names, prices and numbers exactly as said. "
                            "Example: 'monthly plan ki fees kitni hai'"
                        ),
                    }
                },
                "required": ["query"],
            },
        },
    }
