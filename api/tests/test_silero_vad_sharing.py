"""The Silero ONNX session is shared per process; each call keeps its own VAD state."""

import asyncio
import pathlib
import threading
import time

import numpy as np
import onnxruntime
import pytest
from pipecat.audio.vad import silero
from pipecat.audio.vad.silero import SileroOnnxModel, SileroVADAnalyzer

REAL_SESSION = onnxruntime.InferenceSession


@pytest.fixture(autouse=True)
def cold_cache(monkeypatch):
    """Every test starts with no session loaded, and counts the ones it creates."""
    monkeypatch.setattr(silero, "_SESSIONS", {})
    created = []

    def counting(*args, **kwargs):
        created.append(threading.get_ident())
        return REAL_SESSION(*args, **kwargs)

    monkeypatch.setattr(onnxruntime, "InferenceSession", counting)
    return created


def analyzer(rate: int = 16000) -> SileroVADAnalyzer:
    a = SileroVADAnalyzer(sample_rate=rate)
    a.set_sample_rate(rate)
    return a


def speech_like(n: int = 40, seed: int = 7) -> list[bytes]:
    """Deterministic frames: silence, then loud noise, then silence (noise is not speech to Silero)."""
    rng = np.random.default_rng(seed)
    frames = []
    for i in range(n):
        amp = 0 if i < 10 or i >= 30 else 9000
        frames.append((rng.standard_normal(512) * amp).astype(np.int16).tobytes())
    return frames


def confidences(a: SileroVADAnalyzer, frames: list[bytes]) -> list[float]:
    return [float(np.ravel(a.voice_confidence(f))[0]) for f in frames]


def test_repeated_creation_loads_the_session_once(cold_cache):
    analyzers = [analyzer() for _ in range(10)]
    assert len(cold_cache) == 1
    assert len({id(a._model.session) for a in analyzers}) == 1


