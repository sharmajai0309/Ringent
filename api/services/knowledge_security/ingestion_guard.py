"""What an uploaded knowledge file must pass before any parser touches it.

Untrusted bytes are checked in this order: allowlist by extension, then the real content
(magic bytes, never the client's MIME type), then archive limits for Office files, then an
optional malware scan. Parsing happens only after all of it passes. Nothing here executes or
opens the document's own content; it reads signatures and zip metadata only.

``flags`` are things that make a file worth a human look (a PDF that carries JavaScript, an
Office file with embedded objects). They do not reject the upload: they send it to review
(see ``injection_scan`` and the document's ``security_status``).
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import struct
import unicodedata
import zipfile
from dataclasses import dataclass, field

from loguru import logger

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".html",
    ".htm",
    ".md",
    ".txt",
    ".json",
    ".csv",
}
_OOXML = {".docx": "word/", ".pptx": "ppt/", ".xlsx": "xl/"}
_TEXT = {".html", ".htm", ".md", ".txt", ".json", ".csv"}

MAX_FILE_BYTES = int(os.getenv("KB_MAX_FILE_BYTES", str(5 * 1024 * 1024)))
# An Office file is a zip. These stop a small upload from unpacking into gigabytes.
MAX_ZIP_ENTRIES = int(os.getenv("KB_MAX_ZIP_ENTRIES", "2000"))
MAX_UNCOMPRESSED_BYTES = int(
    os.getenv("KB_MAX_UNCOMPRESSED_BYTES", str(100 * 1024 * 1024))
)
MAX_COMPRESSION_RATIO = int(os.getenv("KB_MAX_COMPRESSION_RATIO", "100"))
# Text a parser may hand back; a document that yields more is refused, not truncated.
MAX_EXTRACTED_CHARS = int(os.getenv("KB_MAX_EXTRACTED_CHARS", "2000000"))


class IngestionRejected(Exception):
    """The file is refused. ``message`` is safe to show the owner; ``code`` is for metrics."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass
class ValidatedFile:
    safe_name: str
    extension: str
    kind: str  # pdf | ooxml | text
    mime_type: str
    flags: list[str] = field(default_factory=list)


_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".html": "text/html",
    ".htm": "text/html",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".json": "application/json",
    ".csv": "text/csv",
}


