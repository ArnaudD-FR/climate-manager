"""Tests for schedule.py — pure Python schedule evaluation functions.

No hass fixture needed. Functions accept datetime objects directly.
Tests:
- evaluate_schedule: finds active period for current time (SCHED-01..04)
- validate_daily_program: rejects missing/unknown day keys (D-01)
- resolve_presence: PERSON-01 through PERSON-05 modes
- resolve_presence: even/odd week selection (SCHED-02, SCHED-03)
- compute_occupied_temp: PERSON-07/08/09 occupied window and gap-fill
"""

import datetime

import pytest


from custom_components.climate_manager.schedule import (
    ALL_DAYS,
    DAY_TO_WEEKDAY,
    WEEKDAY_TO_DAY,
    compute_occupied_temp,
    evaluate_schedule,
    household_setback,
    next_arrival,
    next_increase_with_absences,
    next_setpoint_increase_at,
    presence_override,
    resolve_presence,
    validate_daily_program,
    validate_presence_periods,
)
from custom_components.climate_manager.const import (
    DEFAULT_PERIOD_TEMPERATURES,
    PERIOD_FROST_PROTECTION,
    PERIOD_REDUCED,
    PERIOD_NORMAL,
    PERIOD_COMFORT,
    PRESENCE_AUTOMATIC,
    PRESENCE_PRESENT,
    PRESENCE_ABSENT,
    PRESENCE_HA,
)

# ---------------------------------------------------------------------------
# Module-level fixture constants (per-day dict schema — D-01)
# ---------------------------------------------------------------------------

# Standard weekday program: Mon–Fri with Normal/Reduced, Sat–Sun with Comfort
WEEKDAY_PROGRAM: dict = {
    "mon": [
        {"start": "07:00", "mode": "normal"},
        {"start": "22:00", "mode": "reduced"},
    ],
    "tue": [
        {"start": "07:00", "mode": "normal"},
        {"start": "22:00", "mode": "reduced"},
    ],
    "wed": [
        {"start": "07:00", "mode": "normal"},
        {"start": "22:00", "mode": "reduced"},
    ],
    "thu": [
        {"start": "07:00", "mode": "normal"},
        {"start": "22:00", "mode": "reduced"},
    ],
    "fri": [
        {"start": "07:00", "mode": "normal"},
        {"start": "22:00", "mode": "reduced"},
    ],
    "sat": [
        {"start": "08:00", "mode": "comfort"},
        {"start": "23:00", "mode": "reduced"},
    ],
    "sun": [
        {"start": "08:00", "mode": "comfort"},
        {"start": "23:00", "mode": "reduced"},
    ],
}

# Full 7-day program used for compute_occupied_temp tests
# Schedule: 00:00 frost, 07:00 normal, 12:00 reduced, 14:00 comfort, 22:00 reduced
FULL_WEEK_PROGRAM: dict = {
    day: [
        {"start": "00:00", "mode": "frost_protection"},
        {"start": "07:00", "mode": "normal"},
        {"start": "12:00", "mode": "reduced"},
        {"start": "14:00", "mode": "comfort"},
        {"start": "22:00", "mode": "reduced"},
    ]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}

# Presence schedule: Mon–Fri present 08:00–22:00, absent otherwise; Sat–Sun absent
PERSON_SCHEDULE: dict = {
    "mon": [
        {"start": "00:00", "state": "absent"},
        {"start": "08:00", "state": "present"},
        {"start": "22:00", "state": "absent"},
    ],
    "tue": [
        {"start": "00:00", "state": "absent"},
        {"start": "08:00", "state": "present"},
        {"start": "22:00", "state": "absent"},
    ],
    "wed": [
        {"start": "00:00", "state": "absent"},
        {"start": "08:00", "state": "present"},
        {"start": "22:00", "state": "absent"},
    ],
    "thu": [
        {"start": "00:00", "state": "absent"},
        {"start": "08:00", "state": "present"},
        {"start": "22:00", "state": "absent"},
    ],
    "fri": [
        {"start": "00:00", "state": "absent"},
        {"start": "08:00", "state": "present"},
        {"start": "22:00", "state": "absent"},
    ],
    "sat": [{"start": "00:00", "state": "absent"}],
    "sun": [{"start": "00:00", "state": "absent"}],
}

# All-days-present schedule for even_odd tests (SCHED-02)
ALWAYS_PRESENT_SCHEDULE: dict = {
    day: [{"start": "00:00", "state": "present"}] for day in ALL_DAYS
}

# All-days-absent schedule for even_odd tests (SCHED-02)
ALWAYS_ABSENT_SCHEDULE: dict = {
    day: [{"start": "00:00", "state": "absent"}] for day in ALL_DAYS
}

# Default period temperatures (from const.py DEFAULT_PERIOD_TEMPERATURES)
TEMPS = DEFAULT_PERIOD_TEMPERATURES


# ---------------------------------------------------------------------------
# evaluate_schedule tests
# ---------------------------------------------------------------------------


