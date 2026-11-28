"""spawn(): a fire-and-forget task is kept alive until done and its failure is logged."""

import asyncio
import gc

import pytest
from loguru import logger

from api.utils import background_tasks
from api.utils.background_tasks import cancel_all, running_count, spawn


@pytest.mark.asyncio
async def test_a_spawned_task_survives_garbage_collection_and_completes():
    done = asyncio.Event()
    results = []

    async def work():
        await asyncio.sleep(0.01)
        gc.collect()
        results.append("finished")
        done.set()

    spawn(work(), name="gc-check")  # the caller keeps no reference
    gc.collect()
    assert running_count() >= 1
    await asyncio.wait_for(done.wait(), 2)
    await asyncio.sleep(0)
    assert results == ["finished"]


@pytest.mark.asyncio
async def test_finished_tasks_are_forgotten():
    async def quick():
        return 1

    before = running_count()
    spawn(quick())
    for _ in range(5):
        await asyncio.sleep(0)
    assert running_count() == before


@pytest.mark.asyncio
async def test_a_failing_task_is_logged_with_its_name_and_does_not_raise():
    lines = []
    sink = logger.add(lines.append, level="ERROR")

    async def boom():
        raise RuntimeError("expected failure in test")

    try:
        spawn(boom(), name="boom-task")
        for _ in range(5):
            await asyncio.sleep(0)
    finally:
        logger.remove(sink)
    text = "".join(str(line) for line in lines)
    assert "boom-task" in text and "expected failure in test" in text


@pytest.mark.asyncio
async def test_cancellation_is_not_an_error():
    lines = []
    sink = logger.add(lines.append, level="ERROR")
    started = asyncio.Event()

    async def wait_forever():
        started.set()
        await asyncio.sleep(60)

    try:
        spawn(wait_forever(), name="cancelled-task")
        await started.wait()
        await cancel_all()
    finally:
        logger.remove(sink)
    assert running_count() == 0
    assert not lines


@pytest.mark.asyncio
async def test_many_tasks_are_all_tracked_and_cleaned_up():
    async def nap():
        await asyncio.sleep(0.01)

    for _ in range(200):
        spawn(nap())
    assert running_count() >= 200
    await asyncio.sleep(0.1)
    assert running_count() == 0
    assert background_tasks._running == set()