def safe_filename(name: str, default: str = "document") -> str:
    """A name with no path, no control characters and a bounded length; the extension is kept."""
    name = unicodedata.normalize("NFKC", name or "")
    name = re.split(r"[\\/]", name)[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*\x00')
    name = re.sub(r"\s+", " ", name).strip(" .")
    stem, ext = os.path.splitext(name)
    ext = ext.lower()[:12]
    stem = stem[: max(1, 120 - len(ext))] or default
    return f"{stem}{ext}"


def check_extension(filename: str) -> str:
    ext = os.path.splitext(safe_filename(filename))[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestionRejected(
            "unsupported_type",
            "This file type is not supported. Use PDF, Word (.docx), PowerPoint (.pptx), "
            "Excel (.xlsx), HTML, Markdown, text, JSON or CSV.",
        )
    return ext


def _check_zip(data: bytes, ext: str, flags: list[str]) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise IngestionRejected(
            "malformed", "The file is damaged or is not a real Office document."
        )
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise IngestionRejected(
            "archive_too_many_entries", "The file contains too many parts."
        )
    total = 0
    for info in infos:
        name = info.filename
        if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/"):
            raise IngestionRejected("archive_path", "The file contains an unsafe path.")
        if info.flag_bits & 0x1:
            raise IngestionRejected(
                "encrypted", "Password-protected files cannot be read."
            )
        total += info.file_size
        if total > MAX_UNCOMPRESSED_BYTES:
            raise IngestionRejected(
                "archive_too_large", "The file would unpack to far more than allowed."
            )
        if (
            info.compress_size
            and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
            and info.file_size > 1_000_000
        ):
            raise IngestionRejected(
                "archive_ratio", "The file is compressed in a suspicious way."
            )
        lower = name.lower()
        if lower.endswith("vbaproject.bin"):
            raise IngestionRejected("macros", "Files with macros are not accepted.")
        if "/embeddings/" in lower or lower.endswith((".exe", ".dll", ".js", ".vbs")):
            flags.append("embedded_object")
    names = {i.filename for i in infos}
    if "[Content_Types].xml" not in names or not any(
        n.startswith(_OOXML[ext]) for n in names
    ):
        raise IngestionRejected(
            "type_mismatch", "The content does not match the file type."
        )


def _check_pdf(data: bytes, flags: list[str]) -> None:
    if b"%PDF-" not in data[:1024]:
        raise IngestionRejected(
            "type_mismatch", "The content does not match the file type."
        )
    if re.search(rb"/(JavaScript|JS|Launch|EmbeddedFile|OpenAction)\b", data):
        flags.append("pdf_active_content")
    if b"/Encrypt" in data[-2048:] or re.search(rb"/Encrypt\b", data[:4096]):
        raise IngestionRejected("encrypted", "Password-protected files cannot be read.")


def _check_text(data: bytes, ext: str) -> None:
    head = data[:65536]
    if head.startswith((b"PK\x03\x04", b"%PDF-", b"MZ", b"\x7fELF")):
        raise IngestionRejected(
            "type_mismatch", "The content does not match the file type."
        )
    for bom, codec in (
        (b"\xef\xbb\xbf", "utf-8-sig"),
        (b"\xff\xfe", "utf-16"),
        (b"\xfe\xff", "utf-16"),
    ):
        if head.startswith(bom):
            try:
                head.decode(codec, errors="strict")
                return
            except UnicodeDecodeError:
                break
    if b"\x00" in head:
        raise IngestionRejected("type_mismatch", "The content does not look like text.")
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as e:
        # A multi-byte character cut by the 64 KB window is fine; anything earlier is not.
        if e.start < len(head) - 4:
            raise IngestionRejected("encoding", "The text is not valid UTF-8.")


def validate_upload(filename: str, data: bytes) -> ValidatedFile:
    """Raises ``IngestionRejected``; otherwise the file may be handed to the parser."""
    safe = safe_filename(filename)
    ext = check_extension(filename)
    if not data:
        raise IngestionRejected("empty", "The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise IngestionRejected(
            "too_large",
            f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.",
        )
    flags: list[str] = []
    if ext == ".pdf":
        _check_pdf(data, flags)
        kind = "pdf"
    elif ext in _OOXML:
        if not data.startswith(b"PK\x03\x04"):
            raise IngestionRejected(
                "type_mismatch", "The content does not match the file type."
            )
        _check_zip(data, ext, flags)
        kind = "ooxml"
    else:
        _check_text(data, ext)
        kind = "text"
    return ValidatedFile(safe, ext, kind, _MIME[ext], flags)


def check_extracted_text(text: str) -> None:
    if len(text) > MAX_EXTRACTED_CHARS:
        raise IngestionRejected(
            "extracted_too_large", "The document contains far more text than allowed."
        )


# ---- malware scan (ClamAV clamd, optional) ---------------------------------------------------
CLAMAV_HOST = os.getenv("CLAMAV_HOST", "")
CLAMAV_PORT = int(os.getenv("CLAMAV_PORT", "3310"))
# True: no scanner answer means the upload is refused. False: it is allowed and logged.
CLAMAV_REQUIRED = os.getenv("CLAMAV_REQUIRED", "false").lower() == "true"
_SCAN_TIMEOUT = float(os.getenv("CLAMAV_TIMEOUT_SECONDS", "20"))


async def scan_for_malware(data: bytes) -> None:
    """Sends the bytes to clamd (INSTREAM). Off when ``CLAMAV_HOST`` is empty."""
    if not CLAMAV_HOST:
        if CLAMAV_REQUIRED:
            raise IngestionRejected(
                "scanner_unavailable",
                "Uploads are paused: the virus scanner is not set up.",
            )
        return
    try:
        async with asyncio.timeout(_SCAN_TIMEOUT):
            reader, writer = await asyncio.open_connection(CLAMAV_HOST, CLAMAV_PORT)
            try:
                writer.write(b"zINSTREAM\0")
                for i in range(0, len(data), 65536):
                    chunk = data[i : i + 65536]
                    writer.write(struct.pack("!I", len(chunk)) + chunk)
                writer.write(struct.pack("!I", 0))
                await writer.drain()
                reply = (
                    (await reader.read(4096)).decode(errors="replace").strip("\0\n ")
                )
            finally:
                writer.close()
    except Exception as e:
        logger.warning(f"Virus scan unavailable: {e!r}")
        if CLAMAV_REQUIRED:
            raise IngestionRejected(
                "scanner_unavailable",
                "The file could not be scanned, so it was not accepted. Try again later.",
            )
        return
    if reply.endswith("FOUND"):
        raise IngestionRejected(
            "malware", "The file was rejected by the virus scanner."
        )
    if not reply.endswith("OK"):
        logger.warning(f"Unexpected virus scanner reply: {reply[:80]!r}")
        if CLAMAV_REQUIRED:
            raise IngestionRejected(
                "scanner_unavailable",
                "The file could not be scanned, so it was not accepted.",
            )