def test_evaluate_schedule_returns_normal_at_0830_monday():
    """Monday 08:30 with a weekday program that starts at 07:00 normal → normal."""
    now = datetime.datetime(
        2026, 1, 5, 8, 30, tzinfo=datetime.timezone.utc
    )  # Monday
    assert now.weekday() == 0  # Sanity check: this is Monday
    result = evaluate_schedule(WEEKDAY_PROGRAM, now)
    assert result == PERIOD_NORMAL


def test_evaluate_schedule_boundary_at_exact_start_time_pitfall4():
    """Pitfall 4 regression: at exactly 07:00 the period boundary is inclusive (>=).

    The period defined as {"start": "07:00", "mode": "normal"} must be active
    at exactly 07:00:00 — not one minute later.
    """
    now = datetime.datetime(
        2026, 1, 5, 7, 0, tzinfo=datetime.timezone.utc
    )  # Monday 07:00
    result = evaluate_schedule(WEEKDAY_PROGRAM, now)
    assert result == PERIOD_NORMAL, (
        "Period boundary must use >= so 07:00 exact returns normal, not the prior mode"
    )


def test_evaluate_schedule_before_first_period_returns_frost_protection():
    """Before the first period of the day → PERIOD_FROST_PROTECTION."""
    now = datetime.datetime(
        2026, 1, 5, 6, 59, tzinfo=datetime.timezone.utc
    )  # Monday 06:59
    result = evaluate_schedule(WEEKDAY_PROGRAM, now)
    assert result == PERIOD_FROST_PROTECTION


def test_evaluate_schedule_returns_reduced_at_2200():
    """At exactly 22:00 on a weekday → reduced period (>=, Pitfall 4)."""
    now = datetime.datetime(
        2026, 1, 5, 22, 0, tzinfo=datetime.timezone.utc
    )  # Monday 22:00
    result = evaluate_schedule(WEEKDAY_PROGRAM, now)
    assert result == PERIOD_REDUCED


def test_evaluate_schedule_weekend_uses_correct_group():
    """Saturday should resolve from the sat key, not the weekday keys."""
    now = datetime.datetime(
        2026, 1, 10, 10, 0, tzinfo=datetime.timezone.utc
    )  # Saturday
    assert now.weekday() == 5  # Sanity check: Saturday
    result = evaluate_schedule(WEEKDAY_PROGRAM, now)
    assert result == PERIOD_COMFORT


def test_evaluate_schedule_missing_day_key_returns_frost_protection():
    """If the per-day dict has no entry for today → PERIOD_FROST_PROTECTION (SCHED-03 fallback)."""
    # Only Monday is covered
    partial_program = {
        "mon": [{"start": "07:00", "mode": "normal"}],
    }
    now = datetime.datetime(
        2026, 1, 6, 10, 0, tzinfo=datetime.timezone.utc
    )  # Tuesday
    result = evaluate_schedule(partial_program, now)
    assert result == PERIOD_FROST_PROTECTION


def test_evaluate_schedule_empty_daily_program_returns_frost_protection():
    """Empty per-day dict (all days []) → PERIOD_FROST_PROTECTION."""
    empty_program = {
        d: [] for d in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    }
    now = datetime.datetime(2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc)
    result = evaluate_schedule(empty_program, now)
    assert result == PERIOD_FROST_PROTECTION


# ---------------------------------------------------------------------------
# validate_daily_program tests (D-01)
# ---------------------------------------------------------------------------


def test_validate_daily_program_valid_full_week():
    """A per-day dict with all 7 day keys → (True, '')."""
    ok, msg = validate_daily_program(WEEKDAY_PROGRAM)
    assert ok is True
    assert msg == ""


def test_validate_daily_program_missing_day_returns_false():
    """A dict missing 'sun' → (False, message naming sun)."""
    program_missing_sun = {
        d: [] for d in ["mon", "tue", "wed", "thu", "fri", "sat"]
    }
    ok, msg = validate_daily_program(program_missing_sun)
    assert ok is False
    assert "sun" in msg or "Missing" in msg


def test_validate_daily_program_unknown_day_key_returns_false():
    """A dict with an unknown key 'xyz' → (False, message naming xyz)."""
    program_bad = {
        d: [] for d in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    }
    program_bad["xyz"] = []
    ok, msg = validate_daily_program(program_bad)
    assert ok is False
    assert "xyz" in msg or "Unknown" in msg


def test_validate_daily_program_empty_dict_returns_false():
    """Empty dict → all 7 days missing → (False, ...)."""
    ok, msg = validate_daily_program({})
    assert ok is False
    assert "Missing" in msg


def test_validate_daily_program_all_empty_lists_valid():
    """Dict with all 7 day keys and empty lists is valid."""
    program_empty = {
        d: [] for d in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    }
    ok, msg = validate_daily_program(program_empty)
    assert ok is True
    assert msg == ""


