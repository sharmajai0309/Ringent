"""TTS voice catalogs for the voice picker.

When the organization's configured TTS provider matches the requested one and
has a key, the provider's own voice-list API is queried live. Otherwise a
built-in catalog is returned so the picker still works before a key is saved.
The picker also accepts a manually typed voice id, so a catalog never has to
be exhaustive.
"""

from __future__ import annotations

from typing import Any

import httpx
from loguru import logger

from api.services.configuration.ai_model_configuration import (
    get_resolved_ai_model_configuration,
)
from api.services.configuration.options.sarvam import (
    SARVAM_V2_VOICES,
    SARVAM_V3_VOICES,
)

_TIMEOUT = httpx.Timeout(20.0)

# Aura-2 English voices: (name, gender, accent).
_DEEPGRAM_AURA2_EN = [
    ("thalia", "female", "American"),
    ("andromeda", "female", "American"),
    ("helena", "female", "American"),
    ("apollo", "male", "American"),
    ("arcas", "male", "American"),
    ("aries", "male", "American"),
    ("amalthea", "female", "Filipino"),
    ("asteria", "female", "American"),
    ("athena", "female", "American"),
    ("atlas", "male", "American"),
    ("aurora", "female", "American"),
    ("callista", "female", "American"),
    ("cora", "female", "American"),
    ("cordelia", "female", "American"),
    ("delia", "female", "American"),
    ("draco", "male", "British"),
    ("electra", "female", "American"),
    ("harmonia", "female", "American"),
    ("hera", "female", "American"),
    ("hermes", "male", "American"),
    ("hyperion", "male", "Australian"),
    ("iris", "female", "American"),
    ("janus", "female", "American"),
    ("juno", "female", "American"),
    ("jupiter", "male", "American"),
    ("luna", "female", "American"),
    ("mars", "male", "American"),
    ("minerva", "female", "American"),
    ("neptune", "male", "American"),
    ("odysseus", "male", "American"),
    ("ophelia", "female", "American"),
    ("orion", "male", "American"),
    ("orpheus", "male", "American"),
    ("pandora", "female", "British"),
    ("phoebe", "female", "American"),
    ("pluto", "male", "American"),
    ("saturn", "male", "American"),
    ("selene", "female", "American"),
    ("theia", "female", "Australian"),
    ("vesta", "female", "American"),
    ("zeus", "male", "American"),
]

# ElevenLabs default (premade) voices available on every account.
_ELEVENLABS_DEFAULT = [
    ("21m00Tcm4TlvDq8ikWAM", "Rachel", "female", "American"),
    ("EXAVITQu4vr4xnSDxMaL", "Sarah", "female", "American"),
    ("FGY2WhTYpPnrIDTdsKH5", "Laura", "female", "American"),
    ("XrExE9yKIg1WjnnlVkGX", "Matilda", "female", "American"),
    ("pFZP5JQG7iQjIQuC4Bku", "Lily", "female", "British"),
    ("Xb7hH8MSUJpSbSDYk0k2", "Alice", "female", "British"),
    ("cgSgspJ2msm6clMCkdW9", "Jessica", "female", "American"),
    ("JBFqnCBsd6RMkjVDRZzb", "George", "male", "British"),
    ("TX3LPaxmHKxFdv7VOQHJ", "Liam", "male", "American"),
    ("nPczCjzI2devNBz1zQrb", "Brian", "male", "American"),
    ("onwK4e9ZLuTAKqWW03F9", "Daniel", "male", "British"),
    ("pqHfZKP75CvOlQylNhV4", "Bill", "male", "American"),
    ("iP95p4xoKVk53GoZ742B", "Chris", "male", "American"),
    ("cjVigY5qzO86Huf0OWal", "Eric", "male", "American"),
]

_SARVAM_FEMALE = {
    "anushka",
    "manisha",
    "vidya",
    "arya",
    "ritu",
    "priya",
    "neha",
    "pooja",
    "simran",
    "kavya",
}


def _voice(
    voice_id: str,
    name: str,
    *,
    gender=None,
    accent=None,
    language=None,
    description=None,
    preview_url=None,
) -> dict[str, Any]:
    return {
        "voice_id": voice_id,
        "name": name,
        "gender": gender,
        "accent": accent,
        "language": language,
        "description": description,
        "preview_url": preview_url,
    }


def _facets(voices: list[dict]) -> dict[str, list[str]]:
    def distinct(key):
        return sorted({v[key] for v in voices if v.get(key)})

    return {
        "genders": distinct("gender"),
        "accents": distinct("accent"),
        "languages": distinct("language"),
    }


