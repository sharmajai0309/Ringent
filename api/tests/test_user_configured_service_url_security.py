from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlparse

import pytest
from fastapi import HTTPException

from api.services.configuration.check_validity import UserConfigurationValidator
from api.services.configuration.registry import (
    ServiceProviders,
    SpeachesLLMConfiguration,
)
from api.services.gen_ai.embedding.openai_service import OpenAIEmbeddingService
from api.services.integrations.crm.clients import CrmError, sync_leadsquared
from api.services.pipecat.pre_call_fetch import execute_pre_call_fetch
from api.services.pipecat.service_factory import (
    create_llm_service_from_provider,
    create_stt_service,
    create_tts_service,
)
from api.tasks.webhook_delivery import deliver_webhook
from api.utils.url_security import validate_user_configured_service_url


def test_local_model_url_needs_an_explicit_entry_in_every_mode(monkeypatch):
    with pytest.raises(ValueError):
        validate_user_configured_service_url(
            "http://localhost:11434/v1",
            field_name="base_url",
        )
    monkeypatch.setattr(
        "api.utils.url_security.OUTBOUND_URL_ALLOWED_HOSTS",
        frozenset({"localhost:11434"}),
    )
    validate_user_configured_service_url(
        "http://localhost:11434/v1",
        field_name="base_url",
    )
    with pytest.raises(ValueError):
        validate_user_configured_service_url(
            "http://localhost:8000/v1",
            field_name="base_url",
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:11434/v1",
        "http://10.0.0.10/v1",
        "http://169.254.169.254/latest/meta-data",
        "http://100.64.0.1/v1",
    ],
)
def test_saas_blocks_local_and_internal_service_urls(url, monkeypatch):

    with pytest.raises(ValueError):
        validate_user_configured_service_url(
            url,
            field_name="base_url",
        )


def test_saas_rejects_unsupported_service_url_schemes(monkeypatch):

    with pytest.raises(ValueError, match="http, https, ws, or wss"):
        validate_user_configured_service_url(
            "file:///etc/passwd",
            field_name="base_url",
        )


@pytest.mark.real_dns
def test_saas_checks_resolved_hostname_ips(monkeypatch):

    def fake_getaddrinfo(*_args, **_kwargs):
        return [(None, None, None, None, ("10.0.0.10", 443))]

    monkeypatch.setattr("api.utils.url_security.socket.getaddrinfo", fake_getaddrinfo)

    with pytest.raises(ValueError, match="public IP"):
        validate_user_configured_service_url(
            "https://internal.example.com/v1",
            field_name="base_url",
        )


def test_saas_allows_public_service_url(monkeypatch):

    def fake_getaddrinfo(*_args, **_kwargs):
        return [(None, None, None, None, ("8.8.8.8", 443))]

    monkeypatch.setattr("api.utils.url_security.socket.getaddrinfo", fake_getaddrinfo)

    validate_user_configured_service_url(
        "https://api.example.com/v1",
        field_name="base_url",
    )


def test_saas_allows_public_websocket_service_url(monkeypatch):

    def fake_getaddrinfo(*_args, **_kwargs):
        return [(None, None, None, None, ("8.8.8.8", 443))]

    monkeypatch.setattr("api.utils.url_security.socket.getaddrinfo", fake_getaddrinfo)

    validate_user_configured_service_url(
        "wss://api.example.com/v1",
        field_name="base_url",
    )


def test_saas_blocks_local_websocket_service_url(monkeypatch):

    with pytest.raises(ValueError, match="localhost"):
        validate_user_configured_service_url(
            "ws://localhost:8000/v1",
            field_name="base_url",
        )


def test_validator_blocks_speaches_local_base_url_in_saas(monkeypatch):
    validator = UserConfigurationValidator()
    config = SpeachesLLMConfiguration()

    result = validator._validate_service(config, "llm")

    assert result == [
        {
            "model": "llm",
            "message": "base_url cannot point to localhost unless it is in OUTBOUND_URL_ALLOWED_HOSTS",
        }
    ]


