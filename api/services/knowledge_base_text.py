"""Turn an uploaded file into knowledge-base text an agent can hold in its prompt.

A knowledge base is at most ``MAX_KB_CHARS`` characters: it goes to the model on
every turn, so a longer one costs time and money on every reply. A longer file
is shortened by the model and handed back for the owner to read, edit and save;
nothing is stored here. Numbers are what a shortening must not lose (prices,
hours, limits), so any that went missing are reported to the owner.
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
from dataclasses import dataclass, field

from loguru import logger
from pipecat.processors.aggregators.llm_context import LLMContext

from api.services.document_processing.processor import (
    DocumentProcessingError,
    process_document,
)
from api.services.knowledge_security.ingestion_guard import (
    IngestionRejected,
    scan_for_malware,
    validate_upload,
)

MAX_KB_CHARS = 12000
MIN_KB_CHARS = 1000
MAX_FILE_BYTES = 5 * 1024 * 1024
# Above this one model request cannot hold the file; the owner shortens it by hand.
MAX_CONDENSE_SOURCE_CHARS = 60000

_PLAIN_TEXT = {".txt", ".md", ".json", ".csv"}
_TIMEOUT_SECONDS = 120
_WORKER_TIMEOUT_SECONDS = 180

_SYSTEM = """You shorten a business's knowledge base for its phone agent. The agent answers callers only from your text.

Rewrite the text so it is at most {limit} characters. Aim for about {target}.

Keep, exactly as written:
- every price, fee, discount limit, number, date, time and duration
- every plan, service and name
- every rule, including what the agent must never say, invent or promise, and what is not provided
- booking and approval rules

Remove: repeated facts, examples of wording, worked examples that only repeat the rules, setup checklists, and long explanations. Prefer short lines and compact tables under short headings.

Write in the language of the text. Add nothing that is not in the text. Return only the shortened text, with no comment before or after it."""


_CONFLICT_SYSTEM = """You check a business's information for a phone agent before the owner saves it. Find facts that contradict each other, so the owner can say which is true.

Any kind of fact counts: opening hours, prices, fees, discounts and their limits, owner, contact and staff names, phone numbers, addresses, branches, services, offers, policies. Two lines of the same section can contradict each other too.

It is NOT a conflict when:
- the two lines are about different things: monthly and annual prices, morning and evening shifts, two branches each with its own hours, a list price and a discounted price
- one source has a fact the other does not mention
- the same fact is written in other words or another language
- a source called "Confirmed by the owner" settles the fact: never report a fact it answers

If it is unclear whether two lines really disagree, include it: the owner decides.

Return ONLY a JSON object, no markdown: {"conflicts": [{"topic": "2 to 5 words", "first": "source: what it says", "second": "source: what it says"}]}
Use the source names given in the text, and quote the values exactly. Return {"conflicts": []} when there are none. At most 10."""

# Above this one model request cannot hold everything.
_MAX_CHECK_CHARS = 60000


@dataclass
class FactCheck:
    # False when the check could not run; that never blocks a save.
    checked: bool
    conflicts: list[dict[str, str]] = field(default_factory=list)


async def check_conflicts(sources: dict[str, str], organization_id: int) -> FactCheck:
    """Facts that disagree inside or between ``sources`` (name -> text)."""
    filled = {name: text.strip() for name, text in sources.items() if text.strip()}
    if not filled:
        return FactCheck(checked=True)
    user = "\n\n".join(f"# SOURCE: {name}\n{text}" for name, text in filled.items())
    if len(user) > _MAX_CHECK_CHARS:
        return FactCheck(checked=False)

    from api.services.gen_ai.json_parser import parse_llm_json
    from api.services.workflow_generator.blueprint_ai import _builder_llm

    try:
        llm = await _builder_llm(organization_id)
        if llm is None:
            return FactCheck(checked=False)
        context = LLMContext()
        context.set_messages([{"role": "user", "content": user}])
        reply = await asyncio.wait_for(
            llm.run_inference(context, system_instruction=_CONFLICT_SYSTEM),
            timeout=_TIMEOUT_SECONDS,
        )
        data = parse_llm_json(reply or "")
        conflicts = [
            {
                "topic": str(c["topic"]),
                "first": str(c["first"]),
                "second": str(c["second"]),
            }
            for c in data["conflicts"][:10]
        ]
    except Exception as exc:
        logger.warning(f"Checking a business's facts for conflicts failed: {exc!r}")
        return FactCheck(checked=False)
    return FactCheck(checked=True, conflicts=conflicts)


@dataclass
class PreparedText:
    text: str
    original_chars: int
    condensed: bool = False
    # Numbers in the file that are not in the shortened text, for the owner to check.
    lost_numbers: list[str] = field(default_factory=list)
    note: str = ""


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def lost_numbers(source: str, result: str) -> list[str]:
    return sorted(_numbers(source) - _numbers(result), key=lambda n: (len(n), n))


def is_plain_text(filename: str) -> bool:
    return os.path.splitext(filename)[1].lower() in _PLAIN_TEXT


async def read_document_text(data: bytes, filename: str) -> str:
    """Convert a PDF, Word or other document with Docling. Heavy: the worker's job."""
    with tempfile.TemporaryDirectory(prefix="kb-prepare-") as folder:
        path = os.path.join(folder, os.path.basename(filename) or "document")
        with open(path, "wb") as fh:
            fh.write(data)
        result = await process_document(
            file_path=path, filename=filename, retrieval_mode="full_document"
        )
    return result["full_text"] or ""