def test_validate_daily_program_missing_and_unknown_returns_false():
    """Dict missing 'sun' but has 'xyz' → (False, both in message)."""
    program = {d: [] for d in ["mon", "tue", "wed", "thu", "fri", "sat"]}
    program["xyz"] = []
    ok, msg = validate_daily_program(program)
    assert ok is False


# ---------------------------------------------------------------------------
# resolve_presence tests (PERSON-01 through PERSON-05)
# ---------------------------------------------------------------------------


def test_resolve_presence_present_mode_always_true():
    """PERSON-02: mode 'present' → True regardless of time."""
    config = {"mode": PRESENCE_PRESENT}
    now = datetime.datetime(
        2026, 1, 5, 3, 0, tzinfo=datetime.timezone.utc
    )  # Monday 03:00
    assert resolve_presence(config, now) is True


def test_resolve_presence_absent_mode_always_false():
    """PERSON-03: mode 'absent' → False regardless of time."""
    config = {"mode": PRESENCE_ABSENT}
    now = datetime.datetime(
        2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc
    )  # Monday noon
    assert resolve_presence(config, now) is False


def test_resolve_presence_automatic_empty_schedule_returns_false():
    """PERSON-05: automatic mode + empty schedule dict → False (absent by default)."""
    config = {"mode": PRESENCE_AUTOMATIC, "schedule": {}}
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    assert resolve_presence(config, now) is False


def test_resolve_presence_automatic_no_schedule_key_returns_false():
    """PERSON-05: automatic mode + no schedule key → False."""
    config = {"mode": PRESENCE_AUTOMATIC}
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    assert resolve_presence(config, now) is False


def test_resolve_presence_automatic_missing_mode_defaults_to_automatic():
    """Missing 'mode' key defaults to automatic behavior."""
    config = {"schedule": {}}
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    # No mode key → defaults to automatic → empty schedule → False
    assert resolve_presence(config, now) is False


def test_resolve_presence_automatic_during_present_period():
    """PERSON-04: automatic mode, schedule says present at current time → True."""
    config = {"mode": PRESENCE_AUTOMATIC, "schedule": PERSON_SCHEDULE}
    now = datetime.datetime(
        2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc
    )  # Monday 10:00
    assert resolve_presence(config, now) is True


def test_resolve_presence_automatic_during_absent_period():
    """PERSON-04: automatic mode, schedule says absent at current time → False."""
    config = {"mode": PRESENCE_AUTOMATIC, "schedule": PERSON_SCHEDULE}
    now = datetime.datetime(
        2026, 1, 5, 6, 0, tzinfo=datetime.timezone.utc
    )  # Monday 06:00
    assert resolve_presence(config, now) is False


def test_resolve_presence_automatic_missing_day_in_schedule_returns_false():
    """Automatic mode: day not in per-day schedule dict → False."""
    config = {
        "mode": PRESENCE_AUTOMATIC,
        "schedule": {
            "mon": [{"start": "08:00", "state": "present"}],
            # tue missing
        },
    }
    now = datetime.datetime(
        2026, 1, 6, 10, 0, tzinfo=datetime.timezone.utc
    )  # Tuesday
    assert resolve_presence(config, now) is False


# ---------------------------------------------------------------------------
# resolve_presence tests — even/odd week selection (SCHED-02, SCHED-03)
# ---------------------------------------------------------------------------


def test_resolve_presence_even_odd_even_week_uses_schedule_even():
    """SCHED-02: ISO week 2 (2026-01-05, Mon) parity 0 → even → schedule_even."""
    # 2026-01-05 = ISO week 2, parity 0 (even)
    now = datetime.datetime(2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc)
    assert now.date().isocalendar().week % 2 == 0  # Sanity: even week
    config = {
        "mode": PRESENCE_AUTOMATIC,
        "schedule_type": "even_odd",
        "schedule_even": ALWAYS_PRESENT_SCHEDULE,
        "schedule_odd": ALWAYS_ABSENT_SCHEDULE,
    }
    assert resolve_presence(config, now) is True  # even week → present


def test_resolve_presence_even_odd_odd_week_uses_schedule_odd():
    """SCHED-02: ISO week 3 (2026-01-12, Mon) parity 1 → odd → schedule_odd."""
    # 2026-01-12 = ISO week 3, parity 1 (odd)
    now = datetime.datetime(2026, 1, 12, 10, 0, tzinfo=datetime.timezone.utc)
    assert now.date().isocalendar().week % 2 == 1  # Sanity: odd week
    config = {
        "mode": PRESENCE_AUTOMATIC,
        "schedule_type": "even_odd",
        "schedule_even": ALWAYS_PRESENT_SCHEDULE,
        "schedule_odd": ALWAYS_ABSENT_SCHEDULE,
    }
    assert resolve_presence(config, now) is False  # odd week → absent


def test_resolve_presence_no_schedule_type_uses_schedule():
    """SCHED-03: absent schedule_type defaults to single — uses schedule key."""
    config = {"mode": PRESENCE_AUTOMATIC, "schedule": PERSON_SCHEDULE}
    now = datetime.datetime(2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc)
    assert resolve_presence(config, now) is True


