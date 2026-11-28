"""Saving a model config rejects models the provider no longer offers."""

from types import SimpleNamespace

import pytest

from api.services.configuration import check_validity
from api.services.configuration.check_validity import UserConfigurationValidator
from api.services.configuration.registry import ServiceProviders


def _models(*ids):
    return SimpleNamespace(data=[SimpleNamespace(id=i) for i in ids])


def _fake_client(models):
    class FakeClient:
        def __init__(self, **kwargs):
            self.models = SimpleNamespace(list=lambda: models)

    return FakeClient


def _groq_config(model):
    return SimpleNamespace(provider=ServiceProviders.GROQ.value, model=model)


def test_groq_listed_model_passes(monkeypatch):
    monkeypatch.setattr(
        check_validity,
        "Groq",
        _fake_client(_models("openai/gpt-oss-120b", "whisper-large-v3")),
    )
    assert UserConfigurationValidator()._check_api_key(
        ServiceProviders.GROQ.value, "key", _groq_config("openai/gpt-oss-120b")
    )


def test_groq_retired_model_is_rejected_with_suggestions(monkeypatch):
    monkeypatch.setattr(
        check_validity,
        "Groq",
        _fake_client(_models("openai/gpt-oss-120b", "llama-3.1-8b-instant")),
    )
    with pytest.raises(ValueError) as exc:
        UserConfigurationValidator()._check_api_key(
            ServiceProviders.GROQ.value, "key", _groq_config("llama-3.3-70b-versatile")
        )
    message = str(exc.value)
    assert "llama-3.3-70b-versatile" in message
    assert "not available on Groq" in message
    assert "llama-3.1-8b-instant" in message


def test_groq_bad_key_message_unchanged(monkeypatch):
    class Failing:
        def __init__(self, **kwargs):
            def boom():
                raise RuntimeError("401")

            self.models = SimpleNamespace(list=boom)

    monkeypatch.setattr(check_validity, "Groq", Failing)
    with pytest.raises(ValueError, match="Invalid Groq API key"):
        UserConfigurationValidator()._check_api_key(
            ServiceProviders.GROQ.value, "key", _groq_config("openai/gpt-oss-120b")
        )


def test_openai_unknown_model_is_rejected(monkeypatch):
    monkeypatch.setattr(
        check_validity.openai, "OpenAI", _fake_client(_models("gpt-4.1", "gpt-4o"))
    )
    config = SimpleNamespace(
        provider=ServiceProviders.OPENAI.value, model="gpt-4.2", base_url=None
    )
    with pytest.raises(ValueError, match="not available on OpenAI"):
        UserConfigurationValidator()._check_api_key(
            ServiceProviders.OPENAI.value, "key", config
        )


def test_openai_compatible_base_url_skips_model_check(monkeypatch):
    monkeypatch.setattr(
        check_validity.openai, "OpenAI", _fake_client(_models("some-other-model"))
    )
    config = SimpleNamespace(
        provider=ServiceProviders.OPENAI.value,
        model="my-local-model",
        base_url="https://llm.example.com/v1",
    )
    assert UserConfigurationValidator()._check_api_key(
        ServiceProviders.OPENAI.value, "key", config
    )


def test_empty_model_list_skips_check(monkeypatch):
    monkeypatch.setattr(check_validity, "Groq", _fake_client(_models()))
    assert UserConfigurationValidator()._check_api_key(
        ServiceProviders.GROQ.value, "key", _groq_config("anything")
    )
