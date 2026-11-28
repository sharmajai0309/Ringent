"""Factory for embedding services.

Centralizes the provider branching (Azure / OpenAI-compatible) used by document
ingestion, the search route, and the RAG tool.
"""

from typing import Optional

from api.db.db_client import DBClient

from .azure_openai_service import AzureOpenAIEmbeddingService
from .base import BaseEmbeddingService
from .openai_service import OpenAIEmbeddingService

DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_AZURE_API_VERSION = "2024-02-15-preview"


async def build_embedding_service(
    *,
    db_client: DBClient,
    provider: Optional[str],
    api_key: Optional[str],
    model: Optional[str],
    base_url: Optional[str] = None,
    endpoint: Optional[str] = None,
    api_version: Optional[str] = None,
) -> BaseEmbeddingService:
    """Construct the right embedding service for a provider/config."""
    from api.services.configuration.registry import ServiceProviders

    model_id = model or DEFAULT_EMBEDDING_MODEL

    if provider == ServiceProviders.AZURE.value and endpoint:
        return AzureOpenAIEmbeddingService(
            db_client=db_client,
            api_key=api_key,
            endpoint=endpoint,
            model_id=model_id,
            api_version=api_version or DEFAULT_AZURE_API_VERSION,
        )

    return OpenAIEmbeddingService(
        db_client=db_client,
        api_key=api_key,
        model_id=model_id,
        base_url=base_url,
    )
