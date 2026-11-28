"""Cloudonix inbound webhooks are authenticated by X-CX-APIKey, and a bad key is refused.

``verify_inbound_signature`` used to log a mismatch and then return True. Cloudonix documents
X-CX-APIKey as sent with the voice-application request, so the stored bearer token is compared
in constant time and anything else fails closed.
"""

import pytest
from loguru import logger

from api.services.telephony.providers.cloudonix.provider import CloudonixProvider

KEY = "stored-bearer-key-SENTINEL-1234567890"


def provider(token=KEY):
    return CloudonixProvider(
        {
            "bearer_token": token,
            "domain_id": "friendly.cloudonix.net",
            "from_numbers": ["+15551230001"],
        }
    )


@pytest.mark.asyncio
async def test_the_right_key_is_accepted():
    assert await provider().verify_inbound_signature("", {}, {"x-cx-apikey": KEY})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"x-cx-apikey": ""},
        {"x-cx-apikey": "wrong-key"},
        {"x-cx-apikey": KEY + "x"},
        {"x-cx-apikey": KEY[:-1]},
        {"x-cx-apikey": KEY.upper()},
        {"x-other": KEY},
    ],
)
async def test_a_missing_or_wrong_key_is_refused(headers):
    assert not await provider().verify_inbound_signature("", {}, headers)


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, ""])
async def test_a_configuration_without_a_key_refuses_everything(stored):
    assert not await provider(stored).verify_inbound_signature(
        "", {}, {"x-cx-apikey": "anything"}
    )


@pytest.mark.asyncio
async def test_no_key_or_tail_of_a_key_is_logged():
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        await provider().verify_inbound_signature(
            "", {}, {"x-cx-apikey": "SENT-KEY-SENTINEL-9876543210"}
        )
        await provider().verify_inbound_signature("", {}, {"x-cx-apikey": KEY})
    finally:
        logger.remove(sink)
    text = "".join(str(line) for line in lines)
    for secret in (KEY, KEY[-8:], "SENT-KEY-SENTINEL", "3210"):
        assert secret not in text
    assert "validation failed" in text  # still diagnosable
