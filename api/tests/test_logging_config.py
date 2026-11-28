from types import SimpleNamespace

from pipecat.utils.run_context import run_id_var

from api.logging_config import enrich_log_record


def _record(level: int, extra: dict | None = None) -> dict:
    return {
        "level": SimpleNamespace(no=level),
        "extra": dict(extra or {}),
    }


def test_error_without_classification_gets_operator_fallback():
    token = run_id_var.set("2250")
    try:
        record = _record(40)
        enrich_log_record(record)
    finally:
        run_id_var.reset(token)

    assert record["extra"] == {
        "run_id": "2250",
        "error_owner": "operator",
        "error_type": "system_error",
        "error_source": "platform",
        "error_code": "unclassified-error",
        "classified": True,
        "classification_mode": "fallback",
    }


def test_explicit_error_classification_is_preserved():
    record = _record(
        40,
        {
            "error_owner": "user",
            "error_type": "config_error",
            "error_source": "stt",
            "error_code": "deepgram-401",
            "classified": False,
        },
    )

    enrich_log_record(record)

    assert record["extra"]["error_owner"] == "user"
    assert record["extra"]["error_type"] == "config_error"
    assert record["extra"]["error_source"] == "stt"
    assert record["extra"]["error_code"] == "deepgram-401"
    assert record["extra"]["classified"] is True
    assert record["extra"]["classification_mode"] == "explicit"


def test_partial_error_classification_falls_back_as_a_unit():
    record = _record(40, {"error_owner": "user", "error_type": "config_error"})

    enrich_log_record(record)

    assert record["extra"]["error_owner"] == "operator"
    assert record["extra"]["error_type"] == "system_error"
    assert record["extra"]["error_source"] == "platform"
    assert record["extra"]["error_code"] == "unclassified-error"
    assert record["extra"]["classification_mode"] == "fallback"


def test_warning_only_gets_run_context():
    record = _record(30)

    enrich_log_record(record)

    assert record["extra"] == {"run_id": None}


def test_redact_query_secrets_masks_token_and_api_key():
    from api.logging_config import _redact_query_secrets

    msg = '127.0.0.1:1 - "WebSocket /api/v1/ws/signaling/10/57?token=abc.def.ghi" [accepted]'
    assert _redact_query_secrets(msg) == (
        '127.0.0.1:1 - "WebSocket /api/v1/ws/signaling/10/57?token=***" [accepted]'
    )

    msg2 = "GET /api/v1/ws/public/signaling/xyz?api_key=sk-secret&foo=bar HTTP/1.1"
    assert _redact_query_secrets(msg2) == (
        "GET /api/v1/ws/public/signaling/xyz?api_key=***&foo=bar HTTP/1.1"
    )


def test_redact_query_secrets_leaves_unrelated_messages_unchanged():
    from api.logging_config import _redact_query_secrets

    msg = "Starting uvicorn worker on port 8000"
    assert _redact_query_secrets(msg) == msg


def test_redact_query_secrets_handles_both_params_together_and_case_variants():
    from api.logging_config import _redact_query_secrets

    # Both secrets on the same line, in either order, must both be masked.
    msg = "GET /x?token=AAA.BBB.CCC&api_key=sk-live-111&run=9 HTTP/1.1"
    redacted = _redact_query_secrets(msg)
    assert "AAA.BBB.CCC" not in redacted
    assert "sk-live-111" not in redacted
    assert redacted == "GET /x?token=***&api_key=***&run=9 HTTP/1.1"

    # Query param names are conventionally lowercase, but the match must not
    # depend on exact casing -- a header/param spelled differently upstream
    # (TOKEN=, Api_Key=) must not slip a real credential past the filter.
    for variant in ("TOKEN", "Token", "API_KEY", "Api_Key"):
        msg = f"GET /x?{variant}=super-secret-value HTTP/1.1"
        redacted = _redact_query_secrets(msg)
        assert "super-secret-value" not in redacted, f"{variant} was not redacted"


def test_intercept_handler_emit_redacts_token_before_it_reaches_loguru():
    """End-to-end: the real logging.Handler.emit() path, not just the regex helper.

    This is what actually sits between uvicorn's access logger and the log
    file (api/logging_config.py:setup_logging wires stdlib loggers, including
    uvicorn.access, through InterceptHandler). A regression here would leak
    the WebRTC signaling JWT into every call's log line.
    """
    import logging

    from loguru import logger as loguru_logger

    from api.logging_config import InterceptHandler

    captured: list[str] = []
    sink_id = loguru_logger.add(
        lambda message: captured.append(str(message)), level="INFO"
    )
    try:
        record = logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg='127.0.0.1:1 - "WebSocket /api/v1/ws/signaling/10/57?token=REAL.JWT.SECRET" [accepted]',
            args=(),
            exc_info=None,
        )
        InterceptHandler().emit(record)
    finally:
        loguru_logger.remove(sink_id)

    assert len(captured) == 1
    assert "REAL.JWT.SECRET" not in captured[0]
    assert "token=***" in captured[0]


# --- phone numbers never reach the log -----------------------------------------------

import os
import subprocess
import sys

import pytest

from api.logging_config import _redact_query_secrets, mask_phone_numbers