def test_validator_blocks_azure_private_endpoint_in_saas(monkeypatch):
    validator = UserConfigurationValidator()
    config = SimpleNamespace(
        provider=ServiceProviders.AZURE.value,
        endpoint="http://10.0.0.10/openai",
        api_key="test-key",
    )

    result = validator._validate_service(config, "llm")

    assert result == [
        {
            "model": "llm",
            "message": "endpoint must resolve to a public IP address, or be in OUTBOUND_URL_ALLOWED_HOSTS",
        }
    ]


def test_validator_allows_speaches_local_base_url_when_allowlisted(monkeypatch):
    validator = UserConfigurationValidator()
    config = SpeachesLLMConfiguration()
    host = urlparse(config.base_url)
    monkeypatch.setattr(
        "api.utils.url_security.OUTBOUND_URL_ALLOWED_HOSTS",
        frozenset({host.hostname}),
    )

    assert validator._validate_service(config, "llm") == []


def test_runtime_blocks_speaches_default_llm_base_url_in_saas(monkeypatch):

    with pytest.raises(HTTPException) as exc_info:
        create_llm_service_from_provider(
            provider=ServiceProviders.SPEACHES.value,
            model="llama3",
            api_key=None,
        )

    assert exc_info.value.status_code == 400
    assert "localhost" in exc_info.value.detail


def test_runtime_blocks_openai_private_base_url_in_saas(monkeypatch):

    with pytest.raises(HTTPException) as exc_info:
        create_llm_service_from_provider(
            provider=ServiceProviders.OPENAI.value,
            model="gpt-4.1",
            api_key="test-key",
            base_url="http://10.0.0.10/v1",
        )

    assert exc_info.value.status_code == 400
    assert "public IP" in exc_info.value.detail


def test_runtime_blocks_azure_private_endpoint_in_saas(monkeypatch):

    with pytest.raises(HTTPException) as exc_info:
        create_llm_service_from_provider(
            provider=ServiceProviders.AZURE.value,
            model="gpt-4.1-mini",
            api_key="test-key",
            endpoint="http://10.0.0.10/openai",
        )

    assert exc_info.value.status_code == 400
    assert "public IP" in exc_info.value.detail


