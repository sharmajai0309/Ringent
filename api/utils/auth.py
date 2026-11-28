import hashlib
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from api.constants import OSS_JWT_EXPIRY_HOURS, OSS_JWT_SECRET

_PLACEHOLDER_SECRETS = {
    "change-me-in-production",
    "change-me-to-a-long-random-secret",
}


def require_strong_session_secret(
    deployment_mode: str, environment: str, secret: str
) -> None:
    """Refuse to start a reachable deployment that signs sessions guessably.

    Anyone who knows the secret can mint a session for any user, and the
    default is public. Only a local OSS run may keep it.
    """
    if deployment_mode.lower() == "oss" and environment.lower() != "production":
        return
    if len(secret) < 32 or secret in _PLACEHOLDER_SECRETS:
        raise RuntimeError(
            "OSS_JWT_SECRET must be a random secret of at least 32 characters "
            "outside local OSS development (e.g. openssl rand -hex 32)"
        )


PURPOSE_VERIFY_EMAIL = "verify_email"
PURPOSE_RESET_PASSWORD = "reset_password"
PURPOSE_MFA = "mfa_challenge"

VERIFY_EMAIL_TTL = timedelta(days=3)
RESET_PASSWORD_TTL = timedelta(hours=1)
MFA_CHALLENGE_TTL = timedelta(minutes=5)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


# bcrypt only reads the first 72 bytes and bcrypt 5 rejects longer input;
# schemas cap new passwords at this length.
MAX_PASSWORD_BYTES = 72


def verify_password(password: str, password_hash: str) -> bool:
    encoded = password.encode("utf-8")
    if len(encoded) > MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
    except ValueError:
        return False


def password_fingerprint(password_hash: str | None) -> str:
    """Short digest of the stored hash. Tokens carry it, so changing the
    password invalidates every session and reset link issued before."""
    return hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()[:16]


def create_jwt_token(
    user_id: int,
    email: str,
    password_hash: str | None = None,
    session_version: int = 0,
) -> str:
    payload = {
        "sub": str(user_id),
        "email": email,
        "pwh": password_fingerprint(password_hash),
        # "Sign out everywhere" bumps the user's version and ends older tokens.
        "sv": int(session_version or 0),
        "exp": datetime.now(UTC) + timedelta(hours=OSS_JWT_EXPIRY_HOURS),
        "iat": datetime.now(UTC),
    }
    return jwt.encode(payload, OSS_JWT_SECRET, algorithm="HS256")


def decode_jwt_token(token: str) -> dict:
    return jwt.decode(token, OSS_JWT_SECRET, algorithms=["HS256"])


def _purpose_key(purpose: str) -> str:
    # A separate key per purpose: an emailed link can never be used as a
    # session token, or as a link of another kind.
    return f"{OSS_JWT_SECRET}:{purpose}"


def create_purpose_token(purpose: str, ttl: timedelta, **claims) -> str:
    now = datetime.now(UTC)
    payload = {**claims, "purpose": purpose, "iat": now, "exp": now + ttl}
    return jwt.encode(payload, _purpose_key(purpose), algorithm="HS256")


def decode_purpose_token(purpose: str, token: str) -> dict | None:
    """Claims of a valid, unexpired token for ``purpose``; None otherwise."""
    try:
        payload = jwt.decode(token, _purpose_key(purpose), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return payload if payload.get("purpose") == purpose else None
