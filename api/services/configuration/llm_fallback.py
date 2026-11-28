"""Keep calls talking when the DeepSeek balance has run out.

DeepSeek answers 402 once the balance is gone and the agent goes silent after its
greeting. So each call start reads the balance (cached) and takes the fallback model
when it is empty. A failed read changes nothing: an unknown balance is not an empty one.

A balance that ends during a call is handled by the fallback set on the LLM
service itself (``create_llm_service``): the failed request is sent again.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import aiohttp
from loguru import logger

from api.schemas.ai_model_configuration import EffectiveAIModelConfiguration
from api.services.configuration.managed_llms import MANAGED_LLMS
from api.services.http_client import policy, shared_session

DEEPSEEK_MODEL = "deepseek-chat"
# First with a key. OpenRouter has no tokens-a-minute limit that a call would hit;
# Groq's free plan (8000 a minute) made a long prompt take up to 35 s a turn.
FALLBACK_MODELS = ("openai/gpt-4o-mini", "openai/gpt-oss-120b")
_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
}
_BALANCE_URL = "https://api.deepseek.com/user/balance"
_CACHE_SECONDS = 60
# A call must not wait long for this.
_BALANCE_POLICY = policy("deepseek_balance", 1.5)


@dataclass
class DeepSeekBalance:
    available: bool
    usd: float


_cached: tuple[float, DeepSeekBalance | None] | None = None


async def _read_balance(api_key: str) -> DeepSeekBalance | None:
    try:
        async with shared_session("deepseek", _BALANCE_POLICY) as session:
            async with session.get(
                _BALANCE_URL, headers={"Authorization": f"Bearer {api_key}"}
            ) as response:
                if response.status != 200:
                    return None
                data = await response.json()
        usd = sum(
            float(b.get("total_balance") or 0)
            for b in data.get("balance_infos") or []
            if b.get("currency") == "USD"
        )
        return DeepSeekBalance(available=bool(data.get("is_available")), usd=usd)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError) as e:
        logger.warning(f"Could not read the DeepSeek balance: {e!r}")
        return None


async def deepseek_balance() -> DeepSeekBalance | None:
    """The platform's DeepSeek balance, or None when it is not known."""
    global _cached
    if _cached and time.monotonic() - _cached[0] < _CACHE_SECONDS:
        return _cached[1]
    api_key = MANAGED_LLMS[DEEPSEEK_MODEL].api_key()
    balance = await _read_balance(api_key) if api_key else None
    _cached = (time.monotonic(), balance)
    return balance


def fallback_model() -> str | None:
    return next((m for m in FALLBACK_MODELS if MANAGED_LLMS[m].api_key()), None)


def fallback_client_settings() -> tuple[str, str, str] | None:
    """(model, api key, base URL) of the model a failing call moves to."""
    model = fallback_model()
    if model is None:
        return None
    llm = MANAGED_LLMS[model]
    return model, llm.api_key(), _BASE_URLS[llm.provider]


async def with_llm_fallback(
    config: EffectiveAIModelConfiguration,
) -> EffectiveAIModelConfiguration:
    """``config``, on the fallback model when it is on the platform's empty DeepSeek."""
    llm = config.llm
    if not (config.is_managed and llm is not None and llm.model == DEEPSEEK_MODEL):
        return config
    balance = await deepseek_balance()
    if balance is None or balance.available:
        return config
    model = fallback_model()
    if model is None:
        logger.error("DeepSeek balance is empty and there is no fallback model key")
        return config
    from api.services.configuration.managed import _llm_configuration

    logger.error(f"DeepSeek balance is empty: this call runs on {model}")
    return config.model_copy(update={"llm": _llm_configuration(model)})
