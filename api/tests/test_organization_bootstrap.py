import pytest

from api.services import organization_bootstrap as bootstrap


@pytest.mark.asyncio
async def test_bootstrap_is_local_and_always_complete(monkeypatch):
    """Bootstrapping provisions nothing externally and never touches the DB."""

    def fail(*_args, **_kwargs):
        raise AssertionError("bootstrap must not reach the database")

    monkeypatch.setattr(bootstrap, "db_client", fail, raising=False)

    assert await bootstrap.ensure_organization_bootstrapped(42, created_by="user")


def test_bootstrap_has_no_external_platform_dependency():
    source = open(bootstrap.__file__, encoding="utf-8").read()
    assert "mps" not in source.lower()
    assert "cloudonix" not in source.lower()
