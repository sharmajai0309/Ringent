import logging
import os
import re
import sys

import loguru
from pipecat.utils.run_context import run_id_var

from api.constants import (
    ENVIRONMENT,
    LOG_COMPRESSION,
    LOG_FILE_PATH,
    LOG_LEVEL,
    LOG_RETENTION,
    LOG_ROTATION_SIZE,
    SERIALIZE_LOG_OUTPUT,
)
from api.enums import Environment
from api.utils.worker import get_worker_id, is_worker_process

# Track if logging has been initialized
_logging_initialized = False

# WebSocket auth has no header to carry a bearer token (browsers reject custom
# WS handshake headers), so the signaling token travels in the URL query
# string instead -- which uvicorn's own access/protocol logger then writes
# straight into the log file. Redact it there rather than move the token:
# moving auth would need a client/server compatibility change of its own.
# Credentials that travel in a URL's query string: our own token/api_key, and the
# signature, credential and token parameters of presigned storage URLs (AWS, GCS, Azure)
# and common webhook secrets. A match keeps the parameter name and hides the value.
_QUERY_SECRET_PATTERN = re.compile(
    r"(?i)(?<![A-Za-z0-9])("
    r"(?:x-(?:amz|goog)-)?(?:signature|credential|security-token)"
    r"|access_token|token|api_key|apikey|sig|secret|password"
    r")=[^&\"\s]+"
)


# The telephony media socket carries its token as the last path segment
# (/api/v1/telephony/ws/<workflow>/<org>/<run>/<token>); uvicorn's access log
# writes the request path. Same pattern as ws_auth.redact_token, kept here so the
# logging setup does not import the telephony package.
_WS_PATH_TOKEN_PATTERN = re.compile(
    r"(/api/v1/telephony/ws/[0-9]+/[0-9]+/[0-9]+/)[^\s\"'&<>?/]+"
)


# Phone numbers: any +country-code number (also form-encoded as %2B), and bare
# digits right after a key that names a phone number (``to=``, ``"from": "``).
# Both keep only the last two digits, and a +number its first two as well, so
# "same caller twice" is still visible without storing who they are. Plain ids,
# timestamps and durations carry no such key or "+" and are left alone.
_PHONE_PLUS_PATTERN = re.compile(r"(?<![\w+])(?:\+|%2[Bb])\d[\d \-]{6,16}\d")
_PHONE_KEYED_PATTERN = re.compile(
    r"(?i)\b((?:to|from|caller|called|phone|phone_number|number|to_number|"
    r"from_number|msisdn|address)\b\W{1,4})(\d[\d \-]{7,15}\d)"
)


def _mask_digits(text: str, keep_head: int) -> str:
    digits = [i for i, c in enumerate(text) if c.isdigit()]
    chars = list(text)
    for i in digits[keep_head:-2]:
        chars[i] = "*"
    return "".join(chars)


def _mask_plus_number(text: str) -> str:
    prefix = 3 if text[0] == "%" else 1  # "%2B" is a form-encoded "+"
    return text[:prefix] + _mask_digits(text[prefix:], 2)


def mask_phone_numbers(message: str) -> str:
    message = _PHONE_PLUS_PATTERN.sub(lambda m: _mask_plus_number(m.group(0)), message)
    return _PHONE_KEYED_PATTERN.sub(
        lambda m: m.group(1) + _mask_digits(m.group(2), 0), message
    )


def _redact_query_secrets(message: str) -> str:
    message = _WS_PATH_TOKEN_PATTERN.sub(r"\1[REDACTED]", message)
    return _QUERY_SECRET_PATTERN.sub(r"\1=***", message)


_FALLBACK_ERROR_CLASSIFICATION = {
    "error_owner": "operator",
    "error_type": "system_error",
    "error_source": "platform",
    "error_code": "unclassified-error",
}


class InterceptHandler(logging.Handler):
    """
    Intercept standard library logging calls and redirect them to loguru.
    This allows us to capture uvicorn and other library logs through loguru.
    """

    def emit(self, record):
        # Get corresponding Loguru level if it exists
        try:
            level = loguru.logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        # Use the original record's information instead of trying to find the caller
        # This preserves the logger name (e.g., "uvicorn.access") in the logs
        message = _redact_query_secrets(record.getMessage())
        loguru.logger.patch(lambda r: r.update(name=record.name)).opt(
            exception=record.exc_info
        ).log(level, message)