async def extract_text(data: bytes, filename: str) -> str:
    """The file's text. Raises DocumentProcessingError with a message for the owner.

    Docling loads about 1 GB, so anything but plain text goes to the ARQ worker
    while this request waits for its answer.
    """
    # The same checks as an upload: type from the content, Office archive limits, optional scan.
    try:
        validate_upload(filename, data)
        await scan_for_malware(data)
    except IngestionRejected as rejected:
        raise DocumentProcessingError(rejected.message) from rejected
    if is_plain_text(filename):
        text = data.decode("utf-8", errors="replace")
    else:
        text = await _text_from_worker(data, filename)
    text = text.strip()
    if not text:
        raise DocumentProcessingError("No readable text was found in the file.")
    return text


async def _text_from_worker(data: bytes, filename: str) -> str:
    from api.tasks.arq import get_arq_redis
    from api.tasks.function_names import FunctionNames

    redis = await get_arq_redis()
    job = await redis.enqueue_job(FunctionNames.EXTRACT_KNOWLEDGE_TEXT, data, filename)
    try:
        outcome = await job.result(timeout=_WORKER_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as e:
        raise DocumentProcessingError(
            "Reading this file took too long. Try a smaller file, or a text file."
        ) from e
    if outcome.get("error"):
        raise DocumentProcessingError(outcome["error"])
    return outcome["text"]


async def _shorten(llm, text: str, limit: int) -> str:
    context = LLMContext()
    context.set_messages([{"role": "user", "content": text}])
    reply = await asyncio.wait_for(
        llm.run_inference(
            context,
            system_instruction=_SYSTEM.format(limit=limit, target=int(limit * 0.9)),
        ),
        timeout=_TIMEOUT_SECONDS,
    )
    return (reply or "").strip()


async def prepare_text(
    text: str, organization_id: int, limit: int = MAX_KB_CHARS
) -> PreparedText:
    """``text`` as it is when it fits, otherwise shortened to ``limit`` by the model.

    When shortening fails the original comes back with a note: the owner can
    still shorten it by hand, and nothing is ever cut silently.
    """
    original = len(text)
    if original <= limit:
        return PreparedText(text=text, original_chars=original)

    def by_hand(reason: str, best: str = text) -> PreparedText:
        return PreparedText(text=best, original_chars=original, note=reason)

    if original > MAX_CONDENSE_SOURCE_CHARS:
        return by_hand(
            f"This file is too long to shorten automatically (over "
            f"{MAX_CONDENSE_SOURCE_CHARS:,} characters). Please shorten it here."
        )

    from api.services.workflow_generator.blueprint_ai import _builder_llm

    try:
        llm = await _builder_llm(organization_id)
    except Exception:
        logger.exception("Could not set up the model that shortens a knowledge base")
        llm = None
    if llm is None:
        return by_hand("Automatic shortening is not available. Please shorten it here.")

    result = ""
    # The second try starts from the first result, which is closer to the limit.
    for source in (text, None):
        try:
            result = await _shorten(
                llm, source if source is not None else result, limit
            )
        except Exception as exc:
            logger.warning(f"Shortening a knowledge base failed: {exc}")
            return by_hand(
                "Automatic shortening failed just now. Try again, or shorten it here.",
                result or text,
            )
        if result and len(result) <= limit:
            return PreparedText(
                text=result,
                original_chars=original,
                condensed=True,
                lost_numbers=lost_numbers(text, result),
            )
        if not result:
            break
    return by_hand(
        "The automatic version is still too long. Please shorten it a little more.",
        result or text,
    )