def test_resolve_presence_explicit_single_uses_schedule():
    """SCHED-02: explicit schedule_type='single' selects schedule key."""
    config = {
        "mode": PRESENCE_AUTOMATIC,
        "schedule_type": "single",
        "schedule": PERSON_SCHEDULE,
    }
    now = datetime.datetime(2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc)
    assert resolve_presence(config, now) is True


def test_resolve_presence_even_odd_missing_week_schedule_returns_false():
    """PERSON-05 + SCHED-02: even_odd with no schedule_even key → {} → absent."""
    # ISO week 2 → even → looks for schedule_even → not found → {} → absent
    now = datetime.datetime(2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc)
    config = {"mode": PRESENCE_AUTOMATIC, "schedule_type": "even_odd"}
    # No schedule_even key at all → .get("schedule_even", {}) → no periods
    assert resolve_presence(config, now) is False


# ---------------------------------------------------------------------------
# compute_occupied_temp tests (PERSON-07/08/09, D-05)
# ---------------------------------------------------------------------------


def test_compute_occupied_temp_absent_returns_reduced():
    """PERSON-09: absent person → PERIOD_REDUCED temperature regardless of schedule."""
    now = datetime.datetime(
        2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc
    )  # Monday 10:00
    temp, period = compute_occupied_temp(
        FULL_WEEK_PROGRAM, now, is_present=False, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_REDUCED]
    assert period == PERIOD_REDUCED


def test_compute_occupied_temp_present_no_nc_periods_returns_reduced():
    """D-05: present + today has no Normal/Comfort periods → PERIOD_REDUCED temperature."""
    frost_only_program = {
        day: [
            {"start": "00:00", "mode": "frost_protection"},
            {"start": "08:00", "mode": "reduced"},
        ]
        for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    }
    now = datetime.datetime(2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc)
    temp, period = compute_occupied_temp(
        frost_only_program, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_REDUCED]
    assert period == PERIOD_REDUCED


def test_compute_occupied_temp_present_before_first_nc_period():
    """Present but before the first Normal/Comfort period of the day → the program's Frost."""
    # FULL_WEEK_PROGRAM: first N/C period starts at 07:00 (normal)
    now = datetime.datetime(
        2026, 1, 5, 6, 30, tzinfo=datetime.timezone.utc
    )  # Monday 06:30
    temp, period = compute_occupied_temp(
        FULL_WEEK_PROGRAM, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_FROST_PROTECTION]
    assert period == PERIOD_FROST_PROTECTION


def test_compute_occupied_temp_present_after_last_nc_period_end():
    """Present but after the end of last N/C period → Reduced temp.

    FULL_WEEK_PROGRAM: last N/C period is comfort (14:00–22:00).
    After 22:00 (the period following the last N/C) → Reduced.
    """
    now = datetime.datetime(
        2026, 1, 5, 22, 30, tzinfo=datetime.timezone.utc
    )  # Monday 22:30
    temp, period = compute_occupied_temp(
        FULL_WEEK_PROGRAM, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_REDUCED]
    assert period == PERIOD_REDUCED


def test_compute_occupied_temp_present_during_normal_period():
    """PERSON-07: present during a Normal period within the occupied window → Normal temp."""
    # FULL_WEEK_PROGRAM: 07:00 normal
    now = datetime.datetime(
        2026, 1, 5, 8, 0, tzinfo=datetime.timezone.utc
    )  # Monday 08:00
    temp, period = compute_occupied_temp(
        FULL_WEEK_PROGRAM, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_NORMAL]
    assert period == PERIOD_NORMAL


def test_compute_occupied_temp_present_during_comfort_period():
    """PERSON-07: present during a Comfort period within the occupied window → Comfort temp."""
    # FULL_WEEK_PROGRAM: 14:00 comfort
    now = datetime.datetime(
        2026, 1, 5, 15, 0, tzinfo=datetime.timezone.utc
    )  # Monday 15:00
    temp, period = compute_occupied_temp(
        FULL_WEEK_PROGRAM, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_COMFORT]
    assert period == PERIOD_COMFORT


def test_compute_occupied_temp_person08_sandwiched_reduced_returns_preceding_nc_temp():
    """PERSON-08: present during a Reduced period sandwiched between two N/C periods
    → returns the temperature of the preceding Normal period (gap-fill).

    Schedule: 07:00 normal, 12:00 reduced, 14:00 comfort, 22:00 reduced
    At 12:30 (active period: reduced, preceded by normal) → Normal temperature.
    """
    now = datetime.datetime(
        2026, 1, 5, 12, 30, tzinfo=datetime.timezone.utc
    )  # Monday 12:30
    temp, period = compute_occupied_temp(
        FULL_WEEK_PROGRAM, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_NORMAL], (
        "Sandwiched Reduced period should return preceding Normal temperature (PERSON-08 gap-fill)"
    )
    assert period == PERIOD_NORMAL