def _filter(voices: list[dict], q, gender, accent, language) -> list[dict]:
    def keep(v):
        if q and q.lower() not in f"{v['name']} {v['voice_id']}".lower():
            return False
        if gender and (v.get("gender") or "").lower() != gender.lower():
            return False
        if accent and (v.get("accent") or "").lower() != accent.lower():
            return False
        if (
            language
            and v.get("language")
            and not v["language"].lower().startswith(language.lower()[:2])
        ):
            return False
        return True

    return [v for v in voices if keep(v)]


async def _org_tts_key(organization_id: int | None, provider: str) -> str | None:
    if organization_id is None:
        return None
    config = (
        await get_resolved_ai_model_configuration(organization_id=organization_id)
    ).effective
    tts = config.tts
    if tts is None:
        return None
    if str(getattr(tts.provider, "value", tts.provider)) != provider:
        return None
    return getattr(tts, "api_key", None)


async def _elevenlabs_live(api_key: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get(
            "https://api.elevenlabs.io/v2/voices",
            params={"page_size": 100},
            headers={"xi-api-key": api_key},
        )
    response.raise_for_status()
    voices = []
    for v in response.json().get("voices", []):
        labels = v.get("labels") or {}
        voices.append(
            _voice(
                v["voice_id"],
                v.get("name") or v["voice_id"],
                gender=labels.get("gender"),
                accent=labels.get("accent"),
                language=labels.get("language"),
                description=v.get("description"),
                preview_url=v.get("preview_url"),
            )
        )
    return voices


async def _cartesia_live(api_key: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get(
            "https://api.cartesia.ai/voices",
            params={"limit": 100},
            headers={"X-API-Key": api_key, "Cartesia-Version": "2025-04-16"},
        )
    response.raise_for_status()
    body = response.json()
    items = body.get("data", body) if isinstance(body, dict) else body
    return [
        _voice(
            v["id"],
            v.get("name") or v["id"],
            gender=v.get("gender"),
            language=v.get("language"),
            description=v.get("description"),
        )
        for v in items or []
    ]


async def _deepgram_live(api_key: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get(
            "https://api.deepgram.com/v1/models",
            headers={"Authorization": f"Token {api_key}"},
        )
    response.raise_for_status()
    voices = []
    for model in response.json().get("tts", []):
        name = model.get("canonical_name") or model.get("name")
        if not name:
            continue
        meta = model.get("metadata") or {}
        tags = [t.lower() for t in meta.get("tags", [])]
        gender = (
            "female" if "feminine" in tags else "male" if "masculine" in tags else None
        )
        languages = model.get("languages") or []
        voices.append(
            _voice(
                name,
                (model.get("name") or name).title(),
                gender=gender,
                accent=meta.get("accent"),
                language=languages[0] if languages else None,
                preview_url=meta.get("sample"),
            )
        )
    return voices


def _deepgram_static() -> list[dict]:
    return [
        _voice(
            f"aura-2-{name}-en",
            name.title(),
            gender=gender,
            accent=accent,
            language="en",
        )
        for name, gender, accent in _DEEPGRAM_AURA2_EN
    ]


def _elevenlabs_static() -> list[dict]:
    return [
        _voice(vid, name, gender=gender, accent=accent, language="en")
        for vid, name, gender, accent in _ELEVENLABS_DEFAULT
    ]


def _sarvam_static(model: str | None) -> list[dict]:
    names = SARVAM_V2_VOICES if model == "bulbul:v2" else SARVAM_V3_VOICES
    return [
        _voice(
            name,
            name.title(),
            gender="female" if name in _SARVAM_FEMALE else "male",
            accent="Indian",
            language="hi-IN",
        )
        for name in names
    ]


_LIVE = {
    "elevenlabs": _elevenlabs_live,
    "cartesia": _cartesia_live,
    "deepgram": _deepgram_live,
}
_STATIC = {
    "elevenlabs": lambda model: _elevenlabs_static(),
    "deepgram": lambda model: _deepgram_static(),
    "sarvam": _sarvam_static,
}


async def list_voices(
    *,
    provider: str,
    organization_id: int | None,
    model: str | None = None,
    language: str | None = None,
    q: str | None = None,
    gender: str | None = None,
    accent: str | None = None,
) -> dict[str, Any]:
    """Return ``{"provider", "voices", "facets"}`` for the voice picker."""
    voices: list[dict] = []
    live = _LIVE.get(provider)
    if live is not None:
        api_key = await _org_tts_key(organization_id, provider)
        if api_key:
            try:
                voices = await live(api_key)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                logger.warning(f"Live voice list for {provider} failed: {e}")
    if not voices and provider in _STATIC:
        voices = _STATIC[provider](model)

    return {
        "provider": provider,
        "voices": _filter(voices, q, gender, accent, language),
        "facets": _facets(voices),
    }
