"""Capability-token authentication for the telephony media WebSocket.

The media socket ``/api/v1/telephony/ws/{workflow_id}/{organization_id}/{workflow_run_id}``
is dialed back by the carrier/connector, so its URL is caller-visible and the id
triple alone is a *guessable bearer capability* (run ids are sequential): anyone who
supplies a valid triple could open the socket and drive the run.

When ``TELEPHONY_WS_TOKEN_SECRET`` is configured the URL is minted with a token, a
trailing path segment for carriers and ``?token=`` for ARI (see
:func:`build_media_ws_url`), that the handler verifies *first*, before any database
access, state change or pipeline work. A token is ``<expiry>.<hmac>``: an HMAC-SHA256
over the workflow, organization and run ids plus the expiry, so it is bound to one
run, cannot be edited, and stops working after ``TELEPHONY_WS_TOKEN_TTL_SECONDS``
(default 300). It is checked once, at connect.

Replay: a valid token can open the socket exactly once. The handler's atomic
``initialized -> running`` claim (``claim_initialized_workflow_run``, one UPDATE
statement) is the one-shot redemption, so concurrent connections across workers
produce one winner. The expiry bounds how long an unused token (a call that never
connected) stays usable.

Exposure: the path form puts the token in the request line, so proxies and uvicorn
would log it. :func:`redact_token` and the stdlib log intercept mask it, and the
nginx configs shipped here log a redacted request. A leaked token is single-use and
short-lived.

Deployments: with no secret the URL is the legacy one and nothing is verified. That
is only allowed for a local OSS run; :func:`require_telephony_ws_auth` refuses to
start a reachable deployment (production, or ``DEPLOYMENT_MODE`` other than ``oss``)
without a strong secret and enforcement.

The same secret also backs the Telnyx call-events webhook token
(:func:`mint_events_token`): ``<expiry>.<hmac>`` over a distinct message prefix, so the
two are not interchangeable, with its own, much longer lifetime (it must outlast a call;
see ``EVENTS_TOKEN_TTL_SECONDS``). Rotating ``TELEPHONY_WS_TOKEN_SECRET`` invalidates
both surfaces at once.
"""

import hashlib
import hmac
import re
import time

from loguru import logger

from api import constants

_WS_PATH = "/api/v1/telephony/ws"

# Ids reach the mint from two shapes: ints from the DB (carrier providers,
# inbound routes) and decimal strings parsed out of Asterisk Stasis app args
# (the ARI path). Both render identically through the f-string in _canonical.
Id = int | str


def token_configured() -> bool:
    """True when a secret is set, i.e. the feature is enabled."""
    return bool(constants.TELEPHONY_WS_TOKEN_SECRET)


def enforcement_enabled() -> bool:
    """True when an invalid/missing token should reject the connection."""
    return bool(constants.TELEPHONY_WS_TOKEN_ENFORCE)


_WS_MSG_PREFIX = "ws1:"
_MAC_HEX = re.compile(r"[0-9a-f]{64}")
_EXPIRY_DIGITS = re.compile(r"[0-9]{1,12}")
# A token minted with a longer lifetime than any configurable one is not ours.
_MAX_LIFETIME_SECONDS = 3600 + 60


def _canonical(
    workflow_id: Id, organization_id: Id, workflow_run_id: Id, expires_at: int
) -> str:
    return f"{_WS_MSG_PREFIX}{workflow_id}:{organization_id}:{workflow_run_id}:{expires_at}"


def _mac(secret: str, message: str) -> str:
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def mint_ws_token(
    workflow_id: Id,
    organization_id: Id,
    workflow_run_id: Id,
    *,
    now: float | None = None,
) -> str | None:
    """Return ``<expiry>.<hmac>`` for this run, or ``None`` when no secret is set."""
    secret = constants.TELEPHONY_WS_TOKEN_SECRET
    if not secret:
        return None
    issued = int(time.time() if now is None else now)
    expires_at = issued + int(constants.TELEPHONY_WS_TOKEN_TTL_SECONDS)
    mac = _mac(
        secret, _canonical(workflow_id, organization_id, workflow_run_id, expires_at)
    )
    return f"{expires_at}.{mac}"


