from unittest.mock import AsyncMock, patch

import pytest

from api.services import voices


@pytest.mark.asyncio
async def test_static_catalog_without_org_key():
    with patch.object(voices, "_org_tts_key", AsyncMock(return_value=None)):
        result = await voices.list_voices(provider="deepgram", organization_id=1)
    ids = [v["voice_id"] for v in result["voices"]]
    assert "aura-2-helena-en" in ids
    assert result["facets"]["genders"] == ["female", "male"]


@pytest.mark.asyncio
async def test_sarvam_catalog_follows_model():
    with patch.object(voices, "_org_tts_key", AsyncMock(return_value=None)):
        v3 = await voices.list_voices(
            provider="sarvam", organization_id=1, model="bulbul:v3"
        )
        v2 = await voices.list_voices(
            provider="sarvam", organization_id=1, model="bulbul:v2"
        )
    assert "priya" in [v["voice_id"] for v in v3["voices"]]
    assert "anushka" in [v["voice_id"] for v in v2["voices"]]


@pytest.mark.asyncio
async def test_live_catalog_used_when_key_present_and_falls_back_on_error():
    live = AsyncMock(return_value=[voices._voice("x1", "Live", gender="male")])
    with (
        patch.object(voices, "_org_tts_key", AsyncMock(return_value="key")),
        patch.dict(voices._LIVE, {"elevenlabs": live}),
    ):
        result = await voices.list_voices(provider="elevenlabs", organization_id=1)
    assert [v["voice_id"] for v in result["voices"]] == ["x1"]

    failing = AsyncMock(side_effect=voices.httpx.ConnectError("down"))
    with (
        patch.object(voices, "_org_tts_key", AsyncMock(return_value="key")),
        patch.dict(voices._LIVE, {"elevenlabs": failing}),
    ):
        result = await voices.list_voices(provider="elevenlabs", organization_id=1)
    assert "21m00Tcm4TlvDq8ikWAM" in [v["voice_id"] for v in result["voices"]]


@pytest.mark.asyncio
async def test_filters_apply_to_voices_but_not_facets():
    with patch.object(voices, "_org_tts_key", AsyncMock(return_value=None)):
        result = await voices.list_voices(
            provider="deepgram", organization_id=1, gender="male", q="zeu"
        )
    assert [v["voice_id"] for v in result["voices"]] == ["aura-2-zeus-en"]
    assert "female" in result["facets"]["genders"]


@pytest.mark.asyncio
async def test_unknown_catalog_returns_empty_list_for_manual_entry():
    with patch.object(voices, "_org_tts_key", AsyncMock(return_value=None)):
        result = await voices.list_voices(provider="rime", organization_id=1)
    assert result["voices"] == []
