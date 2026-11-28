"""A call must end even when recording its outcome fails.

The engine marks the call disposed before it settles status, disposition and
agents. If that work raises and no terminal frame follows, nothing can retry
the shutdown and the line stays open holding its concurrency slot.
"""

from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import CancelFrame, EndFrame

from api.services.workflow.pipecat_engine import PipecatEngine


def _engine(outcome: AsyncMock) -> PipecatEngine:
    engine = object.__new__(PipecatEngine)
    engine._call_disposed = False
    engine._gathered_context = {}
    engine._record_call_outcome = outcome
    engine.__dict__["_call_worker"] = AsyncMock()
    return engine


@pytest.mark.parametrize("abort, frame_type", [(False, EndFrame), (True, CancelFrame)])
async def test_terminal_frame_is_queued_when_recording_the_outcome_fails(
    abort, frame_type
):
    engine = _engine(AsyncMock(side_effect=RuntimeError("llm provider down")))

    await engine._end_call("user_hangup", abort_immediately=abort)

    (frame,), _ = engine.call_worker.queue_frame.await_args
    assert isinstance(frame, frame_type)
    assert engine.is_call_disposed()


async def test_second_end_call_does_nothing():
    engine = _engine(AsyncMock())

    await engine._end_call("user_hangup")
    await engine._end_call("user_hangup")

    engine._record_call_outcome.assert_awaited_once()
    engine.call_worker.queue_frame.assert_awaited_once()
