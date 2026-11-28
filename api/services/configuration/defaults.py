from __future__ import annotations

"""Utilities for building default service configurations for a new user.

The defaults follow the same provider choices exposed by `/user/configurations/defaults`.
Values for `api_key` are pulled from environment variables named *{PROVIDER}_API_KEY*.

If an environment variable is missing, that particular provider configuration is
left as ``None``.
"""


from api.services.configuration.registry import (
    DeepgramSTTConfiguration,
    GroqLLMService,
    OpenAIEmbeddingsConfiguration,
    SarvamTTSConfiguration,
    ServiceProviders,
)

# Mapping of service to (provider enum, configuration class). Chosen for
# Indian-language calling: fast LLM with a free tier, Hindi-native voices,
# and multilingual transcription.
_DEFAULTS = {
    "llm": (ServiceProviders.GROQ, GroqLLMService),
    "tts": (ServiceProviders.SARVAM, SarvamTTSConfiguration),
    "stt": (ServiceProviders.DEEPGRAM, DeepgramSTTConfiguration),
    "embeddings": (ServiceProviders.OPENAI, OpenAIEmbeddingsConfiguration),
}

# Public mapping of service name -> default provider
DEFAULT_SERVICE_PROVIDERS = {
    field: provider for field, (provider, _) in _DEFAULTS.items()
}

__all__ = [
    "DEFAULT_SERVICE_PROVIDERS",
]
