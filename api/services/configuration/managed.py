"""Ringent-managed models: calls run on the platform's own provider keys.

An organization in managed mode stores only a few choices (LLM model, voice,
language, speed). The providers are fixed — Groq for the LLM, Deepgram for
transcription, Sarvam for the voice and, when configured, OpenAI for
knowledge-base embeddings — and their API keys come from the server
environment, never from the customer and never back out to them:

- ``mask_user_config`` blanks every secret of a managed configuration, and
- workflow model overrides on a managed configuration may only change the
  fields in ``MANAGED_OVERRIDABLE_FIELDS``, so an override can't point a
  platform key at another host (``base_url``) or read it back.

Managed calls are billed at ``BILLING_MANAGED_PRICE_PER_MINUTE_MINOR``.
"""

from __future__ import annotations

import os

from api.schemas.ai_model_configuration import (
    MANAGED_DEFAULT_LANGUAGE,
    MANAGED_DEFAULT_LLM_MODEL,
    MANAGED_DEFAULT_VOICE,
    EffectiveAIModelConfiguration,
    ManagedAIModelConfiguration,
)
from api.services.configuration.managed_llms import MANAGED_LLMS, ManagedLLM
from api.services.configuration.options.deepgram import DEEPGRAM_LANGUAGES
from api.services.configuration.options.sarvam import (
    SARVAM_LANGUAGES,
    SARVAM_V3_VOICES,
)
from api.services.configuration.registry import (
    DeepgramSTTConfiguration,
    GroqLLMService,
    OpenAILLMService,
    OpenRouterEmbeddingsConfiguration,
    OpenRouterLLMConfiguration,
    SarvamTTSConfiguration,
)

MANAGED_TTS_MODEL = "bulbul:v3"
MANAGED_STT_MODEL = "nova-3-general"
# Auto-detect; only for a language Deepgram has no code for. On short replies
# it can pick the wrong language (Hindi heard as Spanish).
MANAGED_STT_LANGUAGE = "multi"

# Fields a workflow override may change on a managed service. Anything else —
# above all api_key, base_url and endpoint — keeps the platform's value.
MANAGED_OVERRIDABLE_FIELDS = frozenset(
    {"provider", "model", "voice", "language", "speed", "temperature"}
)

MANAGED_UNAVAILABLE_MESSAGE = (
    "Ringent-managed models are not available on this server. "
    "Use your own API keys instead."
)


class ManagedModelsUnavailableError(ValueError):
    """The server has no platform keys, so managed models can't run."""


MANAGED_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def _key(name: str) -> str:
    return os.getenv(name, "").strip()


def _llm_key() -> str:
    return MANAGED_LLMS[MANAGED_DEFAULT_LLM_MODEL].api_key()


def _stt_key() -> str:
    return _key("MANAGED_DEEPGRAM_API_KEY")


def _tts_key() -> str:
    return _key("MANAGED_SARVAM_API_KEY")


def managed_models_available() -> bool:
    """True when the server has the keys managed calls need."""
    return bool(_llm_key() and _stt_key() and _tts_key())


def _stt_language(language: str) -> str:
    """Deepgram's code for the organization's language (``hi-IN`` -> ``hi``)."""
    for code in (language, language.split("-", 1)[0]):
        if code in DEEPGRAM_LANGUAGES:
            return code
    return MANAGED_STT_LANGUAGE


def _llm_configuration(model: str):
    """The LLM service configuration for a chosen managed model."""
    llm: ManagedLLM | None = MANAGED_LLMS.get(model)
    key = llm.api_key() if llm else ""
    if llm is None or not key:
        raise ManagedModelsUnavailableError(
            f"The model '{model}' is not available on this server. Pick another model."
        )
    if llm.provider == "groq":
        return GroqLLMService(api_key=key, model=model)
    if llm.provider == "openrouter":
        return OpenRouterLLMConfiguration(api_key=key, model=model)
    if llm.base_url:
        return OpenAILLMService(api_key=key, model=model, base_url=llm.base_url)
    return OpenAILLMService(api_key=key, model=model)


def default_managed_configuration() -> ManagedAIModelConfiguration:
    return ManagedAIModelConfiguration()


def compile_managed_configuration(
    configuration: ManagedAIModelConfiguration | None,
) -> EffectiveAIModelConfiguration:
    """Build the runtime configuration, filling in the platform's keys."""
    if not managed_models_available():
        raise ManagedModelsUnavailableError(MANAGED_UNAVAILABLE_MESSAGE)
    configuration = configuration or default_managed_configuration()

    return EffectiveAIModelConfiguration(
        llm=_llm_configuration(configuration.llm_model),
        stt=DeepgramSTTConfiguration(
            api_key=_stt_key(),
            model=MANAGED_STT_MODEL,
            language=_stt_language(configuration.language),
        ),
        tts=SarvamTTSConfiguration(
            api_key=_tts_key(),
            model=MANAGED_TTS_MODEL,
            voice=configuration.voice,
            language=configuration.language,
            speed=configuration.speed,
            temperature=configuration.temperature,
        ),
        # DeepSeek has no embeddings. Without the local model it picks a document's
        # passages itself (api/services/workflow/tools/knowledge_base.py).
        embeddings=(
            # The only embeddings setting with an address. No field is added to the OpenAI
            # one, which customers fill in, as a user-set address could reach internal hosts.
            OpenRouterEmbeddingsConfiguration(
                api_key="local",
                model=MANAGED_EMBEDDING_MODEL,
                base_url=_key("MANAGED_EMBEDDINGS_URL"),
            )
            if _key("MANAGED_EMBEDDINGS_URL")
            else None
        ),
        is_realtime=False,
        is_managed=True,
    )


def managed_options() -> dict:
    """What the model-configuration page offers for managed mode."""
    return {
        "available": managed_models_available(),
        "knowledge_base_available": bool(_llm_key()),
        # Only models whose platform key is set on this server.
        "llm_models": [m for m, llm in MANAGED_LLMS.items() if llm.api_key()],
        "voices": list(SARVAM_V3_VOICES),
        "languages": list(SARVAM_LANGUAGES),
        "defaults": {
            "llm_model": MANAGED_DEFAULT_LLM_MODEL,
            "voice": MANAGED_DEFAULT_VOICE,
            "language": MANAGED_DEFAULT_LANGUAGE,
            "speed": 1.0,
            "temperature": None,
        },
    }