def test_compute_occupied_temp_person08_after_last_nc_returns_reduced():
    """PERSON-08 boundary: at 22:30 (after last N/C comfort ends at 22:00)
    → Reduced temperature, not gap-filled.

    Schedule ends with: 22:00 reduced (after 14:00 comfort).
    22:30 is outside the occupied window → Reduced.
    """
    now = datetime.datetime(
        2026, 1, 5, 22, 30, tzinfo=datetime.timezone.utc
    )  # Monday 22:30
    temp, period = compute_occupied_temp(
        FULL_WEEK_PROGRAM, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_REDUCED]
    assert period == PERIOD_REDUCED


def test_compute_occupied_temp_present_empty_program_is_frost():
    """An empty program is Frost protection, whoever is home."""
    empty_program = {
        d: [] for d in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    }
    now = datetime.datetime(2026, 1, 5, 10, 0, tzinfo=datetime.timezone.utc)
    temp, period = compute_occupied_temp(
        empty_program, now, is_present=True, period_temperatures=TEMPS
    )
    assert temp == TEMPS[PERIOD_FROST_PROTECTION]
    assert period == PERIOD_FROST_PROTECTION


# Night in Frost protection, a Reduced hour, then Normal from 07:00 to 09:00.
_FROST_NIGHT_PROGRAM = {
    day: [
        {"start": "00:00", "mode": "frost_protection"},
        {"start": "06:00", "mode": "reduced"},
        {"start": "07:00", "mode": "normal"},
        {"start": "09:00", "mode": "frost_protection"},
    ]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}


@pytest.mark.parametrize(
    "hour, present, expected",
    [
        (3, True, PERIOD_FROST_PROTECTION),  # before the window
        (3, False, PERIOD_FROST_PROTECTION),
        (10, True, PERIOD_FROST_PROTECTION),  # after it
        (10, False, PERIOD_FROST_PROTECTION),
        (6, True, PERIOD_REDUCED),  # a Reduced program stays Reduced
        (6, False, PERIOD_REDUCED),
        (8, False, PERIOD_REDUCED),  # away during Normal
        (8, True, "normal"),
    ],
)
def test_presence_never_heats_above_a_frost_program(hour, present, expected):
    now = datetime.datetime(2026, 1, 5, hour, 30, tzinfo=datetime.timezone.utc)
    temp, period = compute_occupied_temp(
        _FROST_NIGHT_PROGRAM, now, present, TEMPS
    )
    assert (period, temp) == (expected, TEMPS[expected])


# ---------------------------------------------------------------------------
# Module-level constant tests
# ---------------------------------------------------------------------------


def test_day_to_weekday_mapping():
    """DAY_TO_WEEKDAY maps all 7 day tokens to correct Python weekday() integers."""
    assert DAY_TO_WEEKDAY["mon"] == 0
    assert DAY_TO_WEEKDAY["tue"] == 1
    assert DAY_TO_WEEKDAY["wed"] == 2
    assert DAY_TO_WEEKDAY["thu"] == 3
    assert DAY_TO_WEEKDAY["fri"] == 4
    assert DAY_TO_WEEKDAY["sat"] == 5
    assert DAY_TO_WEEKDAY["sun"] == 6


def test_weekday_to_day_mapping():
    """WEEKDAY_TO_DAY maps Python weekday() integers to day name strings."""
    assert WEEKDAY_TO_DAY[0] == "mon"
    assert WEEKDAY_TO_DAY[1] == "tue"
    assert WEEKDAY_TO_DAY[2] == "wed"
    assert WEEKDAY_TO_DAY[3] == "thu"
    assert WEEKDAY_TO_DAY[4] == "fri"
    assert WEEKDAY_TO_DAY[5] == "sat"
    assert WEEKDAY_TO_DAY[6] == "sun"


def test_all_days_set():
    """ALL_DAYS contains exactly the 7 canonical day tokens."""
    assert ALL_DAYS == {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}


# ---------------------------------------------------------------------------
# next_setpoint_increase_at
# ---------------------------------------------------------------------------

# Never above Normal: Reduced at night, Normal morning and evening.
NORMAL_CEILING_PROGRAM: dict = {
    day: [
        {"start": "00:00", "mode": PERIOD_REDUCED},
        {"start": "07:00", "mode": PERIOD_NORMAL},
        {"start": "08:00", "mode": PERIOD_REDUCED},
        {"start": "17:00", "mode": PERIOD_NORMAL},
        {"start": "22:00", "mode": PERIOD_REDUCED},
    ]
    for day in ALL_DAYS
}


def test_next_increase_past_a_drop_from_the_highest_period():
    """In Normal at 18:50, the next increase is tomorrow 07:00 (Reduced ->
    Normal), even though it does not exceed the current Normal."""
    now = datetime.datetime(2026, 10, 21, 18, 50)

    assert next_setpoint_increase_at(
        NORMAL_CEILING_PROGRAM, DEFAULT_PERIOD_TEMPERATURES, now
    ) == datetime.datetime(2026, 10, 22, 7, 0)


