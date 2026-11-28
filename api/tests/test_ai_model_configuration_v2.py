from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.schemas.ai_model_configuration import (
    EffectiveAIModelConfiguration,
    OrganizationAIModelConfigurationV2,
    compile_ai_model_configuration_v2,
)
from api.services.configuration.ai_model_configuration import (
    WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY,
    convert_legacy_ai_model_configuration_to_v2,
    get_resolved_ai_model_configuration,
    mask_ai_model_configuration_v2,
    migrate_workflow_configuration_model_override_to_v2,
    migrate_workflow_model_configurations_to_v2,
    upsert_organization_ai_model_configuration_v2,
)
from api.services.configuration.check_validity import UserConfigurationValidator
from api.services.configuration.masking import mask_key
from api.services.configuration.registry import (
    DeepgramSTTConfiguration,
    ElevenlabsTTSConfiguration,
    GoogleLLMService,
    GoogleRealtimeLLMConfiguration,
    OpenAIEmbeddingsConfiguration,
    OpenAILLMService,
)


def _byok_pipeline_config() -> OrganizationAIModelConfigurationV2:
    return OrganizationAIModelConfigurationV2.model_validate(
        {
            "mode": "byok",
            "byok": {
                "mode": "pipeline",
                "pipeline": {
                    "llm": {
                        "provider": "openai",
                        "api_key": "sk-llm",
                        "model": "gpt-4.1",
                    },
                    "tts": {
                        "provider": "elevenlabs",
                        "api_key": "el-key",
                        "model": "eleven_flash_v2_5",
                    },
                    "stt": {
                        "provider": "deepgram",
                        "api_key": "dg-key",
                        "model": "nova-3",
                    },
                },
            },
        }
    )


@pytest.mark.asyncio
async def test_byok_realtime_validator_does_not_require_stt_or_tts():
    config = OrganizationAIModelConfigurationV2.model_validate(
        {
            "mode": "byok",
            "byok": {
                "mode": "realtime",
                "realtime": {
                    "realtime": {
                        "provider": "google_realtime",
                        "api_key": "google-realtime-key",
                        "model": "gemini-3.1-flash-live-preview",
                        "voice": "Puck",
                        "language": "en",
                    },
                    "llm": {
                        "provider": "google",
                        "api_key": "google-llm-key",
                        "model": "gemini-3.5-flash",
                    },
                },
            },
        }
    )
    effective = compile_ai_model_configuration_v2(config)

    assert effective.is_realtime is True
    assert effective.stt is None
    assert effective.tts is None
    assert await UserConfigurationValidator().validate(effective) == {
        "status": [{"model": "all", "message": "ok"}]
    }


@pytest.mark.asyncio
async def test_resolved_org_v2_uses_last_validated_at_as_validation_cache(
    monkeypatch,
):
    from datetime import UTC, datetime

    from api.services.configuration import ai_model_configuration

    last_validated_at = datetime.now(UTC)
    config = _byok_pipeline_config()
    row = SimpleNamespace(
        value=config.model_dump(mode="json", exclude_none=True),
        last_validated_at=last_validated_at,
    )
    monkeypatch.setattr(
        ai_model_configuration.db_client,
        "get_configuration",
        AsyncMock(return_value=row),
    )

    resolved = await get_resolved_ai_model_configuration(organization_id=42)

    assert resolved.source == "organization_v2"
    assert resolved.effective.last_validated_at == last_validated_at


@pytest.mark.asyncio
async def test_upsert_org_v2_marks_configuration_validated(monkeypatch):
    from api.services.configuration import ai_model_configuration

    config = _byok_pipeline_config()
    upsert = AsyncMock()
    monkeypatch.setattr(
        ai_model_configuration.db_client,
        "upsert_configuration",
        upsert,
    )

    result = await upsert_organization_ai_model_configuration_v2(42, config)

    assert result is config
    upsert.assert_awaited_once()
    args = upsert.await_args.args
    kwargs = upsert.await_args.kwargs
    assert args == (
        42,
        "MODEL_CONFIGURATION_V2",
        config.model_dump(mode="json", exclude_none=True),
    )
    assert kwargs["last_validated_at"].tzinfo is not None


def test_org_config_validation_timestamp_update_does_not_touch_updated_at():
    from datetime import UTC, datetime

    from sqlalchemy import update
    from sqlalchemy.dialects import postgresql

    from api.db.models import OrganizationConfigurationModel

    stmt = (
        update(OrganizationConfigurationModel)
        .where(OrganizationConfigurationModel.id == 1)
        .values(last_validated_at=datetime.now(UTC))
    )

    compiled = str(stmt.compile(dialect=postgresql.dialect()))
    assert "last_validated_at" in compiled
    assert "updated_at" not in compiled


@pytest.mark.asyncio
async def test_pipeline_validator_requires_stt_and_tts_when_not_realtime():
    effective = EffectiveAIModelConfiguration(
        llm=GoogleLLMService(
            provider="google",
            api_key="google-llm-key",
            model="gemini-3.5-flash",
        ),
        realtime=GoogleRealtimeLLMConfiguration(
            provider="google_realtime",
            api_key="google-realtime-key",
            model="gemini-3.1-flash-live-preview",
            voice="Puck",
            language="en",
        ),
        is_realtime=False,
    )

    with pytest.raises(ValueError) as exc_info:
        await UserConfigurationValidator().validate(effective)

    assert exc_info.value.args[0] == [
        {"model": "stt", "message": "API key is missing"},
        {"model": "tts", "message": "API key is missing"},
    ]