def verify_ws_token(
    workflow_id: Id,
    organization_id: Id,
    workflow_run_id: Id,
    token: str | None,
    *,
    now: float | None = None,
) -> bool:
    """True only for an unexpired token minted for exactly this run.

    Returns ``False`` when no secret is configured or no token was presented, so
    callers should gate on :func:`token_configured` before treating ``False`` as
    a rejection. ``token`` is attacker-controlled: anything malformed, over-long or
    not comparable is simply invalid, never an exception.
    """
    secret = constants.TELEPHONY_WS_TOKEN_SECRET
    if not secret or not token or len(token) > 100:
        return False
    expiry_text, dot, presented_mac = token.partition(".")
    if (
        not dot
        or not _EXPIRY_DIGITS.fullmatch(expiry_text)
        or not _MAC_HEX.fullmatch(presented_mac)
    ):
        return False
    expires_at = int(expiry_text)
    current = time.time() if now is None else now
    if expires_at < current or expires_at - current > _MAX_LIFETIME_SECONDS:
        return False
    expected = _mac(
        secret, _canonical(workflow_id, organization_id, workflow_run_id, expires_at)
    )
    try:
        return hmac.compare_digest(expected.encode(), presented_mac.encode())
    except (TypeError, UnicodeError):
        return False


# The events token is a different kind of credential from the media token. It is minted
# once, into the webhook URL given to Telnyx when a call is dialed or answered, and
# Telnyx sends EVERY later event for that call to that one URL: ringing, the call itself
# (at most MAX_CALL_DURATION_SECONDS = 1200 s), the late events that follow a hangup
# (recording saved), and any redelivery of those. So it cannot be single-use or last
# minutes. Two hours covers the longest call plus ringing with a wide margin for late
# events and retries, and is bounded: before, it never expired. Telnyx's own retry
# schedule is not documented consistently (one retry in some pages, several with backoff in
# others), so the margin is deliberately generous rather than derived from it.
#
# The token is only the first of two checks on that route: the request must also carry
# a valid Telnyx Ed25519 signature made within 300 s. A leaked URL alone therefore
# cannot inject an event; it can only make the server do that check.
EVENTS_TOKEN_TTL_SECONDS = 2 * 60 * 60
_EVENTS_MAX_LIFETIME_SECONDS = EVENTS_TOKEN_TTL_SECONDS + 60
_EVENTS_MSG_PREFIX = (
    "telnyx-events2:"  # "telnyx-events:" was the earlier, non-expiring form
)


def _events_message(workflow_run_id: Id, expires_at: int) -> bytes:
    return f"{_EVENTS_MSG_PREFIX}{workflow_run_id}:{expires_at}".encode()


def mint_events_token(workflow_run_id: Id, *, now: float | None = None) -> str | None:
    """Return ``<expiry>.<hmac>`` for the call-events webhook URL of one run.

    Bound to the run id and an expiry: the events route only knows the run id from
    its path, so the token must be verifiable from the request itself with zero
    database lookups on the reject path. Telnyx preserves query strings on webhook
    POSTs (verified live 2026-09-16; unlike media stream URLs, which it strips), so the
    token rides as ``?token=``. HMAC'd over a message prefix of its own, so it cannot
    be used as a media token or the other way round.

    Returns ``None`` when no secret is set, mirroring :func:`mint_ws_token`.
    """
    secret = constants.TELEPHONY_WS_TOKEN_SECRET
    if not secret:
        return None
    issued = time.time() if now is None else now
    expires_at = int(issued) + EVENTS_TOKEN_TTL_SECONDS
    mac = hmac.new(
        secret.encode(), _events_message(workflow_run_id, expires_at), hashlib.sha256
    ).hexdigest()
    return f"{expires_at}.{mac}"


def verify_events_token(
    workflow_run_id: Id, token: str | None, *, now: float | None = None
) -> bool:
    """True only for an unexpired events token minted for exactly this run.

    Returns ``False`` for anything else, including the earlier non-expiring form and
    when no secret is configured, so callers should gate on :func:`token_configured`
    before treating ``False`` as a rejection. Never raises.
    """
    secret = constants.TELEPHONY_WS_TOKEN_SECRET
    if not secret or not token or len(token) > 100:
        return False
    expiry_text, dot, presented_mac = token.partition(".")
    if (
        not dot
        or not _EXPIRY_DIGITS.fullmatch(expiry_text)
        or not _MAC_HEX.fullmatch(presented_mac)
    ):
        return False
    expires_at = int(expiry_text)
    current = time.time() if now is None else now
    if expires_at < current or expires_at - current > _EVENTS_MAX_LIFETIME_SECONDS:
        return False
    expected = hmac.new(
        secret.encode(), _events_message(workflow_run_id, expires_at), hashlib.sha256
    ).hexdigest()
    try:
        return hmac.compare_digest(expected.encode(), presented_mac.encode())
    except (TypeError, UnicodeError):
        return False