def test_next_increase_from_reduced_is_the_next_normal():
    now = datetime.datetime(2026, 10, 21, 9, 0)

    assert next_setpoint_increase_at(
        NORMAL_CEILING_PROGRAM, DEFAULT_PERIOD_TEMPERATURES, now
    ) == datetime.datetime(2026, 10, 21, 17, 0)


def test_no_next_increase_for_a_single_period_week():
    program = {
        day: [{"start": "00:00", "mode": PERIOD_NORMAL}] for day in ALL_DAYS
    }

    assert (
        next_setpoint_increase_at(
            program,
            DEFAULT_PERIOD_TEMPERATURES,
            datetime.datetime(2026, 10, 21, 12, 0),
        )
        is None
    )


# ---------------------------------------------------------------------------
# Dated presence / absence periods
# ---------------------------------------------------------------------------

# Home at night and from 17:00, away 08:00–17:00, every day.
WORKER: dict = {
    "mode": PRESENCE_AUTOMATIC,
    "schedule": {
        day: [
            {"start": "00:00", "state": "present"},
            {"start": "08:00", "state": "absent"},
            {"start": "17:00", "state": "present"},
        ]
        for day in ALL_DAYS
    },
}


def _period(kind, start, end, person_ids=None, period_id="p1") -> dict:
    period = {"id": period_id, "kind": kind, "start": start, "end": end}
    if person_ids is not None:
        period["person_ids"] = person_ids
    return period


TRIP = _period("absent", "2026-11-05T08:00", "2026-11-12T18:30")


def test_override_inside_an_everyone_absence():
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert presence_override([TRIP], now, "person.a") is False
    assert presence_override([TRIP], now) is False


def test_override_ends_at_the_return():
    ret = datetime.datetime(2026, 11, 12, 18, 30)
    assert presence_override([TRIP], ret, "person.a") is None
    start = datetime.datetime(2026, 11, 5, 8, 0)
    assert presence_override([TRIP], start, "person.a") is False


def test_override_of_a_subset_spares_others_and_the_household():
    period = _period(
        "present", "2026-11-05T08:00", "2026-11-06T08:00", ["person.a"]
    )
    now = datetime.datetime(2026, 11, 5, 12, 0)
    assert presence_override([period], now, "person.a") is True
    assert presence_override([period], now, "person.b") is None
    assert presence_override([period], now) is None


def test_arrival_is_the_return_when_the_schedule_is_home_then():
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", WORKER, [TRIP], now) == (
        datetime.datetime(2026, 11, 12, 18, 30)
    )


def test_arrival_after_a_return_during_scheduled_absence():
    trip = _period("absent", "2026-11-05T08:00", "2026-11-12T10:00")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", WORKER, [trip], now) == (
        datetime.datetime(2026, 11, 12, 17, 0)
    )


def test_arrival_on_return_for_ha_tracking_and_force_absent():
    now = datetime.datetime(2026, 11, 8, 12, 0)
    ret = datetime.datetime(2026, 11, 12, 18, 30)
    assert next_arrival("person.a", {"mode": PRESENCE_HA}, [TRIP], now) == ret
    assert (
        next_arrival("person.a", {"mode": PRESENCE_ABSENT}, [TRIP], now) is None
    )


def test_no_arrival_for_ha_tracking_without_period():
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", {"mode": PRESENCE_HA}, [], now) is None


def test_scheduled_arrival_inside_a_future_absence_moves_to_the_return():
    trip = _period("absent", "2026-11-08T13:00", "2026-11-09T18:30")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", WORKER, [trip], now) == (
        datetime.datetime(2026, 11, 9, 18, 30)
    )


def test_presence_period_before_the_scheduled_arrival():
    stay = _period("present", "2026-11-08T14:00", "2026-11-08T16:00")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", WORKER, [stay], now) == (
        datetime.datetime(2026, 11, 8, 14, 0)
    )
    ha = {"mode": PRESENCE_HA}
    assert next_arrival("person.a", ha, [stay], now) == (
        datetime.datetime(2026, 11, 8, 14, 0)
    )


def test_presence_period_right_after_an_absence_is_the_arrival():
    """The period wins over a schedule absent at the absence's return."""
    trip = _period("absent", "2026-11-05T08:00", "2026-11-12T10:00")
    stay = _period(
        "present", "2026-11-12T10:00", "2026-11-20T12:00", period_id="p2"
    )
    now = datetime.datetime(2026, 11, 8, 12, 0)
    ret = datetime.datetime(2026, 11, 12, 10, 0)
    for person in (WORKER, {"mode": PRESENCE_ABSENT}):
        assert next_arrival("person.a", person, [trip, stay], now) == ret