def test_runtime_blocks_elevenlabs_local_tts_base_url_in_saas(monkeypatch):
    user_config = SimpleNamespace(
        tts=SimpleNamespace(
            provider=ServiceProviders.ELEVENLABS.value,
            api_key="test-key",
            model="eleven_flash_v2_5",
            voice="voice-id",
            speed=1.0,
            base_url="http://localhost:8000",
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        create_tts_service(user_config, audio_config=None)

    assert exc_info.value.status_code == 400
    assert "localhost" in exc_info.value.detail


def test_runtime_blocks_openai_stt_private_base_url_in_saas(monkeypatch):
    user_config = SimpleNamespace(
        stt=SimpleNamespace(
            provider=ServiceProviders.OPENAI.value,
            api_key="test-key",
            model="gpt-4o-transcribe",
            base_url="http://10.0.0.10/v1",
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        create_stt_service(user_config, audio_config=None)

    assert exc_info.value.status_code == 400
    assert "public IP" in exc_info.value.detail


def test_runtime_blocks_openai_stt_localhost_base_url_in_saas(monkeypatch):
    user_config = SimpleNamespace(
        stt=SimpleNamespace(
            provider=ServiceProviders.OPENAI.value,
            api_key="test-key",
            model="gpt-4o-transcribe",
            base_url="http://localhost:8000/v1",
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        create_stt_service(user_config, audio_config=None)

    assert exc_info.value.status_code == 400
    assert "localhost" in exc_info.value.detail


def test_runtime_blocks_openai_tts_private_base_url_in_saas(monkeypatch):
    user_config = SimpleNamespace(
        tts=SimpleNamespace(
            provider=ServiceProviders.OPENAI.value,
            api_key="test-key",
            model="gpt-4o-mini-tts",
            voice="alloy",
            base_url="http://10.0.0.10/v1",
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        create_tts_service(user_config, audio_config=None)

    assert exc_info.value.status_code == 400
    assert "public IP" in exc_info.value.detail


def test_runtime_blocks_openai_tts_localhost_base_url_in_saas(monkeypatch):
    user_config = SimpleNamespace(
        tts=SimpleNamespace(
            provider=ServiceProviders.OPENAI.value,
            api_key="test-key",
            model="gpt-4o-mini-tts",
            voice="alloy",
            base_url="http://localhost:8000/v1",
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        create_tts_service(user_config, audio_config=None)

    assert exc_info.value.status_code == 400
    assert "localhost" in exc_info.value.detail


def test_embedding_service_blocks_private_base_url_in_saas(monkeypatch):

    with pytest.raises(ValueError, match="public IP"):
        OpenAIEmbeddingService(
            db_client=SimpleNamespace(),
            api_key="test-key",
            base_url="http://10.0.0.10/v1",
        )


# Requests whose URL the user configures on a workflow, not a model service.
# Each must refuse internal addresses before any request leaves the process.

_INTERNAL_URL = "http://169.254.169.254/latest/meta-data"


def _client_that_must_not_be_used():
    return MagicMock(side_effect=AssertionError("request was sent"))


async def test_saas_pre_call_fetch_does_not_call_internal_url(monkeypatch):

    with (
        patch(
            "api.services.pipecat.pre_call_fetch.httpx.AsyncClient",
            _client_that_must_not_be_used(),
        ),
        patch("api.services.pipecat.pre_call_fetch.log_failure") as log_failure,
    ):
        result = await execute_pre_call_fetch(
            url=_INTERNAL_URL,
            credential_uuid=None,
            call_context_vars={},
            workflow_id=1,
            organization_id=1,
        )

    assert result == {}
    assert log_failure.call_args.args[0].code == "pre-call-fetch-url-not-allowed"


async def test_saas_leadsquared_does_not_call_internal_host(monkeypatch):
    outcome = SimpleNamespace(
        phone_number="+14155550100", customer_name="", customer_email=""
    )

    with (
        patch(
            "api.services.integrations.crm.clients.httpx.AsyncClient",
            _client_that_must_not_be_used(),
        ),
        pytest.raises(CrmError),
    ):
        await sync_leadsquared(outcome, access_key="a", secret_key="s", host="10.0.0.5")


def _webhook_delivery_db(endpoint_url: str):
    db = MagicMock()
    db.claim_webhook_delivery = AsyncMock(
        return_value=SimpleNamespace(
            id=1,
            workflow_run_id=1,
            organization_id=1,
            attempt_count=0,
            max_attempts=5,
            http_method="POST",
            endpoint_url=endpoint_url,
            payload={},
            custom_headers=None,
            credential_uuid=None,
            delivery_uuid="d-1",
            webhook_name="hook",
            webhook_node_id="n-1",
        )
    )
    db.get_credential_by_uuid = AsyncMock(return_value=None)
    db.schedule_webhook_delivery_retry = AsyncMock()
    db.mark_webhook_delivery_dead_letter = AsyncMock()
    return db


async def test_saas_webhook_to_internal_url_is_dead_lettered_unsent(monkeypatch):
    db = _webhook_delivery_db(_INTERNAL_URL)

    with (
        patch("api.tasks.webhook_delivery.db_client", db),
        patch(
            "api.tasks.webhook_delivery.httpx.AsyncClient",
            _client_that_must_not_be_used(),
        ),
        patch("api.tasks.webhook_delivery.log_failure"),
    ):
        await deliver_webhook(None, 1)

    db.mark_webhook_delivery_dead_letter.assert_awaited_once()
    db.schedule_webhook_delivery_retry.assert_not_awaited()


@pytest.mark.real_dns
async def test_saas_webhook_dns_failure_is_retried_not_dead_lettered(monkeypatch):
    db = _webhook_delivery_db("https://hooks.example.invalid/x")

    with (
        patch("api.tasks.webhook_delivery.db_client", db),
        patch(
            "api.tasks.webhook_delivery.httpx.AsyncClient",
            _client_that_must_not_be_used(),
        ),
        patch("api.tasks.webhook_delivery._enqueue_delivery", AsyncMock()),
        patch("api.tasks.webhook_delivery.log_failure"),
    ):
        await deliver_webhook(None, 1)

    db.mark_webhook_delivery_dead_letter.assert_not_awaited()
    db.schedule_webhook_delivery_retry.assert_awaited_once()
