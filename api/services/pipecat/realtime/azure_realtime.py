"""Azure authentication and transport with Ringent's OpenAI realtime behavior."""

from api.services.pipecat.realtime.openai_realtime import (
    RingentOpenAIRealtimeLLMService,
)
from pipecat.services.azure.realtime.llm import AzureRealtimeLLMService


class RingentAzureRealtimeLLMService(
    RingentOpenAIRealtimeLLMService, AzureRealtimeLLMService
):
    """Share OpenAI conversation handling while retaining Azure's constructor."""