def test_presence_period_between_the_return_and_the_schedule():
    trip = _period("absent", "2026-11-05T08:00", "2026-11-12T10:00")
    stay = _period(
        "present", "2026-11-12T14:00", "2026-11-12T16:00", period_id="p2"
    )
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", WORKER, [trip, stay], now) == (
        datetime.datetime(2026, 11, 12, 14, 0)
    )


def test_absence_right_after_an_absence_pushes_the_arrival():
    trip = _period("absent", "2026-11-05T08:00", "2026-11-12T10:00")
    more = _period(
        "absent", "2026-11-12T10:00", "2026-11-14T18:30", period_id="p2"
    )
    now = datetime.datetime(2026, 11, 8, 12, 0)
    ha = {"mode": PRESENCE_HA}
    assert next_arrival("person.a", ha, [trip, more], now) == (
        datetime.datetime(2026, 11, 14, 18, 30)
    )


def test_increase_on_return_when_the_program_is_warmer():
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_increase_with_absences(
        NORMAL_CEILING_PROGRAM, DEFAULT_PERIOD_TEMPERATURES, [TRIP], now
    ) == datetime.datetime(2026, 11, 12, 18, 30)


def test_increase_after_a_return_in_reduced():
    trip = _period("absent", "2026-11-05T08:00", "2026-11-12T10:00")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_increase_with_absences(
        NORMAL_CEILING_PROGRAM, DEFAULT_PERIOD_TEMPERATURES, [trip], now
    ) == datetime.datetime(2026, 11, 12, 17, 0)


def test_reduced_absence_ending_as_frost_becomes_reduced():
    program = {
        day: [
            {"start": "00:00", "mode": "frost_protection"},
            {"start": "07:00", "mode": "reduced"},
        ]
        for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    }
    trip = _period("absent", "2026-11-05T08:00", "2026-11-12T07:00")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_increase_with_absences(
        program, DEFAULT_PERIOD_TEMPERATURES, [trip], now
    ) == (datetime.datetime(2026, 11, 12, 7, 0))


def test_increase_on_return_from_frost_protection_into_reduced():
    """A frost absence returning into Reduced: the return is an increase."""
    trip = _period("absent", "2026-11-05T08:00", "2026-11-12T10:00")
    trip["setback"] = "frost_protection"
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_increase_with_absences(
        NORMAL_CEILING_PROGRAM, DEFAULT_PERIOD_TEMPERATURES, [trip], now
    ) == datetime.datetime(2026, 11, 12, 10, 0)


def test_household_setback():
    frost = dict(TRIP, setback="frost_protection")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert household_setback([TRIP], now) == "reduced"
    assert household_setback([frost], now) == "frost_protection"
    assert household_setback([frost], datetime.datetime(2026, 11, 13)) is None
    stay = _period("present", "2026-11-05T08:00", "2026-11-12T18:30")
    assert household_setback([stay], now) is None
    mine = _period(
        "absent", "2026-11-05T08:00", "2026-11-12T18:30", ["person.a"]
    )
    assert household_setback([mine], now) is None


def test_validate_presence_periods_setback():
    frost = dict(TRIP, setback="frost_protection")
    assert validate_presence_periods([frost]) == (True, "")
    assert validate_presence_periods([dict(TRIP, setback="reduced")]) == (
        True,
        "",
    )
    bad = [
        dict(TRIP, setback="normal"),
        dict(TRIP, kind="present", setback="frost_protection"),
        dict(TRIP, person_ids=["person.a"], setback="frost_protection"),
    ]
    for period in bad:
        ok, error = validate_presence_periods([period])
        assert not ok and "setback" in error, period


def test_increase_inside_a_future_absence_does_not_happen():
    trip = _period("absent", "2026-11-08T16:00", "2026-11-08T23:00")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_increase_with_absences(
        NORMAL_CEILING_PROGRAM, DEFAULT_PERIOD_TEMPERATURES, [trip], now
    ) == datetime.datetime(2026, 11, 9, 7, 0)


def test_increase_ignores_absences_of_some_persons():
    trip = _period(
        "absent", "2026-11-05T08:00", "2026-11-12T10:00", ["person.a"]
    )
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_increase_with_absences(
        NORMAL_CEILING_PROGRAM, DEFAULT_PERIOD_TEMPERATURES, [trip], now
    ) == datetime.datetime(2026, 11, 8, 17, 0)


def test_validate_presence_periods_accepts_disjoint_persons():
    periods = [
        _period("absent", "2026-11-05T08:00", "2026-11-12T18:30", ["p.a"]),
        _period(
            "present",
            "2026-11-06T08:00",
            "2026-11-07T08:00",
            ["p.b"],
            "p2",
        ),
    ]
    assert validate_presence_periods(periods) == (True, "")


def test_validate_presence_periods_rejects_overlap_with_everyone():
    periods = [
        TRIP,
        _period(
            "present",
            "2026-11-06T08:00",
            "2026-11-07T08:00",
            ["p.b"],
            "p2",
        ),
    ]
    ok, error = validate_presence_periods(periods)
    assert not ok
    assert error == (
        "the absence from 2026-11-05 08:00 to 2026-11-12 18:30 overlaps"
        " the presence from 2026-11-06 08:00 to 2026-11-07 08:00"
    )


