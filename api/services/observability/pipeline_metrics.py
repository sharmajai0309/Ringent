"""Connect Pipecat's call-scoped observers to the runtime metrics instruments."""

import re

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ErrorFrame,
    FunctionCallCancelFrame,
    FunctionCallInProgressFrame,
    FunctionCallResultFrame,
    InterruptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed
from pipecat.observers.service_metrics_observer import ServiceMetricsObserver
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.processors.frame_processor import FrameDirection

from api.services.observability.metrics import get_runtime, valid_duration


def _service_label(processor: str) -> str:
    # Default Pipecat names are ClassName#123. Never export the instance number
    # or arbitrary application-supplied names (which can contain call/run IDs).
    match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*Service)(?:#\d+)?", processor)
    return match.group(1) if match else "custom"


_NS = 1e9
_MAX_OPEN_TOOL_CALLS = 256  # a leak guard; a call has a handful in flight at most


class VoiceMetricsObserver(BaseObserver):
    """Interruption latency, tool duration and provider errors from the frame flow.

    Runs on the observer queue, not in the audio path, and reads timestamps the
    pipeline already stamped on each push (monotonic), so a slow observer cannot
    skew a measurement.

    Interruption latency starts when the VAD confirms the caller speaking while
    the bot is audibly talking, and ends at the ``BotStoppedSpeakingFrame`` the
    output transport emits once it has dropped its queued audio for an
    ``InterruptionFrame``. It is not recorded when the bot stops on its own, or
    when interruptions are off and the bot keeps talking.
    """

    def __init__(self, runtime, conversation_type: str):
        super().__init__(observe_every_push=False)
        self._runtime = runtime
        self._attrs = {"conversation_type": conversation_type}
        self._bot_speaking = False
        self._interrupt_started: int | None = None
        self._interruption_seen = False
        self._tool_started: dict[str, int] = {}

    async def on_push_frame(self, data: FramePushed):
        frame = data.frame
        if isinstance(frame, ErrorFrame):
            self._count_error(frame)
            return
        if data.direction != FrameDirection.DOWNSTREAM:
            return

        if isinstance(frame, BotStartedSpeakingFrame):
            self._bot_speaking = True
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._bot_speaking = False
            started, seen = self._interrupt_started, self._interruption_seen
            self._interrupt_started, self._interruption_seen = None, False
            if started is not None and seen:
                seconds = (data.timestamp - started) / _NS
                if valid_duration(seconds):
                    self._runtime.interruption_latency.record(seconds, self._attrs)
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            if self._bot_speaking and self._interrupt_started is None:
                self._interrupt_started = data.timestamp
                self._interruption_seen = False
        elif isinstance(frame, InterruptionFrame):
            if self._interrupt_started is not None:
                self._interruption_seen = True
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            # They spoke and the bot did not yield: not an interruption.
            if not self._interruption_seen:
                self._interrupt_started = None
        elif isinstance(frame, FunctionCallInProgressFrame):
            if len(self._tool_started) < _MAX_OPEN_TOOL_CALLS:
                self._tool_started.setdefault(frame.tool_call_id, data.timestamp)
        elif isinstance(frame, FunctionCallResultFrame):
            started = self._tool_started.pop(frame.tool_call_id, None)
            if started is not None:
                seconds = (data.timestamp - started) / _NS
                if valid_duration(seconds):
                    self._runtime.tool_duration.record(seconds, self._attrs)
        elif isinstance(frame, FunctionCallCancelFrame):
            self._tool_started.pop(frame.tool_call_id, None)

    def _count_error(self, frame: ErrorFrame) -> None:
        processor = getattr(frame.processor, "name", "") or ""
        category = getattr(frame.category, "value", None) or "unknown"
        self._runtime.provider_errors.add(
            1,
            {
                "service": _service_label(processor),
                "category": category,
                **self._attrs,
            },
        )


def attach_pipeline_metrics(worker, *, conversation_type: str) -> None:
    runtime = get_runtime()
    if runtime is None:
        return

    # One observer on the call worker: AgentBridgeProcessor relays MetricsFrames
    # from all visits here. The upstream observer deduplicates each frame across
    # processor hops. Attaching again to child workers would double-count.
    observer = ServiceMetricsObserver()

    @observer.event_handler("on_service_latency")
    def on_latency(_observer, record):
        if valid_duration(record.seconds):
            runtime.ai_latency.record(
                record.seconds,
                {
                    "service": _service_label(record.processor),
                    "model": record.model or "unknown",
                    "kind": record.kind.value,
                    "conversation_type": conversation_type,
                },
            )

    worker.add_observer(observer)
    worker.add_observer(VoiceMetricsObserver(runtime, conversation_type))

    if conversation_type != "voice":
        return
    latency_observer = worker.user_bot_latency_observer
    if latency_observer is None:
        # Metrics must also work when trace/turn tracking is disabled.
        latency_observer = UserBotLatencyObserver()
        worker.add_observer(latency_observer)

    @latency_observer.event_handler("on_latency_measured")
    def on_response(_observer, seconds):
        if valid_duration(seconds):
            runtime.response_latency.record(seconds, {"kind": "user_to_bot"})

    @latency_observer.event_handler("on_first_bot_speech_latency")
    def on_greeting(_observer, seconds):
        if valid_duration(seconds):
            runtime.call_setup_latency.record(
                seconds,
                {
                    "stage": "client_connected_to_greeting",
                    "provider": "all",
                    "direction": "all",
                },
            )
