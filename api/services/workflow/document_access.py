"""Which knowledge documents a call flow names, and whether it may name them."""

from __future__ import annotations

from typing import Any

from api.db import db_client


def document_uuids_in(definition: dict[str, Any] | None) -> set[str]:
    return {
        uuid
        for node in (definition or {}).get("nodes", []) or []
        for uuid in (node.get("data") or {}).get("document_uuids", []) or []
    }


async def foreign_document_uuids(
    definition: dict[str, Any] | None, organization_id: int
) -> set[str]:
    """Documents in the flow that belong to another organization.

    A UUID with no row at all passes: it names nothing, and an agent can hold one after
    a document's retention ended, which must not stop its owner saving the flow.
    """
    uuids = document_uuids_in(definition)
    if not uuids:
        return set()
    owners = await db_client.get_document_owners(uuids)
    return {uuid for uuid, owner in owners.items() if owner != organization_id}


def collection_uuids_in(definition: dict[str, Any] | None) -> set[str]:
    return {
        uuid
        for node in (definition or {}).get("nodes", []) or []
        for uuid in (node.get("data") or {}).get("collection_uuids", []) or []
    }


async def foreign_collection_uuids(
    definition: dict[str, Any] | None, organization_id: int
) -> set[str]:
    owners = await db_client.get_collection_owners(collection_uuids_in(definition))
    return {uuid for uuid, owner in owners.items() if owner != organization_id}


async def with_collection_documents(
    workflow_json: dict[str, Any] | None, organization_id: int | None
) -> dict[str, Any] | None:
    """The flow with each step's collections added to its ``document_uuids``, so retrieval
    keeps its document-based contract. Membership is read now, at call start: a document
    added to a collection reaches the next call. Returns the input unchanged when no step
    names a collection; never mutates it."""
    wanted = collection_uuids_in(workflow_json)
    if not wanted or not organization_id:
        return workflow_json
    resolved = await db_client.document_uuids_for_collections(organization_id, wanted)
    nodes = []
    for node in workflow_json.get("nodes", []) or []:
        data = node.get("data") or {}
        collections = data.get("collection_uuids") or []
        if collections:
            documents = list(data.get("document_uuids") or [])
            for collection in collections:
                documents += [
                    d for d in resolved.get(collection, []) if d not in documents
                ]
            node = {**node, "data": {**data, "document_uuids": documents}}
        nodes.append(node)
    return {**workflow_json, "nodes": nodes}
