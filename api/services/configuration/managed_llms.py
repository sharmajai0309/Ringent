"""The language models a Ringent-managed organization can choose from.

Data only, so the request schema can validate a choice without importing the
provider configuration classes. Each model names the provider it is served by
and the environment variable that holds the platform's key for it. A model is
offered only when that key is set (see ``managed.managed_options``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ManagedLLM:
    model: str
    provider: str  # "groq" | "openai" | "openrouter"
    # Environment variables to read the key from, first one set wins. A second
    # name is only a legacy spelling that is still accepted.
    key_env: tuple[str, ...]
    base_url: str = ""  # for an OpenAI-compatible endpoint that is not OpenAI

    def api_key(self) -> str:
        for name in self.key_env:
            value = os.getenv(name, "").strip()
            if value:
                return value
        return ""


MANAGED_LLMS: dict[str, ManagedLLM] = {
    llm.model: llm
    for llm in (
        ManagedLLM("openai/gpt-oss-120b", "groq", ("MANAGED_GROQ_API_KEY",)),
        ManagedLLM("openai/gpt-oss-20b", "groq", ("MANAGED_GROQ_API_KEY",)),
        ManagedLLM("gpt-4.1-mini", "openai", ("MANAGED_OPENAI_API_KEY",)),
        ManagedLLM(
            "deepseek-chat",
            "openai",
            ("MANAGED_DEEPSEEK_API_KEY",),
            base_url="https://api.deepseek.com/v1",
        ),
        ManagedLLM(
            "openai/gpt-4o-mini",
            "openrouter",
            (
                "MANAGED_OPENROUTER_API_KEY",
                "MANAGED_GPT_4o_API_KEY_openrouter",  # legacy spelling
            ),
        ),
        ManagedLLM(
            "openai/gpt-4o",
            "openrouter",
            (
                "MANAGED_OPENROUTER_API_KEY",
                "MANAGED_GPT_4o_API_KEY_openrouter",  # legacy spelling
            ),
        ),
    )
}
MANAGED_LLM_MODELS = tuple(MANAGED_LLMS)
