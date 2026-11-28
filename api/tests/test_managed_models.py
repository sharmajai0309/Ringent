"""Ringent-managed models: platform keys run the calls and never leak."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from api.schemas.ai_model_configuration import (
    EffectiveAIModelConfiguration,
    ManagedAIModelConfiguration,
    OrganizationAIModelConfigurationV2,
    compile_ai_model_configuration_v2,
)
from api.services.billing import config as billing_config
from api.services.billing import service as billing_service
from api.services.configuration import ai_model_configuration as model_config
from api.services.configuration.check_validity import UserConfigurationValidator
from api.services.configuration.managed import (
    MANAGED_UNAVAILABLE_MESSAGE,
    managed_options,
)
from api.services.configuration.masking import mask_user_config
from api.services.configuration.registry import (
    GroqLLMService,
    OpenAILLMService,
    ServiceProviders,
)
from api.services.configuration.resolve import (
    enrich_overrides_with_api_keys,
    resolve_effective_config,
)

KEYS = {
    "MANAGED_GROQ_API_KEY": "gsk_platform_groq_key",
    "MANAGED_DEEPSEEK_API_KEY": "ds-platform-key",
    "MANAGED_DEEPGRAM_API_KEY": "dg_platform_deepgram_key",
    "MANAGED_SARVAM_API_KEY": "sv_platform_sarvam_key",
}


@pytest.fixture
def platform_keys(monkeypatch):
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("MANAGED_OPENAI_API_KEY", raising=False)


@pytest.fixture
def no_platform_keys(monkeypatch):
    for name in [*KEYS, "MANAGED_OPENAI_API_KEY"]:
        monkeypatch.delenv(name, raising=False)


def _managed(**choices) -> OrganizationAIModelConfigurationV2:
    return OrganizationAIModelConfigurationV2(
        mode="managed", managed=ManagedAIModelConfiguration(**choices)
    )


def _all_secret_values(data) -> list[str]:
    found = []
    if isinstance(data, dict):
        for value in data.values():
            found.extend(_all_secret_values(value))
    elif isinstance(data, list):
        for value in data:
            found.extend(_all_secret_values(value))
    elif isinstance(data, str):
        found.append(data)
    return found


# --- schema -----------------------------------------------------------------


def test_managed_mode_requires_managed_section():
    with pytest.raises(ValidationError, match="managed configuration is required"):
        OrganizationAIModelConfigurationV2(mode="managed")


@pytest.mark.parametrize(
    "choice",
    [
        {"voice": "not-a-voice"},
        {"language": "xx-XX"},
        {"llm_model": "gpt-4o"},
        {"speed": 3},
    ],
)
def test_managed_choices_are_validated(choice):
    with pytest.raises(ValidationError):
        ManagedAIModelConfiguration(**choice)


def test_stored_managed_config_has_no_secrets():
    stored = _managed(voice="rahul").model_dump(mode="json", exclude_none=True)
    assert stored == {
        "version": 2,
        "mode": "managed",
        "managed": {
            "llm_model": "deepseek-chat",
            "voice": "rahul",
            "language": "hi-IN",
            "speed": 1.0,
        },
    }


# --- compile ----------------------------------------------------------------


def test_compile_uses_platform_keys_and_choices(platform_keys):
    effective = compile_ai_model_configuration_v2(
        _managed(voice="rahul", language="en-IN", llm_model="openai/gpt-oss-20b")
    )
    assert effective.is_managed
    assert effective.llm.provider == ServiceProviders.GROQ
    assert effective.llm.api_key == KEYS["MANAGED_GROQ_API_KEY"]
    assert effective.llm.model == "openai/gpt-oss-20b"
    assert effective.stt.api_key == KEYS["MANAGED_DEEPGRAM_API_KEY"]
    assert effective.stt.language == "en-IN"
    assert effective.tts.api_key == KEYS["MANAGED_SARVAM_API_KEY"]
    assert (effective.tts.voice, effective.tts.language) == ("rahul", "en-IN")
    assert effective.embeddings is None


def test_voice_temperature_reaches_the_tts_service(platform_keys):
    assert compile_ai_model_configuration_v2(_managed()).tts.temperature is None
    effective = compile_ai_model_configuration_v2(_managed(temperature=0.4))
    assert effective.tts.temperature == 0.4
    with pytest.raises(ValidationError):
        _managed(temperature=0)


@pytest.mark.parametrize(
    "language, stt_language",
    [("hi-IN", "hi"), ("ta-IN", "ta"), ("gu-IN", "multi")],
)
def test_transcription_language_follows_the_chosen_language(
    platform_keys, language, stt_language
):
    """Auto-detect is only the fallback: it has heard Hindi as Spanish."""
    effective = compile_ai_model_configuration_v2(_managed(language=language))
    assert effective.stt.language == stt_language


def test_managed_has_no_embeddings_as_the_model_picks_passages(platform_keys):
    effective = compile_ai_model_configuration_v2(_managed())
    assert effective.embeddings is None
    assert managed_options()["knowledge_base_available"] is True


def test_compile_fails_without_platform_keys(no_platform_keys):
    with pytest.raises(ValueError, match=MANAGED_UNAVAILABLE_MESSAGE):
        compile_ai_model_configuration_v2(_managed())
    assert managed_options()["available"] is False


# --- keys never leave the server ---------------------------------------------


def test_masked_effective_config_drops_platform_keys(platform_keys, monkeypatch):
    monkeypatch.setenv("MANAGED_OPENAI_API_KEY", "sk-platform-openai")
    masked = mask_user_config(compile_ai_model_configuration_v2(_managed()))
    assert masked["is_managed"] is True
    values = _all_secret_values(masked)
    for key in [*KEYS.values(), "sk-platform-openai"]:
        assert not any(key in v for v in values), key
    # Not even a masked form ("****1234") that would reveal the tail of a key.
    assert not any("*" in v for v in values)
    for section in ("llm", "stt", "tts"):
        assert masked[section]["api_key"] == ""


def test_override_cannot_redirect_or_replace_platform_key(platform_keys):
    base = compile_ai_model_configuration_v2(_managed())
    effective = resolve_effective_config(
        base,
        {
            "stt": {"base_url": "https://attacker.example", "api_key": "x"},
            "llm": {"model": "openai/gpt-oss-20b"},
        },
    )
    assert effective.stt.base_url == base.stt.base_url
    assert effective.stt.api_key == KEYS["MANAGED_DEEPGRAM_API_KEY"]
    assert effective.llm.model == "openai/gpt-oss-20b"


def test_override_with_other_provider_uses_only_its_own_key(platform_keys):
    base = compile_ai_model_configuration_v2(_managed())
    effective = resolve_effective_config(
        base,
        {"llm": {"provider": "openai", "model": "gpt-4.1", "api_key": "sk-customer"}},
    )
    assert isinstance(effective.llm, OpenAILLMService)
    assert effective.llm.api_key == "sk-customer"
    # The platform's DeepSeek address must not carry over to the customer's own key.
    assert getattr(effective.llm, "base_url", None) != "https://api.deepseek.com/v1"
    assert effective.llm.model == "gpt-4.1"


def test_an_override_without_its_own_key_cannot_move_the_platform_key(platform_keys):
    base = compile_ai_model_configuration_v2(_managed())
    effective = resolve_effective_config(
        base,
        {"llm": {"provider": "openai", "base_url": "https://evil.test/v1"}},
    )
    assert effective.llm.base_url == "https://api.deepseek.com/v1"


def test_overrides_are_not_stamped_with_platform_keys(platform_keys):
    base = compile_ai_model_configuration_v2(_managed())
    enriched = enrich_overrides_with_api_keys({"llm": {"provider": "groq"}}, base)
    assert "api_key" not in enriched["llm"]


def test_managed_config_cannot_be_saved_as_byok(platform_keys):
    base = compile_ai_model_configuration_v2(_managed())
    with pytest.raises(ValueError, match="can't be saved as your own keys"):
        model_config.convert_legacy_ai_model_configuration_to_v2(base)


@pytest.mark.asyncio
async def test_validator_does_not_call_providers_for_managed(platform_keys):
    base = compile_ai_model_configuration_v2(_managed())
    with patch.object(
        UserConfigurationValidator, "_validate_service", side_effect=AssertionError
    ):
        result = await UserConfigurationValidator().validate(base)
    assert result == {"status": [{"model": "all", "message": "ok"}]}


# --- defaults ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_unconfigured_org_defaults_to_managed(platform_keys, monkeypatch):
    monkeypatch.setattr(
        model_config.db_client, "get_configuration", AsyncMock(return_value=None)
    )
    resolved = await model_config.get_resolved_ai_model_configuration(organization_id=7)
    assert resolved.source == "managed_default"
    assert resolved.effective.is_managed


@pytest.mark.asyncio
async def test_unconfigured_org_stays_empty_without_platform_keys(
    no_platform_keys, monkeypatch
):
    monkeypatch.setattr(
        model_config.db_client, "get_configuration", AsyncMock(return_value=None)
    )
    resolved = await model_config.get_resolved_ai_model_configuration(organization_id=7)
    assert resolved.source == "empty"
    assert resolved.effective == EffectiveAIModelConfiguration()


@pytest.mark.asyncio
async def test_saved_byok_config_wins_over_managed_default(platform_keys, monkeypatch):
    byok = {
        "version": 2,
        "mode": "byok",
        "byok": {
            "mode": "pipeline",
            "pipeline": {
                "llm": {
                    "provider": "groq",
                    "model": "openai/gpt-oss-20b",
                    "api_key": "gsk_customer",
                },
                "tts": {
                    "provider": "sarvam",
                    "model": "bulbul:v3",
                    "voice": "priya",
                    "language": "hi-IN",
                    "api_key": "sv_customer",
                },
                "stt": {
                    "provider": "deepgram",
                    "model": "nova-3-general",
                    "api_key": "dg_customer",
                },
            },
        },
    }
    monkeypatch.setattr(
        model_config.db_client,
        "get_configuration",
        AsyncMock(return_value=SimpleNamespace(value=byok, last_validated_at=None)),
    )
    resolved = await model_config.get_resolved_ai_model_configuration(organization_id=7)
    assert resolved.source == "organization_v2"
    assert not resolved.effective.is_managed
    assert resolved.effective.llm.api_key == "gsk_customer"


# --- billing ----------------------------------------------------------------


def _run(seconds, tier=None):
    return SimpleNamespace(
        id=21,
        mode="webrtc",
        usage_info={"call_duration_seconds": seconds},
        extra={"billing_tier": tier} if tier else {},
        workflow=SimpleNamespace(organization_id=5),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tier,expected", [("managed", -450), ("byok", -180), (None, -180)]
)
async def test_charge_uses_rate_of_recorded_tier(monkeypatch, tier, expected):
    monkeypatch.setattr(billing_config, "BILLING_ENABLED", True)
    monkeypatch.setattr(billing_config, "BILLING_PRICE_PER_MINUTE_MINOR", 120)
    monkeypatch.setattr(billing_config, "BILLING_MANAGED_PRICE_PER_MINUTE_MINOR", 300)
    debit = AsyncMock(
        return_value=SimpleNamespace(amount_minor=expected, balance_after_minor=0)
    )
    with (
        patch.object(billing_service, "get_or_create_wallet", AsyncMock()),
        patch.object(billing_service.db_client, "apply_call_debit", debit),
    ):
        await billing_service.charge_completed_run(_run(90, tier))

    # What the debit is told to write, worked out by the callback with no plan minutes used.
    amount, _seconds, _description, meta = debit.await_args.kwargs["decide"](0)
    assert -amount == expected
    assert meta["billing_tier"] == (tier or "byok")


@pytest.mark.asyncio
@pytest.mark.parametrize("is_managed,tier", [(True, "managed"), (False, "byok")])
async def test_tier_is_recorded_on_the_run(is_managed, tier):
    update = AsyncMock()
    with (
        patch.object(billing_service.db_client, "update_workflow_run", update),
        patch.object(billing_service.config, "BILLING_ENABLED", True),
    ):
        await billing_service.record_billing_tier(21, is_managed=is_managed)
    update.assert_awaited_once_with(
        21, extra={"billing_tier": tier, "billing_enabled": True}
    )


def test_groq_service_still_requires_a_key():
    # Managed compile always passes a key; a bare Groq config must not.
    with pytest.raises(ValidationError):
        GroqLLMService()


# --- legacy user configuration endpoint ---------------------------------------


@pytest.mark.asyncio
async def test_legacy_user_config_save_never_inherits_platform_keys(
    platform_keys, monkeypatch
):
    from fastapi import HTTPException

    from api.routes import user as user_routes
    from api.services.configuration.ai_model_configuration import (
        ResolvedAIModelConfiguration,
    )

    managed = compile_ai_model_configuration_v2(_managed())
    monkeypatch.setattr(
        user_routes,
        "get_resolved_ai_model_configuration",
        AsyncMock(
            return_value=ResolvedAIModelConfiguration(
                effective=managed, source="organization_v2"
            )
        ),
    )
    upsert = AsyncMock()
    monkeypatch.setattr(
        user_routes, "upsert_organization_ai_model_configuration_v2", upsert
    )

    # Same provider as the managed LLM, no key: must not pick up the platform's.
    request = user_routes.UserConfigurationRequestResponseSchema.model_validate(
        {"llm": {"provider": "groq", "model": "openai/gpt-oss-20b"}}
    )
    with pytest.raises(HTTPException):
        await user_routes.update_user_configurations(
            request,
            user=SimpleNamespace(provider_id="p", selected_organization_id=7),
        )
    upsert.assert_not_awaited()


# --- server loses its platform keys -----------------------------------------


def _saved(configuration: OrganizationAIModelConfigurationV2):
    return SimpleNamespace(
        value=configuration.model_dump(mode="json", exclude_none=True),
        last_validated_at=None,
    )


@pytest.mark.asyncio
async def test_saved_managed_config_without_keys_does_not_break_requests(
    no_platform_keys, monkeypatch
):
    monkeypatch.setattr(
        model_config.db_client,
        "get_configuration",
        AsyncMock(return_value=_saved(_managed())),
    )
    resolved = await model_config.get_resolved_ai_model_configuration(organization_id=7)
    assert resolved.source == "organization_v2"
    assert resolved.effective.is_managed
    assert resolved.effective.llm is None
    # The dashboard serializes it without errors.
    assert mask_user_config(resolved.effective)["is_managed"] is True


@pytest.mark.asyncio
async def test_calls_are_refused_when_managed_keys_are_missing(
    no_platform_keys, monkeypatch
):
    from api.services import quota_service

    monkeypatch.setattr(
        quota_service.db_client,
        "get_workflow",
        AsyncMock(return_value=SimpleNamespace(id=3, user_id=9)),
    )
    monkeypatch.setattr(
        quota_service.db_client,
        "get_user_by_id",
        AsyncMock(return_value=SimpleNamespace(id=9)),
    )
    monkeypatch.setattr(
        quota_service.db_client,
        "get_organization_status",
        AsyncMock(return_value="approved"),
    )
    monkeypatch.setattr(
        quota_service,
        "get_organization_ai_model_configuration_v2",
        AsyncMock(return_value=_managed()),
    )
    result = await quota_service.authorize_workflow_run_start(
        workflow_id=3, organization_id=1
    )
    assert not result.has_quota
    assert result.error_code == "managed_models_unavailable"


@pytest.mark.asyncio
async def test_saving_managed_without_keys_is_still_rejected(no_platform_keys):
    with pytest.raises(ValueError, match=MANAGED_UNAVAILABLE_MESSAGE):
        compile_ai_model_configuration_v2(_managed())


# --- billing page shows the rate the organization is charged ------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("is_managed,expected_price", [(True, 3.0), (False, 1.2)])
async def test_billing_credits_report_the_orgs_rate(
    monkeypatch, is_managed, expected_price
):
    from api.routes import organization_usage
    from api.services.configuration.ai_model_configuration import (
        ResolvedAIModelConfiguration,
    )

    monkeypatch.setattr(billing_config, "BILLING_PRICE_PER_MINUTE_MINOR", 120)
    monkeypatch.setattr(billing_config, "BILLING_MANAGED_PRICE_PER_MINUTE_MINOR", 300)
    monkeypatch.setattr(
        organization_usage,
        "get_or_create_wallet",
        AsyncMock(return_value=SimpleNamespace(balance_minor=5000, currency="INR")),
    )
    monkeypatch.setattr(
        organization_usage.db_client,
        "list_ledger_entries",
        AsyncMock(
            return_value=SimpleNamespace(
                entries=[], total_debits_minor=0, total_count=0
            )
        ),
    )
    monkeypatch.setattr(
        organization_usage,
        "get_resolved_ai_model_configuration",
        AsyncMock(
            return_value=ResolvedAIModelConfiguration(
                effective=EffectiveAIModelConfiguration(is_managed=is_managed),
                source="organization_v2",
            )
        ),
    )
    response = await organization_usage.get_billing_credits(
        page=1,
        limit=50,
        user=SimpleNamespace(selected_organization_id=7),
        entry_type=None,
        start_date=None,
        end_date=None,
        timezone="UTC",
    )
    assert response.price_per_minute == expected_price
    assert response.managed_models is is_managed


# --- more than one provider for the language model --------------------------------

EXTRA_LLM_KEYS = {
    "MANAGED_OPENAI_API_KEY": "sk-platform-openai",
    "MANAGED_DEEPSEEK_API_KEY": "ds-platform-key",
    "MANAGED_OPENROUTER_API_KEY": "or-platform-key",
}


@pytest.fixture
def all_llm_keys(platform_keys, monkeypatch):
    for name, value in EXTRA_LLM_KEYS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("MANAGED_GPT_4o_API_KEY_openrouter", raising=False)


def test_only_models_with_a_platform_key_are_offered(platform_keys, monkeypatch):
    monkeypatch.delenv("MANAGED_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("MANAGED_DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("MANAGED_OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("MANAGED_GPT_4o_API_KEY_openrouter", raising=False)
    assert managed_options()["llm_models"] == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
    ]


def test_every_model_with_a_key_is_offered(all_llm_keys):
    assert set(managed_options()["llm_models"]) == {
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "gpt-4.1-mini",
        "deepseek-chat",
        "openai/gpt-4o-mini",
        "openai/gpt-4o",
    }


def test_the_legacy_openrouter_key_name_still_works(platform_keys, monkeypatch):
    monkeypatch.setenv("MANAGED_GPT_4o_API_KEY_openrouter", "or-legacy")
    effective = compile_ai_model_configuration_v2(_managed(llm_model="openai/gpt-4o"))
    assert effective.llm.provider == ServiceProviders.OPENROUTER
    assert effective.llm.api_key == "or-legacy"


@pytest.mark.parametrize(
    "model, provider, key, base_url",
    [
        ("gpt-4.1-mini", ServiceProviders.OPENAI, "sk-platform-openai", None),
        (
            "deepseek-chat",
            ServiceProviders.OPENAI,
            "ds-platform-key",
            "https://api.deepseek.com/v1",
        ),
        ("openai/gpt-4o", ServiceProviders.OPENROUTER, "or-platform-key", None),
    ],
)
def test_chosen_model_runs_on_its_own_provider_and_key(
    all_llm_keys, model, provider, key, base_url
):
    llm = compile_ai_model_configuration_v2(_managed(llm_model=model)).llm
    assert llm.provider == provider
    assert llm.model == model
    assert llm.api_key == key
    if base_url:
        assert llm.base_url == base_url


def test_a_model_without_its_key_is_refused_at_compile_time(platform_keys, monkeypatch):
    monkeypatch.delenv("MANAGED_DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ValueError, match="not available on this server"):
        compile_ai_model_configuration_v2(_managed(llm_model="deepseek-chat"))


def test_unknown_models_are_still_rejected():
    with pytest.raises(ValidationError):
        _managed(llm_model="gpt-5-ultra")


def test_other_provider_keys_never_leave_the_server(all_llm_keys):
    masked = mask_user_config(
        compile_ai_model_configuration_v2(_managed(llm_model="deepseek-chat"))
    )
    values = _all_secret_values(masked)
    for key in [*KEYS.values(), *EXTRA_LLM_KEYS.values()]:
        assert not any(key in v for v in values), key


def test_managed_replies_are_capped_so_openrouter_does_not_reserve_16k(all_llm_keys):
    """OpenRouter refuses a call it cannot pre-pay for at the default reply cap."""
    from unittest.mock import patch

    from api.services.pipecat.service_factory import (
        MANAGED_MAX_REPLY_TOKENS,
        create_llm_service,
    )

    config = compile_ai_model_configuration_v2(_managed(llm_model="openai/gpt-4o"))
    with patch("api.services.pipecat.service_factory.OpenRouterLLMService") as service:
        create_llm_service(config)
    settings = service.call_args.kwargs["settings"]
    assert settings.max_tokens == MANAGED_MAX_REPLY_TOKENS


def test_a_bring_your_own_key_openrouter_config_is_not_capped():
    from unittest.mock import patch

    from api.services.pipecat.service_factory import create_llm_service

    config = SimpleNamespace(
        is_managed=False,
        llm=SimpleNamespace(
            provider="openrouter",
            model="openai/gpt-4o",
            api_key="k",
            base_url="https://openrouter.ai/api/v1",
            provider_order=[],
        ),
    )
    with patch("api.services.pipecat.service_factory.OpenRouterLLMService") as service:
        create_llm_service(config)
    assert not isinstance(service.call_args.kwargs["settings"].max_tokens, int)
