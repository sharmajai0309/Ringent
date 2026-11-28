"""Metrics for the knowledge base. Labels are fixed lists: no organization, document, query,
file name or error text can reach a series."""

from api.services.observability.metrics import get_runtime, valid_duration

EVENTS = frozenset(
    {
        # ingestion
        "upload_rejected",
        "upload_accepted",
        "malware_detected",
        "document_quarantined",
        "document_approved",
        "processing_failed",
        "reprocessed",
        "worker_org_mismatch",
        "uuid_binding_refused",
        # retrieval
        "retrieval",
        "retrieval_none",
        "retrieval_weak",
        "retrieval_unavailable",
        "dense_unavailable",
        "embedding_cache_hit",
        "embedding_cache_miss",
        # security
        "cross_tenant_refused",
        "unauthorized_document",
        "injection_detected",
        "cache_invalidated",
    }
)
REASONS = frozenset(
    {
        "unsupported_type",
        "type_mismatch",
        "malformed",
        "too_large",
        "empty",
        "encrypted",
        "macros",
        "archive_too_many_entries",
        "archive_path",
        "archive_too_large",
        "archive_ratio",
        "encoding",
        "extracted_too_large",
        "scanner_unavailable",
        "malware",
        "other",
    }
)
STAGES = frozenset({"dense", "keyword", "total", "embed"})


def record(event: str, reason: str = "other") -> None:
    runtime = get_runtime()
    if runtime is None or event not in EVENTS:
        return
    runtime.kb_events.add(
        1, {"event": event, "reason": reason if reason in REASONS else "other"}
    )


def record_duration(stage: str, ms: float) -> None:
    runtime = get_runtime()
    if runtime is None or stage not in STAGES or not valid_duration(ms / 1000):
        return
    runtime.kb_retrieval_duration.record(ms / 1000, {"stage": stage})
