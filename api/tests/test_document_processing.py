"""Tests for local Docling-based knowledge-base processing."""

import pytest

pytest.importorskip("docling")

from api.services.document_processing import DocumentProcessingError, process_document

MARKDOWN = """# Spice Garden

## Timings
We are open from 12 PM to 11 PM, all seven days.

## Booking policy
Tables for more than 8 guests need 24 hours notice.
A deposit of 500 rupees is required for weekend bookings.
"""


def _write(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return str(path)


@pytest.mark.asyncio
async def test_markdown_is_chunked_with_heading_context(tmp_path):
    result = await process_document(
        file_path=_write(tmp_path, "faq.md", MARKDOWN),
        filename="faq.md",
        retrieval_mode="chunked",
        max_tokens=64,
    )
    assert result["mode"] == "chunked"
    chunks = result["chunks"]
    assert chunks, result
    assert [c["chunk_index"] for c in chunks] == sorted(
        c["chunk_index"] for c in chunks
    )
    policy = next(c for c in chunks if "deposit" in c["chunk_text"])
    assert "Booking policy" in policy["contextualized_text"]
    assert "Booking policy" in policy["chunk_metadata"]["headings"]
    assert all(0 < c["token_count"] <= 64 for c in chunks)
    assert result["docling_metadata"]["processor"] == "docling"


@pytest.mark.asyncio
async def test_txt_full_document_returns_text(tmp_path):
    result = await process_document(
        file_path=_write(tmp_path, "notes.txt", "Open 12 PM to 11 PM daily."),
        filename="notes.txt",
        retrieval_mode="full_document",
    )
    assert result["mode"] == "full_document"
    assert "12 PM to 11 PM" in result["full_text"]
    assert result["chunks"] == []


@pytest.mark.asyncio
async def test_json_is_accepted(tmp_path):
    result = await process_document(
        file_path=_write(
            tmp_path, "menu.json", '{"dish": "Paneer Tikka", "price": 320}'
        ),
        filename="menu.json",
        retrieval_mode="full_document",
    )
    assert "Paneer Tikka" in result["full_text"]


@pytest.mark.asyncio
async def test_legacy_doc_gets_a_clear_error(tmp_path):
    with pytest.raises(DocumentProcessingError, match=r"\.docx"):
        await process_document(
            file_path=_write(tmp_path, "old.doc", "x"),
            filename="old.doc",
        )


@pytest.mark.asyncio
async def test_empty_text_file_is_rejected(tmp_path):
    with pytest.raises(DocumentProcessingError, match="empty"):
        await process_document(
            file_path=_write(tmp_path, "empty.txt", "   "),
            filename="empty.txt",
        )
