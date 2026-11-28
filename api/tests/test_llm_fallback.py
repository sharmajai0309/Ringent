from unittest.mock import AsyncMock, patch

import pytest

from api.schemas.ai_model_configuration import ManagedAIModelConfiguration
from api.services.configuration import llm_fallback
from api.services.configuration.llm_fallback import DeepSeekBalance, with_llm_fallback
from api.services.configuration.managed import compile_managed_configuration


@pytest.fixture
def keys(monkeypatch):
    for name in ("GROQ", "DEEPSEEK", "DEEPGRAM", "SARVAM"):
        monkeypatch.setenv(f"MANAGED_{name}_API_KEY", "test-key")
    monkeypatch.setattr(llm_fallback, "_cached", None)
    monkeypatch.delenv("MANAGED_OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("MANAGED_GPT_4o_API_KEY_openrouter", raising=False)


def _config(model="deepseek-chat"):
    return compile_managed_configuration(ManagedAIModelConfiguration(llm_model=model))


async def _run(balance, config):
    with patch.object(
        llm_fallback, "_read_balance", AsyncMock(return_value=balance)
    ) as read:
        return await with_llm_fallback(config), read


async def test_an_empty_balance_moves_the_call_to_groq_without_openrouter(keys):
    out, _ = await _run(DeepSeekBalance(False, 0.0), _config())
    assert out.llm.provider == "groq" and out.llm.model == "openai/gpt-oss-120b"
    assert out.is_managed and out.tts is not None


async def test_openrouter_comes_first_as_it_has_no_tight_token_limit(keys, monkeypatch):
    monkeypatch.setenv("MANAGED_OPENROUTER_API_KEY", "or-key")
    out, _ = await _run(DeepSeekBalance(False, 0.0), _config())
    assert out.llm.provider == "openrouter" and out.llm.model == "openai/gpt-4o-mini"
    model, key, url = llm_fallback.fallback_client_settings()
    assert (model, key) == ("openai/gpt-4o-mini", "or-key") and "openrouter" in url


@pytest.mark.parametrize("balance", [DeepSeekBalance(True, 1.5), None])
async def test_a_good_or_unknown_balance_changes_nothing(keys, balance):
    config = _config()
    out, _ = await _run(balance, config)
    assert out.llm.model == "deepseek-chat"


async def test_other_models_do_not_read_the_balance(keys):
    out, read = await _run(DeepSeekBalance(False, 0.0), _config("openai/gpt-oss-20b"))
    read.assert_not_awaited()
    assert out.llm.model == "openai/gpt-oss-20b"


async def test_no_fallback_key_keeps_deepseek(keys, monkeypatch):
    monkeypatch.delenv("MANAGED_GROQ_API_KEY")
    out, _ = await _run(DeepSeekBalance(False, 0.0), _config())
    assert out.llm.model == "deepseek-chat"


async def test_the_balance_is_read_once_a_minute(keys):
    with patch.object(
        llm_fallback,
        "_read_balance",
        AsyncMock(return_value=DeepSeekBalance(True, 1.0)),
    ) as read:
        await with_llm_fallback(_config())
        await with_llm_fallback(_config())
    read.assert_awaited_once()