def test_concurrent_first_calls_load_the_session_once(cold_cache, monkeypatch):
    def slow(*args, **kwargs):
        cold_cache.append(threading.get_ident())
        time.sleep(0.05)  # widens the race window; a missing lock would load many times
        return REAL_SESSION(*args, **kwargs)

    monkeypatch.setattr(onnxruntime, "InferenceSession", slow)
    barrier = threading.Barrier(16)
    results = []

    def worker():
        barrier.wait()
        results.append(analyzer())

    threads = [threading.Thread(target=worker) for _ in range(16)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert len(results) == 16
    assert len(cold_cache) == 1
    assert len({id(a._model.session) for a in results}) == 1


def test_each_call_gets_its_own_analyzer_and_state():
    a, b = analyzer(), analyzer()
    assert a is not b
    assert a._model is not b._model
    assert a._model._state is not b._model._state
    assert a._model.session is b._model.session  # the only shared object


def test_audio_on_one_call_does_not_touch_another():
    a, b = analyzer(), analyzer()
    before = b._model._state.copy()
    confidences(a, speech_like())
    assert a._model._state.any()
    assert np.array_equal(b._model._state, before)
    assert not b._model._state.any()


def test_resetting_one_call_does_not_reset_another():
    a, b = analyzer(), analyzer()
    confidences(a, speech_like(20))
    confidences(b, speech_like(20, seed=9))
    b_state = b._model._state.copy()
    a._model.reset_states()
    assert not a._model._state.any()
    assert np.array_equal(b._model._state, b_state)


def test_interleaved_calls_match_calls_run_alone():
    frames_a, frames_b = speech_like(seed=1), speech_like(seed=2)
    alone_a = confidences(analyzer(), frames_a)
    alone_b = confidences(analyzer(), frames_b)

    a, b = analyzer(), analyzer()
    out_a, out_b = [], []
    for fa, fb in zip(frames_a, frames_b, strict=True):
        out_a.append(float(np.ravel(a.voice_confidence(fa))[0]))
        out_b.append(float(np.ravel(b.voice_confidence(fb))[0]))
    assert out_a == alone_a
    assert out_b == alone_b


def test_threads_sharing_the_session_get_the_same_answers():
    frames = [speech_like(seed=s) for s in range(8)]
    expected = [confidences(analyzer(), f) for f in frames]
    got = [None] * 8

    def run(i):
        got[i] = confidences(analyzer(), frames[i])

    threads = [threading.Thread(target=run, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert got == expected


def test_output_matches_a_private_session():
    """Same numbers as the old behaviour, where every call built its own session."""
    frames = speech_like()
    shared = confidences(analyzer(), frames)

    private = analyzer()
    private._model.session = REAL_SESSION(
        silero._model_file_path(), providers=["CPUExecutionProvider"]
    )
    assert confidences(private, frames) == shared
    assert len(set(shared)) > 10  # real model output, not a constant


def test_8khz_calls_work_next_to_16khz_calls():
    a, b = analyzer(16000), analyzer(8000)
    assert (
        float(np.ravel(a.voice_confidence(np.zeros(512, np.int16).tobytes()))[0]) < 0.5
    )
    assert (
        float(np.ravel(b.voice_confidence(np.zeros(256, np.int16).tobytes()))[0]) < 0.5
    )
    assert a._model.session is b._model.session


def test_failed_load_raises_and_caches_nothing(cold_cache, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("cannot load model")

    monkeypatch.setattr(onnxruntime, "InferenceSession", broken)
    with pytest.raises(RuntimeError, match="cannot load model"):
        SileroVADAnalyzer(sample_rate=16000)
    assert silero._SESSIONS == {}

    # the next call, once the problem is gone, loads normally
    monkeypatch.setattr(
        onnxruntime,
        "InferenceSession",
        lambda *a, **k: cold_cache.append(1) or REAL_SESSION(*a, **k),
    )
    analyzer()
    assert len(silero._SESSIONS) == 1


def test_a_failed_load_does_not_leave_the_lock_held(monkeypatch):
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("first attempt fails")
        return REAL_SESSION(*args, **kwargs)

    monkeypatch.setattr(onnxruntime, "InferenceSession", flaky)
    with pytest.raises(RuntimeError):
        analyzer()
    done = []
    t = threading.Thread(target=lambda: done.append(analyzer()))
    t.start()
    t.join(timeout=10)
    assert done, "second attempt hung: the lock was not released"


def test_preload_makes_later_calls_free(cold_cache):
    silero.preload_silero_session()
    assert len(cold_cache) == 1
    for _ in range(5):
        analyzer()
    assert len(cold_cache) == 1


def test_preload_failure_raises_and_caches_nothing(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no model")

    monkeypatch.setattr(onnxruntime, "InferenceSession", broken)
    with pytest.raises(RuntimeError, match="no model"):
        silero.preload_silero_session()
    assert silero._SESSIONS == {}


def test_preload_works_from_a_worker_thread():
    asyncio.run(asyncio.to_thread(silero.preload_silero_session))
    assert len(silero._SESSIONS) == 1


def test_app_startup_preloads_in_a_thread():
    """api/app.py must not call the loader on the event loop itself."""
    source = pathlib.Path(__file__).resolve().parents[1].joinpath("app.py").read_text()
    assert "await asyncio.to_thread(preload_silero_session)" in source


@pytest.mark.asyncio
async def test_cleanup_of_one_call_leaves_the_shared_session_working():
    a, b = analyzer(), analyzer()
    await a.cleanup()
    assert len(silero._SESSIONS) == 1
    assert (
        float(np.ravel(b.voice_confidence(np.zeros(512, np.int16).tobytes()))[0]) < 0.5
    )
    await b.cleanup()
    c = analyzer()  # a later call still works after both earlier calls ended
    assert c._model.session is next(iter(silero._SESSIONS.values()))


def test_onnx_model_wrapper_uses_the_cache_directly(cold_cache):
    path = silero._model_file_path()
    m1, m2 = SileroOnnxModel(path), SileroOnnxModel(path)
    assert m1.session is m2.session
    assert len(cold_cache) == 1
