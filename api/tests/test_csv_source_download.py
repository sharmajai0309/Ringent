"""Downloading a campaign CSV: bounded by explicit timeouts and never exposes the signed URL."""

from unittest.mock import AsyncMock

import httpx
import pytest
from loguru import logger

from api.services.campaign.sources import csv as csv_module
from api.services.campaign.sources.csv import CSVSyncService

SIGNED = "https://storage.example/bucket/campaigns/7/list.csv?X-Signature=SIGNATURE-SENTINEL&X-Expires=1"


def service(monkeypatch, handler):
    monkeypatch.setattr(
        csv_module, "storage_key_belongs_to_org", lambda key, kind, org: True
    )
    monkeypatch.setattr(
        csv_module.storage_fs, "aget_signed_url", AsyncMock(return_value=SIGNED)
    )
    real = httpx.AsyncClient
    seen = {}

    def factory(*args, **kwargs):
        seen["timeout"] = kwargs.get("timeout")
        return real(
            transport=httpx.MockTransport(handler), **{k: v for k, v in kwargs.items()}
        )

    monkeypatch.setattr(csv_module.httpx, "AsyncClient", factory)
    return CSVSyncService(), seen


@pytest.mark.asyncio
async def test_a_download_has_explicit_bounded_timeouts(monkeypatch):
    svc, seen = service(
        monkeypatch,
        lambda request: httpx.Response(200, text="phone_number\n+15551230001\n"),
    )
    rows = await svc._fetch_csv_data("campaigns/7/list.csv", 7)
    assert rows[0] == ["phone_number"]
    timeout = seen["timeout"]
    assert isinstance(timeout, httpx.Timeout)
    assert all(
        value is not None and 0 < value <= 120
        for value in (timeout.connect, timeout.read, timeout.write, timeout.pool)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "handler,expected",
    [
        (lambda request: httpx.Response(403), "HTTP 403"),
        (lambda request: httpx.Response(500), "HTTP 500"),
        (
            lambda request: (_ for _ in ()).throw(
                httpx.ConnectTimeout("boom", request=request)
            ),
            "ConnectTimeout",
        ),
        (
            lambda request: (_ for _ in ()).throw(
                httpx.ReadError("boom", request=request)
            ),
            "ReadError",
        ),
    ],
)
async def test_a_failure_says_what_kind_and_never_shows_the_signed_url(
    monkeypatch, handler, expected
):
    svc, _ = service(monkeypatch, handler)
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        with pytest.raises(ValueError) as error:
            await svc._fetch_csv_data("campaigns/7/list.csv", 7)
    finally:
        logger.remove(sink)
    # httpx's own request line is silenced in production by setup_logging (see its test);
    # this checks what this code logs and raises.
    ours = "".join(
        str(line)
        for line in lines
        if not line.record["message"].startswith("HTTP Request:")
    )
    shown = str(error.value) + ours
    assert expected in str(error.value)
    assert "SIGNATURE-SENTINEL" not in shown and "X-Signature" not in shown
    assert "Failed to download CSV file from storage" in str(
        error.value
    )  # message prefix kept


@pytest.mark.asyncio
async def test_another_organizations_file_is_not_fetched(monkeypatch):
    svc, _ = service(monkeypatch, lambda request: httpx.Response(200, text="x"))
    monkeypatch.setattr(
        csv_module, "storage_key_belongs_to_org", lambda key, kind, org: False
    )
    with pytest.raises(ValueError, match="not found"):
        await svc._fetch_csv_data("campaigns/8/list.csv", 7)