@pytest.mark.parametrize(
    "raw,masked",
    [
        ("to=+919876543210 from=+14155550123", "to=+91********10 from=+14*******23"),
        ("Called: '+91 98765 43210'", "Called: '+91 ***** ***10'"),
        (
            "From=%2B919876543210&To=%2B14155550199",
            "From=%2B91********10&To=%2B14*******99",
        ),
        ('"to_number": "09876543210"', '"to_number": "*********10"'),
        (
            "address='+911234567890' inbound_workflow_id=12",
            "address='+91********90' inbound_workflow_id=12",
        ),
        ("Call from +44 7911 123456 started", "Call from +44 **** ****56 started"),
    ],
)
def test_phone_numbers_keep_only_their_last_two_digits(raw, masked):
    assert mask_phone_numbers(raw) == masked


@pytest.mark.parametrize(
    "plain",
    [
        "run 123456789012 finished",
        "ts=1700000000.123 elapsed 1234567890 ms",
        "id=550e8400-e29b-41d4-a716-446655440000",
        "2026-10-24T21:05:49+05:30 started",
        "total=12345678901 items",
        "workflow_run_id=4728 org=6329",
        "price Rs 400 per minute",
    ],
)
def test_ids_timestamps_and_amounts_are_left_alone(plain):
    assert mask_phone_numbers(plain) == plain


def test_a_log_record_is_masked_whatever_its_level():
    for level in (20, 40):
        record = {
            "level": SimpleNamespace(no=level),
            "extra": {},
            "message": "caller +919876543210 reached run 77",
        }
        enrich_log_record(record)
        assert record["message"] == "caller +91********10 reached run 77"


def test_masking_does_not_undo_the_token_redaction():
    line = "GET /api/v1/telephony/ws/7/3/42/1800000300.abc123 to=+919876543210"
    out = mask_phone_numbers(_redact_query_secrets(line))
    assert "abc123" not in out and "9876543210" not in out


def test_the_log_level_defaults_to_info_so_debug_is_always_deliberate():
    base = {
        "PATH": os.environ.get("PATH", ""),
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db",
        "REDIS_URL": "redis://localhost:6379/0",
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
    }
    code = "from api import constants as c; print(c.LOG_LEVEL)"

    def level(**env):
        return subprocess.run(
            [sys.executable, "-c", code],
            env={**base, **env},
            capture_output=True,
            text=True,
            timeout=120,
        ).stdout.strip()

    assert level() == "INFO"
    assert level(LOG_LEVEL="debug") == "DEBUG"


# --- credentials in query strings --------------------------------------------------------------------------

import pytest  # noqa: E402

from api.logging_config import _redact_query_secrets  # noqa: E402


@pytest.mark.parametrize(
    "text,hidden",
    [
        ("GET /x?token=SECRETVALUE HTTP/1.1", "SECRETVALUE"),
        ("GET /x?a=1&api_key=SECRETVALUE", "SECRETVALUE"),
        ("https://s3/b/k?X-Amz-Signature=SECRETVALUE&X-Amz-Expires=300", "SECRETVALUE"),
        (
            "https://s3/b/k?X-Amz-Credential=AKIDSECRETVALUE%2F2026&x=1",
            "AKIDSECRETVALUE",
        ),
        ("https://s3/b/k?X-Amz-Security-Token=SECRETVALUE", "SECRETVALUE"),
        (
            "https://gcs/b/k?X-Goog-Signature=SECRETVALUE&X-Goog-Expires=9",
            "SECRETVALUE",
        ),
        ("https://blob/c/k?sv=2023&sig=SECRETVALUE&se=2026", "SECRETVALUE"),
        ("https://hook.example/h?secret=SECRETVALUE", "SECRETVALUE"),
        ("https://hook.example/h?password=SECRETVALUE", "SECRETVALUE"),
        ("https://x/y?access_token=SECRETVALUE", "SECRETVALUE"),
        ("https://x/y?apikey=SECRETVALUE", "SECRETVALUE"),
        ("https://x/y?TOKEN=SECRETVALUE", "SECRETVALUE"),
    ],
)
def test_credentials_in_a_query_string_are_hidden(text, hidden):
    redacted = _redact_query_secrets(text)
    assert hidden not in redacted
    assert "***" in redacted


@pytest.mark.parametrize(
    "text",
    [
        "GET /api/v1/health HTTP/1.1",
        "campaign_id=12&page=3",
        "https://x/y?expires=300&format=csv",
        "design=blue&assign=me",  # contain "sig"/"sign" but not as a parameter name
        "run 42 completed in 3.2s",
    ],
)
def test_ordinary_text_is_left_alone(text):
    assert _redact_query_secrets(text) == text


def test_parameter_names_stay_visible_for_diagnosis():
    redacted = _redact_query_secrets("?X-Amz-Signature=abc&X-Amz-Expires=300")
    assert "X-Amz-Signature=***" in redacted and "X-Amz-Expires=300" in redacted


def test_httpx_request_lines_are_not_logged_at_info():
    import logging

    from api.logging_config import quiet_http_client_loggers

    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    quiet_http_client_loggers()
    for name in ("httpx", "httpcore"):
        assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING


def test_setup_logging_applies_it():
    import inspect

    from api import logging_config

    assert "quiet_http_client_loggers()" in inspect.getsource(
        logging_config.setup_logging
    )
