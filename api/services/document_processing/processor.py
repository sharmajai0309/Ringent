"""Self-hosted knowledge-base document processing with Docling.

Converts an uploaded file to a Docling document and either exports its full
text or splits it into heading-aware chunks with ``HybridChunker``. The result
has the same shape the knowledge-base task has always consumed:

    {
      "mode": "chunked" | "full_document",
      "docling_metadata": {...},
      "full_text": str | None,
      "chunks": [{"chunk_text", "contextualized_text", "chunk_index",
                  "chunk_metadata", "token_count"}],
    }

Docling (and torch) are heavy, so they are imported lazily and the converter
is built once per worker process. Conversion is CPU-bound and runs in a
thread so the ARQ event loop stays responsive.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import threading
from functools import lru_cache
from typing import Any

from loguru import logger

TOKENIZER_ENCODING = "cl100k_base"

# Extensions Docling converts natively.
_DOCLING_EXTENSIONS = {".pdf", ".docx", ".pptx", ".xlsx", ".html", ".htm", ".md"}
# Plain-text formats are handed to Docling as Markdown.
_TEXT_EXTENSIONS = {".txt", ".json", ".csv"}

_converter_lock = threading.Lock()


class DocumentProcessingError(Exception):
    """A user-facing reason the document could not be processed."""


def _ocr_enabled() -> bool:
    return os.getenv("DOCLING_ENABLE_OCR", "false").lower() == "true"


@lru_cache(maxsize=1)
def _converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pdf_options = PdfPipelineOptions()
    pdf_options.do_ocr = _ocr_enabled()
    pdf_options.do_table_structure = True
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options)}
    )


@lru_cache(maxsize=8)
def _chunker(max_tokens: int, merge_peers: bool):
    import tiktoken
    from docling.chunking import HybridChunker
    from docling_core.transforms.chunker.tokenizer.openai import OpenAITokenizer

    tokenizer = OpenAITokenizer(
        tokenizer=tiktoken.get_encoding(TOKENIZER_ENCODING),
        max_tokens=max_tokens,
    )
    return HybridChunker(tokenizer=tokenizer, merge_peers=merge_peers)


def _prepare_input(file_path: str, filename: str) -> tuple[str, str | None]:
    """Return a path Docling can read, plus a temp dir to clean up (if any)."""
    extension = os.path.splitext(filename or file_path)[1].lower()
    if extension in _DOCLING_EXTENSIONS:
        return file_path, None
    if extension == ".doc":
        raise DocumentProcessingError(
            "Old Word (.doc) files are not supported. Please save the file as "
            ".docx or PDF and upload it again."
        )
    if extension in _TEXT_EXTENSIONS or not extension:
        with open(file_path, "rb") as fh:
            text = fh.read().decode("utf-8", errors="replace")
        if not text.strip():
            raise DocumentProcessingError("The file is empty.")
        if extension == ".json":
            text = f"```json\n{text}\n```"
        temp_dir = tempfile.mkdtemp(prefix="kb-")
        md_path = os.path.join(temp_dir, "document.md")
        with open(md_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return md_path, temp_dir
    raise DocumentProcessingError(f"Unsupported file type: {extension}")


def _page_numbers(chunk) -> list[int]:
    pages: set[int] = set()
    for item in getattr(chunk.meta, "doc_items", None) or []:
        for prov in getattr(item, "prov", None) or []:
            page = getattr(prov, "page_no", None)
            if page is not None:
                pages.add(int(page))
    return sorted(pages)


def _process_sync(
    file_path: str,
    filename: str,
    retrieval_mode: str,
    max_tokens: int,
    merge_peers: bool,
) -> dict[str, Any]:
    source_path, temp_dir = _prepare_input(file_path, filename)
    try:
        with _converter_lock:
            converter = _converter()
        result = converter.convert(source_path)
        document = result.document

        metadata: dict[str, Any] = {
            "processor": "docling",
            "source_format": getattr(result.input.format, "value", None),
            "num_pages": len(getattr(document, "pages", {}) or {}),
            "ocr": _ocr_enabled(),
        }

        if retrieval_mode == "full_document":
            full_text = document.export_to_markdown()
            if not full_text.strip():
                raise DocumentProcessingError("No readable text was found in the file.")
            metadata["char_count"] = len(full_text)
            return {
                "mode": "full_document",
                "docling_metadata": metadata,
                "full_text": full_text,
                "chunks": [],
            }

        chunker = _chunker(max_tokens, merge_peers)
        tokenizer = chunker.tokenizer
        chunks = []
        for index, chunk in enumerate(chunker.chunk(dl_doc=document)):
            text = (chunk.text or "").strip()
            if not text:
                continue
            contextualized = chunker.contextualize(chunk=chunk)
            chunks.append(
                {
                    "chunk_text": text,
                    "contextualized_text": contextualized,
                    "chunk_index": index,
                    "chunk_metadata": {
                        "headings": list(getattr(chunk.meta, "headings", None) or []),
                        "page_numbers": _page_numbers(chunk),
                    },
                    "token_count": tokenizer.count_tokens(contextualized),
                }
            )
        if not chunks:
            raise DocumentProcessingError("No readable text was found in the file.")
        metadata["chunk_count"] = len(chunks)
        metadata["max_tokens"] = max_tokens
        return {
            "mode": "chunked",
            "docling_metadata": metadata,
            "full_text": None,
            "chunks": chunks,
        }
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


async def process_document(
    *,
    file_path: str,
    filename: str,
    retrieval_mode: str = "chunked",
    max_tokens: int = 128,
    merge_peers: bool = True,
) -> dict[str, Any]:
    """Convert and (optionally) chunk a document. Raises DocumentProcessingError
    with a user-facing message for unsupported or empty files."""
    logger.info(
        f"Processing document with Docling: {filename} "
        f"(mode={retrieval_mode}, max_tokens={max_tokens})"
    )
    return await asyncio.to_thread(
        _process_sync, file_path, filename, retrieval_mode, max_tokens, merge_peers
    )
