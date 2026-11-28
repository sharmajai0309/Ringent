"""Two-factor authentication with authenticator apps (TOTP, RFC 6238).

Secrets are encrypted at rest with a key derived from DATA_ENCRYPTION_KEY, so a
database dump alone doesn't reveal them. Reads also accept the previous keys and
OSS_JWT_SECRET, the local fallback, so that setting or rotating the key locks nobody out. Recovery codes are stored as SHA-256 hashes and work once each.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

import nacl.exceptions
import nacl.secret
import nacl.utils

from api import constants

ISSUER = "Ringent"
DIGITS = 6
PERIOD = 30
# Accept the previous and next 30-second step for clock drift.
DRIFT_STEPS = 1
RECOVERY_CODE_COUNT = 10


def _box(material: str) -> nacl.secret.SecretBox:
    key = hashlib.sha256(f"ringent-mfa:{material}".encode()).digest()
    return nacl.secret.SecretBox(key)


def _current_material() -> str:
    return constants.DATA_ENCRYPTION_KEY or constants.OSS_JWT_SECRET


def _known_materials() -> list[str]:
    materials = [
        constants.DATA_ENCRYPTION_KEY,
        *constants.DATA_ENCRYPTION_KEYS_PREVIOUS,
        constants.OSS_JWT_SECRET,
    ]
    return list(dict.fromkeys(m for m in materials if m))


def encrypt_secret(secret: str) -> str:
    return base64.b64encode(_box(_current_material()).encrypt(secret.encode())).decode()


def decrypt_secret(token: str) -> str | None:
    try:
        raw = base64.b64decode(token)
    except (ValueError, TypeError):
        return None
    for material in _known_materials():
        try:
            return _box(material).decrypt(raw).decode()
        except nacl.exceptions.CryptoError:
            continue
    return None


def is_under_current_key(token: str) -> bool:
    try:
        _box(_current_material()).decrypt(base64.b64decode(token))
    except (nacl.exceptions.CryptoError, ValueError, TypeError):
        return False
    return True


def new_secret() -> str:
    """A 160-bit base32 secret, as authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def otpauth_uri(secret: str, account: str) -> str:
    label = quote(f"{ISSUER}:{account}")
    query = urlencode(
        {"secret": secret, "issuer": ISSUER, "digits": DIGITS, "period": PERIOD}
    )
    return f"otpauth://totp/{label}?{query}"


def _hotp(secret: str, counter: int) -> str:
    padded = secret + "=" * (-len(secret) % 8)
    key = base64.b32decode(padded.upper())
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code % 10**DIGITS).zfill(DIGITS)


def totp(secret: str, at: float | None = None) -> str:
    return _hotp(secret, int((at if at is not None else time.time()) // PERIOD))


def matching_step(secret: str, code: str, at: float | None = None) -> int | None:
    """The time step ``code`` is valid for (within drift), or None."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS:
        return None
    now_step = int((at if at is not None else time.time()) // PERIOD)
    for step in range(now_step - DRIFT_STEPS, now_step + DRIFT_STEPS + 1):
        if hmac.compare_digest(_hotp(secret, step), code):
            return step
    return None


def _normalize_recovery(code: str) -> str:
    return "".join(ch for ch in code.lower() if ch.isalnum())


def hash_recovery_code(code: str) -> str:
    return hashlib.sha256(_normalize_recovery(code).encode()).hexdigest()


def new_recovery_codes() -> tuple[list[str], list[str]]:
    """(codes to show once, hashes to store)."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = secrets.token_hex(5)
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes, [hash_recovery_code(c) for c in codes]


def use_recovery_code(code: str, hashes: list[str] | None) -> list[str] | None:
    """The remaining hashes if ``code`` is one of them, else None."""
    wanted = hash_recovery_code(code)
    remaining = list(hashes or [])
    for stored in remaining:
        if hmac.compare_digest(stored, wanted):
            remaining.remove(stored)
            return remaining
    return None
