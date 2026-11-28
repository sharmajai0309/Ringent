"""One simulated website-widget caller.

A caller does what the embed widget does: POST /public/embed/init with the
embed token, opens the public signaling WebSocket, and makes a WebRTC call with
aiortc. It speaks a recorded utterance at the start of every turn period and
measures how the call went.
"""

import asyncio
import fractions
import time
import uuid
import wave
from dataclasses import asdict, dataclass, field

import aiohttp
import av
import numpy as np
from aiortc import MediaStreamTrack, RTCPeerConnection, RTCSessionDescription

RTC_RATE = 48000
FRAME_SAMPLES = 960  # 20 ms at 48 kHz
SILENCE_RMS = 200  # int16 RMS below this counts as silence


def load_speech(path: str) -> np.ndarray:
    """Read a 16-bit WAV and resample it to mono 48 kHz."""
    with wave.open(path, "rb") as wav:
        if wav.getsampwidth() != 2:
            raise ValueError(f"{path} must be 16-bit PCM")
        channels, rate = wav.getnchannels(), wav.getframerate()
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1).astype(np.int16)
    if rate != RTC_RATE:
        src = np.arange(len(pcm)) / rate
        dst = np.arange(int(len(pcm) * RTC_RATE / rate)) / RTC_RATE
        pcm = np.interp(dst, src, pcm).astype(np.int16)
    return pcm


class TurnTakingTrack(MediaStreamTrack):
    """Microphone stand-in: the utterance, then silence until the next turn."""

    kind = "audio"

    def __init__(self, speech: np.ndarray, turn_period_s: float):
        super().__init__()
        cycle = max(len(speech), int(turn_period_s * RTC_RATE))
        self._cycle = np.zeros(cycle, dtype=np.int16)
        self._cycle[: len(speech)] = speech
        self._pos = 0
        self._pts = 0
        self._start: float | None = None

    async def recv(self) -> av.AudioFrame:
        if self._start is None:
            self._start = time.monotonic()
        delay = self._start + self._pts / RTC_RATE - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        end = self._pos + FRAME_SAMPLES
        if end <= len(self._cycle):
            chunk = self._cycle[self._pos : end]
        else:
            chunk = np.concatenate(
                [self._cycle[self._pos :], self._cycle[: end - len(self._cycle)]]
            )
        self._pos = end % len(self._cycle)
        frame = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = RTC_RATE
        frame.pts = self._pts
        frame.time_base = fractions.Fraction(1, RTC_RATE)
        self._pts += FRAME_SAMPLES
        return frame


@dataclass
class CallResult:
    index: int
    ok: bool = False
    error: str | None = None
    workflow_run_id: int | None = None
    init_s: float | None = None  # embed init request
    answer_s: float | None = None  # offer sent -> answer received
    connected_s: float | None = None  # call start -> WebRTC connected
    first_bot_audio_s: float | None = None  # connected -> first non-silent bot audio
    bot_audio_s: float = 0.0  # seconds of non-silent bot audio received
    duration_s: float = 0.0
    events: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


async def _receive_audio(track, result: CallResult, connected_at: dict) -> None:
    while True:
        try:
            frame = await track.recv()
        except Exception:
            return
        samples = frame.to_ndarray().astype(np.float64)
        if samples.size and np.sqrt(np.mean(samples**2)) > SILENCE_RMS:
            result.bot_audio_s += frame.samples / frame.sample_rate
            if result.first_bot_audio_s is None and "t" in connected_at:
                result.first_bot_audio_s = time.monotonic() - connected_at["t"]


async def run_call(
    index: int,
    api: str,
    embed_token: str,
    speech: np.ndarray,
    call_seconds: float,
    turn_period_s: float,
    origin: str = "http://localhost",
) -> CallResult:
    """Make one call and hold it for ``call_seconds``."""
    result = CallResult(index=index)
    started = time.monotonic()
    pc = RTCPeerConnection()
    receivers: list[asyncio.Task] = []
    connected_at: dict = {}
    connected = asyncio.Event()

    @pc.on("connectionstatechange")
    async def _on_state() -> None:
        result.events.append(pc.connectionState)
        if pc.connectionState == "connected" and "t" not in connected_at:
            connected_at["t"] = time.monotonic()
            result.connected_s = connected_at["t"] - started
            connected.set()

    @pc.on("track")
    def _on_track(track) -> None:
        if track.kind == "audio":
            receivers.append(asyncio.create_task(_receive_audio(track, result, connected_at)))

    try:
        async with aiohttp.ClientSession() as http:
            t0 = time.monotonic()
            async with http.post(
                f"{api}/api/v1/public/embed/init",
                json={"token": embed_token},
                headers={"Origin": origin},
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"embed init {resp.status}: {(await resp.text())[:200]}")
                init = await resp.json()
            result.init_s = time.monotonic() - t0
            result.workflow_run_id = init.get("workflow_run_id")

            ws_url = api.replace("http", "ws", 1) + (
                f"/api/v1/ws/public/signaling/{init['session_token']}"
            )
            async with http.ws_connect(ws_url, heartbeat=20) as ws:
                pc.addTrack(TurnTakingTrack(speech, turn_period_s))
                offer = await pc.createOffer()
                await pc.setLocalDescription(offer)
                t1 = time.monotonic()
                await ws.send_json(
                    {
                        "type": "offer",
                        "payload": {
                            "pc_id": str(uuid.uuid4()),
                            "sdp": pc.localDescription.sdp,
                            "type": pc.localDescription.type,
                        },
                    }
                )
                while True:
                    msg = await asyncio.wait_for(ws.receive_json(), timeout=30)
                    if msg.get("type") == "answer":
                        payload = msg["payload"]
                        await pc.setRemoteDescription(
                            RTCSessionDescription(sdp=payload["sdp"], type=payload["type"])
                        )
                        result.answer_s = time.monotonic() - t1
                        break
                    if msg.get("type") == "error":
                        raise RuntimeError(f"signaling error: {msg.get('payload')}")

                await asyncio.wait_for(connected.wait(), timeout=30)
                remaining = call_seconds - (time.monotonic() - started)
                if remaining > 0:
                    await asyncio.sleep(remaining)
        result.ok = result.first_bot_audio_s is not None
        if not result.ok:
            result.error = "no bot audio received"
    except Exception as e:  # noqa: BLE001 - every failure is a result, not a crash
        result.error = f"{type(e).__name__}: {e}"[:300]
    finally:
        for task in receivers:
            task.cancel()
        await pc.close()
        result.duration_s = time.monotonic() - started
    return result
