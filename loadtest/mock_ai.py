"""OpenAI-compatible stand-in for the LLM, transcription and speech APIs.

The load test points an organization's models (provider "openai" with a custom
base_url) at this server, so calls run the real pipeline — VAD, turn detection,
STT, LLM, TTS, WebRTC — without paying a provider or hitting its rate limits.
Delays imitate typical provider latency and can be tuned with env vars.

Run: uvicorn mock_ai:app --host 127.0.0.1 --port 9100
"""

import asyncio
import json
import math
import os
import time

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

LLM_TTFT_S = float(os.getenv("MOCK_LLM_TTFT_S", "0.4"))
LLM_TOKEN_GAP_S = float(os.getenv("MOCK_LLM_TOKEN_GAP_S", "0.02"))
STT_DELAY_S = float(os.getenv("MOCK_STT_DELAY_S", "0.3"))
TTS_DELAY_S = float(os.getenv("MOCK_TTS_DELAY_S", "0.2"))
REPLY = os.getenv(
    "MOCK_REPLY",
    "Ji bilkul, kal raat aath baje chaar logon ke liye table book kar deti hoon. "
    "Aapka naam bata dijiye?",
)
TRANSCRIPT = os.getenv(
    "MOCK_TRANSCRIPT", "Namaste, kal raat aath baje chaar logon ke liye table chahiye."
)
TTS_SAMPLE_RATE = 24000  # OpenAI's PCM output rate
TTS_SECONDS_PER_CHAR = 0.06
TTS_MAX_SECONDS = 6.0

app = FastAPI()


@app.get("/v1/models")
async def models():
    return {
        "object": "list",
        "data": [
            {"id": name, "object": "model", "owned_by": "mock"}
            for name in ("mock-llm", "mock-stt", "mock-tts")
        ],
    }


def _chunk(cid: str, created: int, model: str, delta: dict, finish: str | None) -> str:
    payload = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload)}\n\n"


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    model = body.get("model", "mock-llm")
    await asyncio.sleep(LLM_TTFT_S)
    usage = {"prompt_tokens": 500, "completion_tokens": 30, "total_tokens": 530}

    if not body.get("stream"):
        return JSONResponse(
            {
                "id": "chatcmpl-mock",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": REPLY},
                        "finish_reason": "stop",
                    }
                ],
                "usage": usage,
            }
        )

    include_usage = bool((body.get("stream_options") or {}).get("include_usage"))

    async def stream():
        cid, created = "chatcmpl-mock", int(time.time())
        yield _chunk(cid, created, model, {"role": "assistant", "content": ""}, None)
        for word in REPLY.split(" "):
            yield _chunk(cid, created, model, {"content": word + " "}, None)
            await asyncio.sleep(LLM_TOKEN_GAP_S)
        yield _chunk(cid, created, model, {}, "stop")
        if include_usage:
            tail = {
                "id": cid,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [],
                "usage": usage,
            }
            yield f"data: {json.dumps(tail)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/v1/audio/transcriptions")
async def transcriptions(request: Request):
    await request.body()  # multipart upload; the content isn't inspected
    await asyncio.sleep(STT_DELAY_S)
    return {"text": TRANSCRIPT, "language": "hindi", "duration": 3.0, "segments": []}


def _speech_pcm(text: str) -> bytes:
    """Speech-length audio: a soft tone with a syllable-rate envelope."""
    seconds = min(TTS_MAX_SECONDS, max(0.5, len(text) * TTS_SECONDS_PER_CHAR))
    t = np.arange(int(TTS_SAMPLE_RATE * seconds)) / TTS_SAMPLE_RATE
    envelope = 0.5 + 0.5 * np.abs(np.sin(2 * math.pi * 3.0 * t))
    wave = 0.2 * envelope * np.sin(2 * math.pi * 220 * t)
    return (wave * 32767).astype(np.int16).tobytes()


@app.post("/v1/audio/speech")
async def speech(request: Request):
    body = await request.json()
    await asyncio.sleep(TTS_DELAY_S)
    pcm = _speech_pcm(str(body.get("input", "")))
    if body.get("response_format", "pcm") != "pcm":
        return Response(content=pcm, media_type="application/octet-stream")

    async def stream():
        step = TTS_SAMPLE_RATE // 10 * 2  # 100 ms of 16-bit audio
        for i in range(0, len(pcm), step):
            yield pcm[i : i + step]

    return StreamingResponse(stream(), media_type="audio/pcm")
