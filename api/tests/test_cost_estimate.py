"""scripts/cost_estimate.py: arithmetic is exact, and it refuses to guess a price."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/cost_estimate.py"
spec = importlib.util.spec_from_file_location("cost_estimate", SCRIPT)
cost = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cost)

BASE = dict(
    calls_per_day=100,
    minutes_per_call=2,
    carrier_per_minute=0.01,
    stt_per_minute=0.005,
    tts_per_1k_chars=0.02,
    chars_per_minute=500,
    llm_input_per_1m_tokens=1.0,
    llm_output_per_1m_tokens=4.0,
    llm_input_tokens_per_minute=1000,
    llm_output_tokens_per_minute=200,
)


def test_the_arithmetic():
    result = cost.estimate(BASE)
    # tts: 500 chars = 0.5k x 0.02 = 0.01 ; llm: (1000x1 + 200x4) / 1e6 = 0.0018
    assert result["per_minute"] == {
        "carrier": 0.01,
        "stt": 0.005,
        "tts": 0.01,
        "llm": 0.0018,
    }
    assert result["total_per_minute"] == pytest.approx(0.0268)
    assert result["per_call"] == pytest.approx(0.0536)
    assert result["billable_minutes_per_day"] == 200
    assert result["per_day"] == pytest.approx(5.36)
    assert result["per_30_days"] == pytest.approx(160.8)


def test_it_is_labelled_an_estimate_and_echoes_every_input():
    result = cost.estimate(BASE)
    assert "not measured" in result["kind"]
    assert result["inputs"]["carrier_per_minute"] == 0.01


@pytest.mark.parametrize("name", cost.REQUIRED)
def test_a_missing_input_is_refused_not_defaulted(name):
    values = {k: v for k, v in BASE.items() if k != name}
    with pytest.raises(ValueError, match=name):
        cost.estimate(values)


def test_negative_numbers_are_refused():
    with pytest.raises(ValueError, match="negative"):
        cost.estimate({**BASE, "stt_per_minute": -1})


def test_the_command_line_exits_2_without_prices(capsys):
    import sys

    argv = sys.argv
    sys.argv = ["cost_estimate.py", "--calls-per-day", "10"]
    try:
        assert cost.main() == 2
    finally:
        sys.argv = argv
    assert "cannot estimate" in capsys.readouterr().err