def test_validate_presence_periods_back_to_back_is_fine():
    periods = [
        TRIP,
        _period("present", "2026-11-12T18:30", "2026-11-13T08:00", None, "p2"),
    ]
    assert validate_presence_periods(periods) == (True, "")


def test_validate_presence_periods_rejects_bad_periods():
    bad = [
        _period("absent", "2026-11-12T18:30", "2026-11-12T18:30"),
        _period("away", "2026-11-05T08:00", "2026-11-12T18:30"),
        _period("absent", "2026-11-05", "2026-11-12T18:30"),
        _period("absent", "2026-11-05T08:00+01:00", "2026-11-12T18:30"),
        _period("absent", "2026-13-05T08:00", "2026-11-12T18:30"),
        _period("absent", "2026-11-05T08:00", "2026-11-12T18:30", []),
    ]
    for period in bad:
        ok, _ = validate_presence_periods([period])
        assert not ok, period
    ok, error = validate_presence_periods([TRIP, dict(TRIP)])
    assert not ok and "duplicate" in error


# ---------------------------------------------------------------------------
# Corner cases (coverage review 2026-11-14)
# ---------------------------------------------------------------------------


def test_next_increase_none_when_the_current_period_has_no_temperature():
    program = {day: [{"start": "00:00", "mode": "away"}] for day in ALL_DAYS}
    assert (
        next_setpoint_increase_at(
            program,
            DEFAULT_PERIOD_TEMPERATURES,
            datetime.datetime(2026, 10, 21, 12, 0),
        )
        is None
    )


def test_next_increase_skips_empty_days_and_unknown_modes():
    """Wednesday 12:00 in Reduced: Thursday has no period and Friday's
    first one has an unknown mode; the increase is Friday's Normal."""
    program = {day: [] for day in ALL_DAYS}
    program["wed"] = [{"start": "00:00", "mode": PERIOD_REDUCED}]
    program["fri"] = [
        {"start": "06:00", "mode": "away"},
        {"start": "07:00", "mode": PERIOD_NORMAL},
    ]
    assert next_setpoint_increase_at(
        program,
        DEFAULT_PERIOD_TEMPERATURES,
        datetime.datetime(2026, 10, 21, 12, 0),
    ) == datetime.datetime(2026, 10, 23, 7, 0)


def test_validate_daily_program_rejects_bad_periods():
    def week_with(*periods):
        program = {day: [] for day in ALL_DAYS}
        program["mon"] = list(periods)
        return validate_daily_program(program)

    cases = [
        ([{"mode": "normal"}], "missing 'start'"),
        ([{"start": "7:00", "mode": "normal"}], "HH:MM"),
        (
            [
                {"start": "07:00", "mode": "normal"},
                {"start": "07:00", "mode": "reduced"},
            ],
            "duplicate start",
        ),
        ([{"start": "07:00"}], "'mode' or 'state'"),
    ]
    for periods, message in cases:
        ok, error = week_with(*periods)
        assert not ok and message in error and error.startswith("mon[")
    assert week_with({"start": "07:00", "state": "present"}) == (True, "")


def test_no_arrival_during_a_presence_period():
    stay = _period("present", "2026-11-08T08:00", "2026-11-08T16:00")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", WORKER, [stay], now) is None


def test_arrival_ignores_past_periods_and_those_after_it():
    """A period already over and one starting after the scheduled
    arrival leave the arrival at 17:00."""
    past = _period(
        "absent", "2026-11-01T08:00", "2026-11-02T18:00", period_id="past"
    )
    later = _period(
        "absent", "2026-11-09T08:00", "2026-11-10T18:00", period_id="later"
    )
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", WORKER, [past, later], now) == (
        datetime.datetime(2026, 11, 8, 17, 0)
    )


def test_no_increase_after_a_return_to_a_flat_program():
    """Back from an absence into a program that never rises: no
    increase."""
    flat = {
        day: [{"start": "00:00", "mode": PERIOD_REDUCED}] for day in ALL_DAYS
    }
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert (
        next_increase_with_absences(
            flat, DEFAULT_PERIOD_TEMPERATURES, [TRIP], now
        )
        is None
    )


def test_validate_presence_periods_rejects_a_missing_id():
    for period_id in (None, "", 3):
        period = dict(TRIP, id=period_id)
        ok, error = validate_presence_periods([period])
        assert not ok and "missing id" in error


def test_no_arrival_for_ha_tracking_with_only_a_future_absence():
    trip = _period("absent", "2026-11-09T08:00", "2026-11-10T18:00")
    now = datetime.datetime(2026, 11, 8, 12, 0)
    assert next_arrival("person.a", {"mode": PRESENCE_HA}, [trip], now) is None
