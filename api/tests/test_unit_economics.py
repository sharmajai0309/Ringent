"""Guards for the financial model in scripts/finance/unit_economics.py (changes no price)."""

import importlib.util
from decimal import Decimal
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "unit_economics",
    Path(__file__).parents[2] / "scripts" / "finance" / "unit_economics.py",
)
ue = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ue)

AMOUNTS = [
    10000,
    49900,
    99900,
    100000,
    249900,
    250000,
    499900,
    500000,
    999900,
    1000000,
    2500000,
]


@pytest.mark.parametrize("amount", AMOUNTS)
def test_every_pack_keeps_a_margin_even_under_stress_cost_and_higher_fee(amount):
    # Stress = AI cost +30% and phone cost doubled; fee with GST on the fee.
    assert ue.pack(amount, ue.COST_SCENARIOS["stress"], ue.FEE_STRESS)[4] > Decimal(10)


@pytest.mark.parametrize("amount", AMOUNTS)
def test_every_pack_meets_the_owner_floor_at_owner_cost(amount):
    assert ue.pack(amount, ue.COST_SCENARIOS["owner 275"])[4] >= Decimal(30)


@pytest.mark.parametrize("price,minutes", [(1999, 350), (4999, 1000), (14999, 3000)])
def test_plans_meet_the_owner_floor_with_every_included_minute_used(price, minutes):
    assert ue.plan(price * 100, minutes, ue.COST_SCENARIOS["owner 275"])[2] >= Decimal(
        30
    )


def test_own_keys_price_covers_phone_cost_in_stress():
    net = ue.net_revenue(Decimal(ue.PRICE_BYOK))
    assert ue.margin(net, Decimal(80)) > Decimal(40)


def test_answered_calls_of_ten_seconds_or_more_are_profitable_but_one_second_is_not():
    # The second assertion records the open owner decision on a minimum call charge.
    assert all(ue.call_revenue(s) > ue.call_cost(s) for s in range(10, 601))
    assert ue.call_revenue(1) < ue.call_cost(1)