# A transfer callback token authorizes the callbacks of ONE transfer of ONE provider whose
# carrier offers no way to sign them (Cloudonix). The transfer lives in Redis for
# 5 minutes, and the destination is dialed within the tool's timeout, so ten minutes
# covers ringing, the conference and the late events that follow, and nothing outlives
# the transfer it belongs to. Not single-use: the carrier may repeat a callback, and the
# handler is idempotent. ``provider`` is part of the message, so a token minted for one
# provider's route is useless on another's, and the prefix keeps it apart from the
# media and events tokens.
TRANSFER_TOKEN_TTL_SECONDS = 10 * 60
_TRANSFER_MAX_LIFETIME_SECONDS = TRANSFER_TOKEN_TTL_SECONDS + 60
_TRANSFER_MSG_PREFIX = "transfer-callback1:"


def _transfer_mac(secret: str, provider: str, transfer_id: str, expires_at: int) -> str:
    message = f"{_TRANSFER_MSG_PREFIX}{provider}:{transfer_id}:{expires_at}"
    return _mac(secret, message)


def mint_transfer_callback_token(
    provider: str, transfer_id: str, *, now: float | None = None
) -> str | None:
    """Return ``<expiry>.<hmac>`` for one transfer's callbacks, or ``None`` with no secret."""
    secret = constants.TELEPHONY_WS_TOKEN_SECRET
    if not secret:
        return None
    expires_at = int(time.time() if now is None else now) + TRANSFER_TOKEN_TTL_SECONDS
    return f"{expires_at}.{_transfer_mac(secret, provider, transfer_id, expires_at)}"


def verify_transfer_callback_token(
    provider: str, transfer_id: str, token: str | None, *, now: float | None = None
) -> bool:
    """True only for an unexpired token minted for exactly this provider and transfer.

    ``token`` is attacker-controlled: anything malformed or over-long is simply
    invalid. Returns ``False`` when no secret is configured, so callers gate on
    :func:`token_configured` first. Never raises.
    """
    secret = constants.TELEPHONY_WS_TOKEN_SECRET
    if not secret or not token or len(token) > 100:
        return False
    expiry_text, dot, presented_mac = token.partition(".")
    if (
        not dot
        or not _EXPIRY_DIGITS.fullmatch(expiry_text)
        or not _MAC_HEX.fullmatch(presented_mac)
    ):
        return False
    expires_at = int(expiry_text)
    current = time.time() if now is None else now
    if expires_at < current or expires_at - current > _TRANSFER_MAX_LIFETIME_SECONDS:
        return False
    expected = _transfer_mac(secret, provider, transfer_id, expires_at)
    try:
        return hmac.compare_digest(expected.encode(), presented_mac.encode())
    except (TypeError, UnicodeError):
        return False


def build_media_ws_url(
    wss_base: str, workflow_id: Id, organization_id: Id, workflow_run_id: Id
) -> str:
    """Canonical media-WS URL, with the token as a trailing path segment.

    The token rides in the *path* rather than a query string because carriers do
    not reliably forward one. Twilio documents the restriction outright — "The
    ``url`` does not support query string parameters" — and drops everything
    after ``?`` when it dials back, so a ``?token=`` URL arrived unauthenticated
    and was rejected 4401 under enforcement. None of the other carriers promise
    query strings survive either; each documents its own channel for custom
    values instead (Plivo ``extraHeaders``, Twilio/Telnyx ``<Parameter>``,
    Vonage ``headers``). The path is the one transport common to all of them,
    and it keeps verification at connect time — the ``<Parameter>`` route would
    only deliver the token in the ``start`` frame, after the socket is accepted.

    Asterisk/ARI is the exception and still uses ``?token=``: it is our own
    client, so nothing strips it, and its URL is assembled from
    ``websocket_client.conf`` plus ``v()`` dial params rather than here — see
    ``ari_manager._create_external_media``. Both transports meet again in
    ``_handle_telephony_websocket``, which verifies whichever one arrives.

    With no secret configured this returns the exact legacy URL, so switching a
    provider over to this helper changes nothing until an operator opts in.

    The returned URL carries a short-lived, single-use capability. Never log it
    unredacted: pass it through :func:`redact_token`.
    """
    url = (
        f"{wss_base.rstrip('/')}{_WS_PATH}"
        f"/{workflow_id}/{organization_id}/{workflow_run_id}"
    )
    token = mint_ws_token(workflow_id, organization_id, workflow_run_id)
    if token:
        # Digits, one dot and hex by construction: no percent-encoding needed.
        url = f"{url}/{token}"
    return url


