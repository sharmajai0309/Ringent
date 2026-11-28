"""Gym membership rules: dates, freeze allowance, expiry after a freeze, states, payments."""

from datetime import date

import pytest

from api.services.gym import rules as r

POLICY = r.FreezePolicy()  # 15 days, extends expiry, needs approval
TODAY = date(2026, 3, 1)


def test_plan_dates_are_inclusive():
    assert r.plan_end_date(date(2026, 1, 1), 30) == date(2026, 1, 30)
    assert r.plan_end_date(date(2026, 1, 1), 365) == date(2026, 12, 31)
    with pytest.raises(r.RuleError):
        r.plan_end_date(date(2026, 1, 1), 0)


def _check(starts, ends, used=0, allowance=15, policy=POLICY, today=TODAY):
    return r.validate_freeze(
        membership_starts_on=date(2026, 1, 1),
        membership_ends_on=date(2026, 12, 31),
        freeze_starts_on=starts,
        freeze_ends_on=ends,
        used_days=used,
        allowance_days=allowance,
        today=today,
        policy=policy,
    )


def test_a_freeze_counts_its_days_and_respects_the_allowance():
    assert _check(date(2026, 3, 10), date(2026, 3, 14)) == 5  # inclusive
    assert (
        _check(date(2026, 3, 10), date(2026, 3, 24), used=0) == 15
    )  # exactly the allowance
    with pytest.raises(r.RuleError, match="Only 10 freeze day"):
        _check(date(2026, 3, 10), date(2026, 3, 20), used=5)  # 11 days, 10 left
    with pytest.raises(r.RuleError, match="Only 0 freeze day"):
        _check(date(2026, 3, 10), date(2026, 3, 10), used=15)


def test_freeze_boundaries():
    with pytest.raises(r.RuleError):  # ends before it starts
        _check(date(2026, 3, 10), date(2026, 3, 9))
    with pytest.raises(r.RuleError):  # in the past
        _check(date(2026, 2, 28), date(2026, 3, 2))
    assert _check(TODAY, TODAY) == 1  # today is allowed
    with pytest.raises(r.RuleError):  # outside the membership
        _check(date(2026, 12, 30), date(2027, 1, 2))
    capped = r.FreezePolicy(max_days_per_freeze=7, min_days=3)
    with pytest.raises(r.RuleError):
        _check(date(2026, 3, 10), date(2026, 3, 11), policy=capped)  # below the minimum
    with pytest.raises(r.RuleError):
        _check(date(2026, 3, 10), date(2026, 3, 18), policy=capped)  # above the maximum
    assert _check(date(2026, 3, 10), date(2026, 3, 16), policy=capped) == 7


def test_the_plan_allowance_overrides_the_business_default():
    assert r.freeze_allowance(None, POLICY) == 15
    assert r.freeze_allowance(30, POLICY) == 30
    assert r.freeze_allowance(0, POLICY) == 0  # a plan can allow none


def test_expiry_moves_only_when_the_policy_extends_it():
    assert r.expiry_after_freeze(date(2026, 6, 30), 5, POLICY) == (date(2026, 7, 5), 5)
    no_extension = r.FreezePolicy(extend_expiry=False)
    assert r.expiry_after_freeze(date(2026, 6, 30), 5, no_extension) == (
        date(2026, 6, 30),
        0,
    )


def test_ending_a_freeze_early_gives_back_the_unused_days():
    # A 10-day freeze extended the expiry by 10; the member came back after 4 days.
    assert r.expiry_after_early_end(date(2026, 7, 10), 10, 10, 4, POLICY) == (
        date(2026, 7, 4),
        4,
    )
    # Ending "early" on the last day changes nothing.
    assert r.expiry_after_early_end(date(2026, 7, 10), 10, 10, 10, POLICY) == (
        date(2026, 7, 10),
        10,
    )
    no_extension = r.FreezePolicy(extend_expiry=False)
    assert r.expiry_after_early_end(date(2026, 7, 10), 0, 10, 4, no_extension) == (
        date(2026, 7, 10),
        0,
    )


@pytest.mark.parametrize(
    "status,starts,ends,hold,expected",
    [
        ("active", date(2026, 3, 1), date(2026, 4, 30), False, "active"),
        (
            "active",
            date(2026, 3, 1),
            date(2026, 3, 8),
            False,
            "expiring_soon",
        ),  # 7 days left
        ("active", date(2026, 3, 1), date(2026, 3, 9), False, "active"),  # 8 days left
        ("active", date(2026, 2, 1), date(2026, 2, 28), False, "expired"),
        (
            "active",
            date(2026, 3, 1),
            date(2026, 3, 1),
            False,
            "expiring_soon",
        ),  # last day
        ("active", date(2026, 3, 5), date(2026, 4, 5), False, "upcoming"),
        ("active", date(2026, 3, 1), date(2026, 4, 30), True, "on_hold"),
        ("frozen", date(2026, 3, 1), date(2026, 4, 30), False, "on_hold"),
        ("cancelled", date(2026, 3, 1), date(2026, 4, 30), True, "cancelled"),
    ],
)
def test_membership_state(status, starts, ends, hold, expected):
    assert (
        r.membership_state(
            status=status, starts_on=starts, ends_on=ends, today=TODAY, on_hold=hold
        )
        == expected
    )


@pytest.mark.parametrize(
    "price,discount,paid,expected",
    [
        (5000, 0, 0, "unpaid"),
        (5000, 0, 2000, "partial"),
        (5000, 0, 5000, "paid"),
        (5000, 500, 4500, "paid"),  # discount lowers what is due
        (5000, 500, 4000, "partial"),
        (None, 0, 0, "unpaid"),
        (0, 0, 0, "paid"),  # a free membership owes nothing
    ],
)
def test_payment_status(price, discount, paid, expected):
    assert r.payment_status(price, discount, paid) == expected


def test_policy_reads_business_settings_and_has_safe_defaults():
    assert r.FreezePolicy.from_settings(None) == r.FreezePolicy()
    custom = r.FreezePolicy.from_settings(
        {
            "freeze_policy": {
                "allowance_days": 30,
                "requires_approval": False,
                "extend_expiry": False,
            }
        }
    )
    assert (custom.allowance_days, custom.requires_approval, custom.extend_expiry) == (
        30,
        False,
        False,
    )
