"""Transcribe a pre-recorded audio file with the organization's own STT provider.

Used for recordings uploaded in the UI. Each supported provider's batch
("pre-recorded") REST API is called directly with the organization's key.
If the organization's STT provider has no batch API here, Whisper on the
organization's OpenAI or Groq LLM key is used instead.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from loguru import logger

from api.services.configuration.ai_model_configuration import (
    get_resolved_ai_model_configuration,
)

_TIMEOUT = httpx.Timeout(120.0)

_WHISPER_ENDPOINTS = {
    "openai": ("https://api.openai.com/v1", "whisper-1"),
    "groq": ("https://api.groq.com/openai/v1", "whisper-large-v3-turbo"),
}


class TranscriptionUnavailableError(Exception):
    """No configured provider can transcribe pre-recorded audio."""


@dataclass
class _Audio:
    data: bytes
    filename: str
    content_type: str


def _base_language(language: str) -> str:
    return (language or "en").split("-")[0].lower()


async def _deepgram(
    audio: _Audio, api_key: str, model: str, language: str, base_url: str
) -> str:
    # Flux models are streaming-only; nova-3 is the batch equivalent.
    batch_model = model if model and not model.startswith("flux") else "nova-3"
    params = {"model": batch_model, "smart_format": "true", "punctuate": "true"}
    if language in ("multi", "auto"):
        params["language"] = "multi"
    elif language:
        params["language"] = language
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(
            f"{(base_url or 'https://api.deepgram.com').rstrip('/')}/v1/listen",
            params=params,
            content=audio.data,
            headers={
                "Authorization": f"Token {api_key}",
                "Content-Type": audio.content_type,
            },
        )
    response.raise_for_status()
    alternatives = (
        response.json()
        .get("results", {})
        .get("channels", [{}])[0]
        .get("alternatives", [{}])
    )
    return (alternatives[0] or {}).get("transcript", "")


async def _sarvam(audio: _Audio, api_key: str, language: str) -> str:
    language_code = language if "-" in (language or "") else "unknown"
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(
            "https://api.sarvam.ai/speech-to-text",
            headers={"api-subscription-key": api_key},
            files={"file": (audio.filename, audio.data, audio.content_type)},
            data={"language_code": language_code},
        )
    response.raise_for_status()
    return response.json().get("transcript", "")


async def _elevenlabs(audio: _Audio, api_key: str, language: str) -> str:
    data = {"model_id": "scribe_v1"}
    if language and language not in ("multi", "auto"):
        data["language_code"] = _base_language(language)
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(
            "https://api.elevenlabs.io/v1/speech-to-text",
            headers={"xi-api-key": api_key},
            files={"file": (audio.filename, audio.data, audio.content_type)},
            data=data,
        )
    response.raise_for_status()
    return response.json().get("text", "")


async def _whisper(
    audio: _Audio, api_key: str, base_url: str, model: str, language: str
) -> str:
    data = {"model": model, "response_format": "json"}
    if language and language not in ("multi", "auto"):
        data["language"] = _base_language(language)
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(
            f"{base_url.rstrip('/')}/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": (audio.filename, audio.data, audio.content_type)},
            data=data,
        )
    response.raise_for_status()
    return response.json().get("text", "")


async def transcribe_audio(
    *,
    organization_id: int,
    audio_data: bytes,
    filename: str,
    content_type: str,
    language: str,
) -> dict:
    """Return ``{"transcript": str, "provider": str}``."""
    audio = _Audio(audio_data, filename or "audio.wav", content_type or "audio/wav")
    config = (
        await get_resolved_ai_model_configuration(organization_id=organization_id)
    ).effective

    stt = config.stt
    if stt is not None and getattr(stt, "api_key", None):
        provider = str(getattr(stt.provider, "value", stt.provider))
        stt_language = language or getattr(stt, "language", "") or "en"
        try:
            if provider == "deepgram":
                text = await _deepgram(
                    audio,
                    stt.api_key,
                    getattr(stt, "model", ""),
                    stt_language,
                    getattr(stt, "base_url", ""),
                )
                return {"transcript": text, "provider": provider}
            if provider == "sarvam":
                return {
                    "transcript": await _sarvam(audio, stt.api_key, stt_language),
                    "provider": provider,
                }
            if provider == "elevenlabs":
                return {
                    "transcript": await _elevenlabs(audio, stt.api_key, stt_language),
                    "provider": provider,
                }
            if provider in _WHISPER_ENDPOINTS:
                base_url, model = _WHISPER_ENDPOINTS[provider]
                text = await _whisper(audio, stt.api_key, base_url, model, stt_language)
                return {"transcript": text, "provider": provider}
        except httpx.HTTPError as e:
            logger.warning(f"{provider} batch transcription failed: {e}")

    llm = config.llm
    if llm is not None and getattr(llm, "api_key", None):
        provider = str(getattr(llm.provider, "value", llm.provider))
        if provider in _WHISPER_ENDPOINTS:
            base_url, model = _WHISPER_ENDPOINTS[provider]
            text = await _whisper(audio, llm.api_key, base_url, model, language)
            return {"transcript": text, "provider": provider}

    raise TranscriptionUnavailableError(
        "Auto-transcription needs a Deepgram, Sarvam, ElevenLabs, OpenAI or Groq "
        "key in Models."
    )