def test_masked_v2_configuration_masks_nested_service_keys():
    config = OrganizationAIModelConfigurationV2(
        mode="byok",
        byok={
            "mode": "pipeline",
            "pipeline": {
                "llm": {
                    "provider": "openai",
                    "api_key": "sk-real-secret",
                    "model": "gpt-4.1",
                },
                "tts": {
                    "provider": "elevenlabs",
                    "api_key": "el-real-secret",
                    "model": "eleven_flash_v2_5",
                    "voice": "Rachel",
                },
                "stt": {
                    "provider": "deepgram",
                    "api_key": "dg-real-secret",
                    "model": "nova-3-general",
                },
            },
        },
    )

    masked = mask_ai_model_configuration_v2(config)

    assert masked["byok"]["pipeline"]["llm"]["api_key"] == mask_key("sk-real-secret")
    assert masked["byok"]["pipeline"]["tts"]["api_key"] == mask_key("el-real-secret")
    assert masked["byok"]["pipeline"]["stt"]["api_key"] == mask_key("dg-real-secret")


def test_legacy_byok_pipeline_converts_to_byok_v2():
    legacy = EffectiveAIModelConfiguration(
        llm=OpenAILLMService(
            provider="openai",
            api_key="sk-llm",
            model="gpt-4.1",
        ),
        tts=ElevenlabsTTSConfiguration(
            provider="elevenlabs",
            api_key="el-tts",
            model="eleven_flash_v2_5",
            voice="Rachel",
        ),
        stt=DeepgramSTTConfiguration(
            provider="deepgram",
            api_key="dg-stt",
            model="nova-3-general",
        ),
        embeddings=OpenAIEmbeddingsConfiguration(
            provider="openai",
            api_key="sk-emb",
            model="text-embedding-3-small",
        ),
    )

    config = convert_legacy_ai_model_configuration_to_v2(legacy)

    assert config.mode == "byok"
    assert config.byok.mode == "pipeline"
    assert config.byok.pipeline.llm.provider == "openai"
    assert config.byok.pipeline.tts.provider == "elevenlabs"


def test_workflow_model_override_migration_removes_v1_override_and_sets_v2():
    base = EffectiveAIModelConfiguration(
        llm=OpenAILLMService(
            provider="openai",
            api_key="sk-llm",
            model="gpt-4.1",
        ),
        tts=ElevenlabsTTSConfiguration(
            provider="elevenlabs",
            api_key="el-tts",
            model="eleven_flash_v2_5",
            voice="Rachel",
        ),
        stt=DeepgramSTTConfiguration(
            provider="deepgram",
            api_key="dg-stt",
            model="nova-3-general",
        ),
    )
    workflow_configurations = {
        "ambient_noise_configuration": {"enabled": False},
        "model_overrides": {
            "tts": {
                "provider": "elevenlabs",
                "api_key": "el-workflow",
                "model": "eleven_flash_v2_5",
                "voice": "Adam",
            }
        },
    }

    migrated, changed = migrate_workflow_configuration_model_override_to_v2(
        workflow_configurations,
        base,
    )

    assert changed is True
    assert "model_overrides" not in migrated
    assert migrated["ambient_noise_configuration"] == {"enabled": False}
    v2_override = migrated[WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY]
    assert v2_override["mode"] == "byok"
    tts = v2_override["byok"]["pipeline"]["tts"]
    assert tts["api_key"] == "el-workflow"
    assert tts["voice"] == "Adam"


def test_workflow_model_override_migration_removes_invalid_v1_override_marker():
    base = EffectiveAIModelConfiguration()
    workflow_configurations = {
        "ambient_noise_configuration": {"enabled": False},
        "model_overrides": None,
    }

    migrated, changed = migrate_workflow_configuration_model_override_to_v2(
        workflow_configurations,
        base,
    )

    assert changed is True
    assert "model_overrides" not in migrated
    assert migrated["ambient_noise_configuration"] == {"enabled": False}


@pytest.mark.asyncio
async def test_workflow_model_configuration_migration_delegates_db_access(
    monkeypatch,
):
    from api.services.configuration import ai_model_configuration

    workflow = SimpleNamespace(
        id=7,
        workflow_configurations={"model_overrides": None, "scope": "workflow"},
        definitions=[
            SimpleNamespace(
                id=11,
                workflow_configurations={
                    "model_overrides": None,
                    "scope": "definition",
                },
            ),
            SimpleNamespace(
                id=12,
                workflow_configurations={"scope": "unchanged"},
            ),
        ],
    )
    list_workflows = AsyncMock(return_value=[workflow])
    bulk_update = AsyncMock()
    monkeypatch.setattr(
        ai_model_configuration.db_client,
        "list_workflows_for_model_configuration_migration",
        list_workflows,
    )
    monkeypatch.setattr(
        ai_model_configuration.db_client,
        "bulk_update_workflow_model_configurations",
        bulk_update,
    )

    result = await migrate_workflow_model_configurations_to_v2(
        organization_id=42,
        fallback_user_config=EffectiveAIModelConfiguration(),
    )

    list_workflows.assert_awaited_once_with(42)
    bulk_update.assert_awaited_once_with(
        organization_id=42,
        workflow_updates=[(7, {"scope": "workflow"})],
        definition_updates=[(11, {"scope": "definition"})],
    )
    assert result.workflow_count == 1
    assert result.definition_count == 1
    assert result.workflow_ids == [7]