# Stops at whatever delimits the token in the surrounding document: whitespace,
# a quote (TwiML/CXML attribute), & (another query param) or < (element text).
_TOKEN_IN_TEXT = re.compile(r"(token=)[^\s\"'&<>]+")
# The path form: /api/v1/telephony/ws/<workflow>/<org>/<run>/<token>
_TOKEN_IN_PATH = re.compile(
    r"(/api/v1/telephony/ws/[0-9]+/[0-9]+/[0-9]+/)[^\s\"'&<>?/]+"
)


def redact_token(text: str) -> str:
    """Mask the media-socket token in *text*, in either form, so it is safe to log.

    Both ``?token=...`` (ARI) and the trailing path segment (carriers). The ids stay
    visible: they are not secret and help to find the run.
    """
    return _TOKEN_IN_PATH.sub(
        r"\1[REDACTED]", _TOKEN_IN_TEXT.sub(r"\1[REDACTED]", text)
    )


_PLACEHOLDER_FRAGMENTS = (
    "changeme",
    "change-me",
    "change_me",
    "placeholder",
    "example",
    "your-",
    "your_",
    "secret-here",
)


def _weak_secret(secret: str) -> bool:
    lowered = secret.lower()
    return (
        len(secret) < 32
        or len(set(secret)) < 8
        or any(fragment in lowered for fragment in _PLACEHOLDER_FRAGMENTS)
    )


def require_telephony_ws_auth(
    deployment_mode: str, environment: str, secret: str | None, enforce: bool
) -> None:
    """Refuse to start a reachable deployment whose media sockets are unauthenticated.

    Same rule as ``require_strong_session_secret``: only a local OSS run
    (``DEPLOYMENT_MODE=oss`` and not production) may leave the secret unset. The
    messages name the variables, never their values.
    """
    if deployment_mode.lower() == "oss" and environment.lower() != "production":
        return
    if not secret:
        raise RuntimeError(
            "TELEPHONY_WS_TOKEN_SECRET is not set. Outside local OSS development the "
            "telephony media WebSocket must be authenticated; set it to a random "
            "value of at least 32 characters (e.g. openssl rand -hex 32)."
        )
    if _weak_secret(secret):
        raise RuntimeError(
            "TELEPHONY_WS_TOKEN_SECRET is too weak or looks like a placeholder; use "
            "a random value of at least 32 characters (e.g. openssl rand -hex 32)."
        )
    if not enforce:
        raise RuntimeError(
            "TELEPHONY_WS_TOKEN_ENFORCE must not be false outside local OSS "
            "development: unauthenticated media connections would only be logged."
        )


def log_configuration_status() -> None:
    """Report the rollout state once at process start.

    Enforcement is gated on a secret being present (the handler only checks a
    token when :func:`token_configured`), so setting only the enforce flag is
    silently a no-op — neither minting nor rejecting. Say so loudly instead.

    Called from the ARI manager's entrypoint: it mints while the API verifies,
    so a secret present on one side but not the other is a configuration error
    that would otherwise only surface as dropped calls.
    """
    if not token_configured():
        logger.warning(
            "TELEPHONY_WS_TOKEN_SECRET is not set: telephony media WebSockets are "
            "UNAUTHENTICATED (the ids in the URL are all a caller needs). Fine for "
            "local development only. Set the secret on every process that mints or "
            "verifies (api, ari-manager)."
        )
        return

    if enforcement_enabled():
        logger.info(
            "Telephony media WebSocket: capability tokens enforced — connections "
            "without a valid token are rejected with 4401."
        )
    else:
        logger.warning(
            "Telephony media WebSocket: tokens are minted and verified but "
            "TELEPHONY_WS_TOKEN_ENFORCE is off, so invalid or missing tokens are only "
            "logged and the connection is still allowed. Development only."
        )
