"""rag hardening: upload screening state, keyword search column, tenant-integrity key

Revision ID: b5d7a2c9e4f1
Revises: f3a9d1b7c2e4

- documents: ``security_status`` (clean | quarantined | approved), ``security_flags``, ``scanned_at``.
- chunks: stored ``search_vector`` (tsvector, 'simple') with a GIN index, for keyword search.
- chunks: composite foreign key (document_id, organization_id) -> documents (id, organization_id),
  so a chunk can never carry a different organization than its document. Added NOT VALID and then
  validated: the migration stops with a clear error if existing data already breaks the rule.
- chunks: btree (organization_id, document_id) for the tenant-scoped query path.

Existing documents are ``clean``: they were accepted before screening existed. No vector index is
changed (see scripts/rag_eval/bench_pgvector.py for why).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b5d7a2c9e4f1"
down_revision: Union[str, None] = "f3a9d1b7c2e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "knowledge_base_documents",
        sa.Column(
            "security_status", sa.String(12), nullable=False, server_default="clean"
        ),
    )
    op.add_column(
        "knowledge_base_documents",
        sa.Column("security_flags", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "knowledge_base_documents",
        sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        "uq_kb_documents_id_org", "knowledge_base_documents", ["id", "organization_id"]
    )

    op.execute(
        "ALTER TABLE knowledge_base_chunks ADD COLUMN search_vector tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', coalesce(contextualized_text, chunk_text, ''))) STORED"
    )
    op.create_index(
        "ix_kb_chunks_search_vector",
        "knowledge_base_chunks",
        ["search_vector"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_kb_chunks_org_document",
        "knowledge_base_chunks",
        ["organization_id", "document_id"],
    )

    op.execute(
        "ALTER TABLE knowledge_base_chunks ADD CONSTRAINT fk_kb_chunks_document_org "
        "FOREIGN KEY (document_id, organization_id) REFERENCES knowledge_base_documents (id, organization_id) "
        "ON DELETE CASCADE NOT VALID"
    )
    op.execute(
        "ALTER TABLE knowledge_base_chunks VALIDATE CONSTRAINT fk_kb_chunks_document_org"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE knowledge_base_chunks DROP CONSTRAINT fk_kb_chunks_document_org"
    )
    op.drop_index("ix_kb_chunks_org_document", table_name="knowledge_base_chunks")
    op.drop_index("ix_kb_chunks_search_vector", table_name="knowledge_base_chunks")
    op.execute("ALTER TABLE knowledge_base_chunks DROP COLUMN search_vector")
    op.drop_constraint(
        "uq_kb_documents_id_org", "knowledge_base_documents", type_="unique"
    )
    op.drop_column("knowledge_base_documents", "scanned_at")
    op.drop_column("knowledge_base_documents", "security_flags")
    op.drop_column("knowledge_base_documents", "security_status")