def enrich_log_record(record):
    """Inject run context and conservatively classify every ERROR record."""

    extra = record["extra"]
    extra["run_id"] = run_id_var.get()
    if message := record.get("message"):
        record["message"] = mask_phone_numbers(message)

    if record["level"].no < logging.ERROR:
        return

    required_fields = _FALLBACK_ERROR_CLASSIFICATION.keys()
    has_explicit_classification = all(extra.get(field) for field in required_fields)
    if has_explicit_classification:
        extra["classified"] = True
        extra.setdefault("classification_mode", "explicit")
        return

    # An incomplete classification is not safe enough for customer routing. Assign
    # the whole record to the operator so no partial user attribution leaks through.
    extra.update(_FALLBACK_ERROR_CLASSIFICATION)
    extra["classified"] = True
    extra["classification_mode"] = "fallback"


def quiet_http_client_loggers() -> None:
    """Stop httpx and httpcore logging every request at INFO.

    httpx writes "HTTP Request: <method> <full url>" for every call. Those URLs carry
    presigned-storage signatures and user-configured webhook secrets in their query
    strings, which no pattern can fully enumerate. Warnings and errors still log.
    """
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def setup_logging():
    """Set up logging for the main application"""
    global _logging_initialized

    # Return early if already initialized
    if _logging_initialized:
        return

    log_level = LOG_LEVEL

    # Don't setup logging in test environment
    if ENVIRONMENT == Environment.TEST.value:
        return

    # Remove default loguru handler
    try:
        loguru.logger.remove(0)
    except ValueError:
        # Handler might already be removed
        pass

    # Configure the shared core so ALL logger references (including ones imported
    # before this runs) get the same run and ownership metadata.
    loguru.logger.configure(
        extra={"run_id": None},
        patcher=enrich_log_record,
    )
    patched = loguru.logger

    log_format = "{time:YYYY-MM-DD HH:mm:ss.SSS} | <level>{level}</level> | [run_id={extra[run_id]}] | {file.name}:{line} | {message}"

    # Add handler - either file or console
    if LOG_FILE_PATH:
        # Determine the actual log file path
        actual_log_path = LOG_FILE_PATH

        # If we're in a worker process, append worker ID to the filename
        if is_worker_process():
            worker_id = get_worker_id()
            # Split the path to insert worker ID before extension
            base_path, ext = os.path.splitext(LOG_FILE_PATH)
            actual_log_path = f"{base_path}-worker-{worker_id}{ext}"

        patched.add(
            actual_log_path,
            format=log_format,
            level=log_level,
            serialize=SERIALIZE_LOG_OUTPUT,  # Use JSON serialization for structured logs
            enqueue=True,  # Thread-safe writing
            backtrace=True,  # Include full traceback in exceptions
            diagnose=False,  # Don't include local variables in traceback for security
            rotation=LOG_ROTATION_SIZE,  # Rotate when file reaches size limit
            retention=LOG_RETENTION,  # Keep old logs for this duration
            compression=LOG_COMPRESSION,  # Compress rotated logs
        )
    else:
        # Console handler - the container path. `serialize` has to be honoured
        # here too and not only on the file sink above: under an orchestrator
        # stdout IS the log transport, so a plain-text line reaches the log
        # backend as one opaque string with no level, run_id, or error
        # classification to query on. Colour and JSON are mutually exclusive:
        # loguru still renders `format` into the serialized record's `text`
        # field, so leaving colorize on embeds ANSI escapes in the JSON.
        #
        # diagnose=False for the same reason the file sink sets it - loguru
        # defaults it to True, which annotates every traceback frame with the
        # values of its local variables.
        patched.add(
            sys.stdout,
            format=log_format,
            level=log_level,
            serialize=SERIALIZE_LOG_OUTPUT,
            colorize=not SERIALIZE_LOG_OUTPUT,
            backtrace=True,
            diagnose=False,
        )

    loguru.logger = patched

    # Intercept standard library logging (uvicorn, etc.) and redirect to loguru
    # Set level to INFO to avoid debug logs from libraries
    logging.basicConfig(handlers=[InterceptHandler()], level=logging.INFO, force=True)

    # Specifically intercept uvicorn loggers with INFO level
    for logger_name in ["uvicorn", "uvicorn.error", "uvicorn.access"]:
        logging_logger = logging.getLogger(logger_name)
        logging_logger.handlers = [InterceptHandler()]
        logging_logger.setLevel(logging.INFO)
        logging_logger.propagate = False

    # MCP SDK logs a line per request lifecycle event; child loggers inherit.
    logging.getLogger("mcp").setLevel(logging.WARNING)

    quiet_http_client_loggers()

    _logging_initialized = True
