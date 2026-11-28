"""A reachable deployment must not start with a guessable session secret."""

import pytest

from api.utils.auth import require_strong_session_secret

STRONG = "a" * 64


@pytest.mark.parametrize(
    "mode, environment, secret",
    [
        ("oss", "local", "change-me-in-production"),
        ("oss", "test", "short"),
        ("oss", "production", STRONG),
        ("saas", "production", STRONG),
        ("OSS", "LOCAL", "change-me-in-production"),
    ],
)
def test_allowed(mode, environment, secret):
    require_strong_session_secret(mode, environment, secret)


@pytest.mark.parametrize(
    "mode, environment, secret",
    [
        ("oss", "production", "change-me-in-production"),
        ("oss", "production", "short"),
        ("saas", "local", "change-me-to-a-long-random-secret"),
        ("saas", "production", "short"),
        ("OSS", "Production", "change-me-in-production"),
    ],
)
def test_refused(mode, environment, secret):
    with pytest.raises(RuntimeError):
        require_strong_session_secret(mode, environment, secret)
