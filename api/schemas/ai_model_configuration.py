from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from api.services.configuration.managed_llms import MANAGED_LLM_MODELS
from api.services.configuration.options.sarvam import (
    SARVAM_LANGUAGES,
    SARVAM_V3_VOICES,
)
from api.services.configuration.registry import (
    EmbeddingsConfig,
    LLMConfig,
    RealtimeConfig,
    STTConfig,
    TTSConfig,
)


class EffectiveAIModelConfiguration(BaseModel):
    llm: LLMConfig | None = None
    stt: STTConfig | None = None
    tts: TTSConfig | None = None
    embeddings: EmbeddingsConfig | None = None
    realtime: RealtimeConfig | None = None
    is_realtime: bool = False
    # True when the calls run on Ringent's own provider keys (managed mode).
    # Decides the billing rate and keeps those keys out of API responses.
    is_managed: bool = False
    test_phone_number: str | None = None
    timezone: str | None = None
    last_validated_at: datetime | None = None

    @model_validator(mode="before")
    @classmethod
    def strip_incomplete_realtime_when_disabled(cls, data):
        """Skip realtime validation when is_realtime is False and api_key is missing."""
        if isinstance(data, dict) and not data.get("is_realtime", False):
            realtime = data.get("realtime")
            if isinstance(realtime, dict) and not realtime.get("api_key"):
                data.pop("realtime", None)
        return data


class BYOKPipelineAIModelConfiguration(BaseModel):
    llm: LLMConfig
    tts: TTSConfig
    stt: STTConfig
    embeddings: EmbeddingsConfig | None = None


class BYOKRealtimeAIModelConfiguration(BaseModel):
    realtime: RealtimeConfig
    llm: LLMConfig
    embeddings: EmbeddingsConfig | None = None


class BYOKAIModelConfiguration(BaseModel):
    mode: Literal["pipeline", "realtime"]
    pipeline: BYOKPipelineAIModelConfiguration | None = None
    realtime: BYOKRealtimeAIModelConfiguration | None = None

    @model_validator(mode="after")
    def validate_selected_mode(self):
        if self.mode == "pipeline" and self.pipeline is None:
            raise ValueError("byok.pipeline is required when byok.mode is pipeline")
        if self.mode == "realtime" and self.realtime is None:
            raise ValueError("byok.realtime is required when byok.mode is realtime")
        return self


MANAGED_DEFAULT_LLM_MODEL = "deepseek-chat"
MANAGED_DEFAULT_VOICE = "priya"
# What a male agent speaks with when the owner has not picked a voice themselves.
MANAGED_DEFAULT_MALE_VOICE = "amit"
MANAGED_DEFAULT_LANGUAGE = "hi-IN"


class ManagedAIModelConfiguration(BaseModel):
    """Choices a customer can make on Ringent-managed models.

    The providers and API keys are the platform's (see
    ``api.services.configuration.managed``); only these settings are stored.
    """

    llm_model: str = MANAGED_DEFAULT_LLM_MODEL
    voice: str = MANAGED_DEFAULT_VOICE
    language: str = MANAGED_DEFAULT_LANGUAGE
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    # Sarvam voice variation; None keeps Sarvam's own default.
    temperature: float | None = Field(default=None, ge=0.01, le=1.0)

    @field_validator("llm_model")
    @classmethod
    def validate_llm_model(cls, v: str) -> str:
        if v not in MANAGED_LLM_MODELS:
            raise ValueError(
                f"llm_model must be one of: {', '.join(MANAGED_LLM_MODELS)}"
            )
        return v

    @field_validator("voice")
    @classmethod
    def validate_voice(cls, v: str) -> str:
        if v not in SARVAM_V3_VOICES:
            raise ValueError(f"Unknown voice '{v}'")
        return v

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        if v not in SARVAM_LANGUAGES:
            raise ValueError(f"language must be one of: {', '.join(SARVAM_LANGUAGES)}")
        return v


class OrganizationAIModelConfigurationV2(BaseModel):
    version: Literal[2] = 2
    mode: Literal["byok", "managed"] = "byok"
    byok: BYOKAIModelConfiguration | None = None
    managed: ManagedAIModelConfiguration | None = None

    @model_validator(mode="after")
    def validate_selected_mode(self):
        if self.mode == "byok" and self.byok is None:
            raise ValueError("byok configuration is required when mode is byok")
        if self.mode == "managed" and self.managed is None:
            raise ValueError("managed configuration is required when mode is managed")
        return self


class OrganizationAIModelConfigurationResponse(BaseModel):
    configuration: dict | None
    effective_configuration: dict
    source: Literal["organization_v2", "legacy_user_v1", "managed_default", "empty"]


def compile_ai_model_configuration_v2(
    configuration: OrganizationAIModelConfigurationV2,
) -> EffectiveAIModelConfiguration:
    if configuration.mode == "managed":
        # Imported here: the managed module builds on this schema.
        from api.services.configuration.managed import compile_managed_configuration

        return compile_managed_configuration(configuration.managed)

    byok = configuration.byok
    if byok is None:
        raise ValueError("byok configuration is required")
    if byok.mode == "pipeline":
        if byok.pipeline is None:
            raise ValueError("byok.pipeline is required")
        pipeline = byok.pipeline
        return EffectiveAIModelConfiguration(
            llm=pipeline.llm,
            tts=pipeline.tts,
            stt=pipeline.stt,
            embeddings=pipeline.embeddings,
            is_realtime=False,
        )

    if byok.realtime is None:
        raise ValueError("byok.realtime is required")
    realtime = byok.realtime
    return EffectiveAIModelConfiguration(
        llm=realtime.llm,
        realtime=realtime.realtime,
        embeddings=realtime.embeddings,
        is_realtime=True,
    )
