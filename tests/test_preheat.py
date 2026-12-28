# SPDX-License-Identifier: MIT
"""Unit tests for predictive pre-heat (Phase 12, Plans 01 and 02).

Tests cover:
- next_occupied_at() for single-schedule, even_odd, calendar, ha, force modes
- wakeup_advance_minutes migration in storage.async_load
- Coordinator _async_preheat pass: trigger, frost-lock guard, default lead,
  learned lead, convergence sample recording, discard, suppression, status
  payload fields (Plan 02, Task 2)
- Inertia model (preheat.py): rate-based lead, measuring past the occupied
  time, censored samples, run persistence across a restart

Plan 01 tests are pure Python (no hass fixture).
Plan 02 coordinator tests use the hass fixture and MockConfigEntry pattern
from test_coordinator.py.
"""

import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.climate_manager.preheat import (
    compute_lead,
    learning_rate,
    empty_preheat_data,
    learned_rate,
    make_sample,
    room_entry,
    run_from_json,
)
from custom_components.climate_manager.schedule import next_occupied_at
from custom_components.climate_manager.const import (
    DEFAULT_PERIOD_TEMPERATURES,
    DEFAULT_PREHEAT_MAX_LEAD_MINUTES,
    DOMAIN,
    MODE_TIME_PROGRAM,
    MODE_TIME_PROGRAM_PRESENCES,
    PERIOD_COMFORT,
    PERIOD_FROST_PROTECTION,
    PERIOD_NORMAL,
    PERIOD_REDUCED,
    PREHEAT_BOOST_MAX,
    PREHEAT_CONVERGENCE_THRESHOLD,
    PREHEAT_RETURN_MAX_LEAD_MINUTES,
    PREHEAT_LEARNING_LEAD_MINUTES,
)


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

TZ = datetime.timezone.utc


def _dt(year, month, day, hour, minute, tz=TZ):
    """Build a timezone-aware datetime."""
    return datetime.datetime(year, month, day, hour, minute, tzinfo=tz)


def _schedule(state_by_day: dict[str, list[dict]]) -> dict:
    """Build a schedule dict for a single person with given day states.

    Produces a full 7-day schedule; days not listed default to absent.
    """
    base = {
        "mon": [],
        "tue": [],
        "wed": [],
        "thu": [],
        "fri": [],
        "sat": [],
        "sun": [],
    }
    base.update(state_by_day)
    return base


# ---------------------------------------------------------------------------
# Task 2: next_occupied_at() tests
# ---------------------------------------------------------------------------


def test_next_occupied_scheduled_single():
    """Single-schedule person absent now, present at 07:00.

    now = Monday 2026-06-01 06:00 UTC (before 07:00 present period).
    Expected: today's 07:00 UTC as aware datetime strictly > now.
    """
    now = _dt(2026, 6, 1, 6, 0)  # Monday
    person = {
        "mode": "scheduled",
        "schedule_type": "single",
        "schedule": _schedule(
            {
                "mon": [
                    {"start": "00:00", "state": "absent"},
                    {"start": "07:00", "state": "present"},
                    {"start": "22:00", "state": "absent"},
                ]
            }
        ),
    }
    result = next_occupied_at(person, now)
    assert result is not None
    assert result.tzinfo is not None
    assert result > now
    assert result.hour == 7
    assert result.minute == 0


def test_next_occupied_even_odd():
    """even_odd person: schedule_even for even weeks, schedule_odd for odd.

    now = Wednesday 2026-06-03 23:00 UTC (week 23, odd).
    Thursday 2026-06-04 is also week 23 (odd) — uses schedule_odd (present 08:00).
    Even schedule_even would return 09:00 on even weeks.
    Verify: result is 08:00 on Thursday 2026-06-04 (week 23, odd → schedule_odd).
    """
    # 2026-06-03 is ISO week 23 (odd → parity=1 → schedule_odd)
    # 2026-06-04 is ISO week 23 (odd → parity=1 → schedule_odd)
    now = _dt(2026, 6, 3, 23, 0)  # Wednesday 23:00
    person = {
        "mode": "scheduled",
        "schedule_type": "even_odd",
        "schedule_even": _schedule(
            {
                "thu": [
                    {"start": "00:00", "state": "absent"},
                    {"start": "09:00", "state": "present"},
                ]
            }
        ),
        "schedule_odd": _schedule(
            {
                "thu": [
                    {"start": "00:00", "state": "absent"},
                    {"start": "08:00", "state": "present"},
                ]
            }
        ),
    }
    result = next_occupied_at(person, now)
    assert result is not None
    assert result.tzinfo is not None
    assert result > now
    # 2026-06-04 (Thursday) — ISO week 23 is odd → schedule_odd → 08:00
    assert result.year == 2026
    assert result.month == 6
    assert result.day == 4
    assert result.hour == 8
    assert result.minute == 0


def test_next_occupied_even_odd_crosses_week_boundary():
    """even_odd: week boundary correctly selects schedule by TARGET day's week.

    now = Sunday 2026-06-07 23:30 UTC (ISO week 23, odd).
    Monday 2026-06-08 is ISO week 24 (even) → should use schedule_even.
    """
    now = _dt(2026, 6, 7, 23, 30)  # Sunday 23:30, week 23 (odd)
    person = {
        "mode": "scheduled",
        "schedule_type": "even_odd",
        "schedule_even": _schedule(
            {
                "mon": [
                    {"start": "00:00", "state": "absent"},
                    {"start": "07:00", "state": "present"},
                ]
            }
        ),
        "schedule_odd": _schedule(
            {
                "mon": [
                    {"start": "00:00", "state": "absent"},
                    {"start": "09:00", "state": "present"},
                ]
            }
        ),
    }
    result = next_occupied_at(person, now)
    assert result is not None
    # 2026-06-08 (Monday) is ISO week 24 (even) → schedule_even → 07:00
    assert result.day == 8
    assert result.hour == 7


def test_next_occupied_calendar_absent():
    """Calendar mode, event_means=absent, currently inside an event.

    Returns the event's end datetime (person returns home when event ends).
    Event: 08:00–17:00 UTC. now = 10:00 UTC (inside event).
    Expected: event end = 17:00 UTC.
    """
    now = _dt(2026, 6, 1, 10, 0)
    event_end = "2026-06-01T17:00:00+00:00"
    person = {
        "mode": "calendar",
        "calendar_id": "c",
        "calendars": {
            "c": {
                "entity_id": "calendar.work",
                "event_means": "absent",
            }
        },
    }
    calendar_cache = {
        "calendar.work": [
            {
                "start": "2026-06-01T08:00:00+00:00",
                "end": event_end,
                "summary": "Work",
            }
        ]
    }
    result = next_occupied_at(person, now, calendar_cache=calendar_cache)
    assert result is not None
    assert result.tzinfo is not None
    assert result > now
    assert result.hour == 17
    assert result.minute == 0


def test_next_occupied_calendar_present():
    """Calendar mode, event_means=present.

    Returns the start of the next event.
    now = 06:00 UTC. Event starts 09:00 UTC.
    Expected: event start = 09:00 UTC.
    """
    now = _dt(2026, 6, 1, 6, 0)
    person = {
        "mode": "calendar",
        "calendar_id": "c",
        "calendars": {
            "c": {
                "entity_id": "calendar.gym",
                "event_means": "present",
            }
        },
    }
    calendar_cache = {
        "calendar.gym": [
            {
                "start": "2026-06-01T09:00:00+00:00",
                "end": "2026-06-01T10:00:00+00:00",
                "summary": "Gym",
            }
        ]
    }
    result = next_occupied_at(person, now, calendar_cache=calendar_cache)
    assert result is not None
    assert result.tzinfo is not None
    assert result > now
    assert result.hour == 9
    assert result.minute == 0


def test_next_occupied_ha_returns_none():
    """Mode 'ha' → next_occupied_at returns None."""
    now = _dt(2026, 6, 1, 10, 0)
    person = {"mode": "ha"}
    result = next_occupied_at(person, now)
    assert result is None


def test_next_occupied_force_modes_return_none():
    """force_present and force_absent → next_occupied_at returns None."""
    now = _dt(2026, 6, 1, 10, 0)
    for mode in ("force_present", "force_absent"):
        result = next_occupied_at({"mode": mode}, now)
        assert result is None, f"Expected None for mode={mode}"


def test_next_occupied_no_present_period_returns_none():
    """Scheduled person never present in the next 7 days → None."""
    now = _dt(2026, 6, 1, 10, 0)  # Monday
    # All periods are absent for all 7 days
    person = {
        "mode": "scheduled",
        "schedule_type": "single",
        "schedule": _schedule(
            {
                "mon": [{"start": "00:00", "state": "absent"}],
                "tue": [{"start": "00:00", "state": "absent"}],
                "wed": [{"start": "00:00", "state": "absent"}],
                "thu": [{"start": "00:00", "state": "absent"}],
                "fri": [{"start": "00:00", "state": "absent"}],
                "sat": [{"start": "00:00", "state": "absent"}],
                "sun": [{"start": "00:00", "state": "absent"}],
            }
        ),
    }
    result = next_occupied_at(person, now)
    assert result is None


# ---------------------------------------------------------------------------
# Task 3: wakeup_advance_minutes migration tests
# ---------------------------------------------------------------------------


async def test_wakeup_advance_migration(hass):
    """Stored preheat_lead_minutes=90 and no wakeup_advance_minutes.

    After async_load: wakeup_advance_minutes=90, preheat_lead_minutes absent.
    """
    from custom_components.climate_manager.storage import ClimateManagerStore

    store = ClimateManagerStore(hass)
    await store._store.async_save(
        {
            "persons": {
                "person.alice": {
                    "mode": "scheduled",
                    "preheat_lead_minutes": 90,
                }
            }
        }
    )
    result = await store.async_load()
    alice = result["persons"]["person.alice"]
    assert alice.get("wakeup_advance_minutes") == 90
    assert "preheat_lead_minutes" not in alice


async def test_wakeup_advance_migration_noop_when_new_key_present(hass):
    """Both keys present: wakeup_advance_minutes kept, preheat_lead_minutes removed.

    The existing wakeup_advance_minutes value must NOT be overwritten.
    """
    from custom_components.climate_manager.storage import ClimateManagerStore

    store = ClimateManagerStore(hass)
    await store._store.async_save(
        {
            "persons": {
                "person.bob": {
                    "mode": "scheduled",
                    "wakeup_advance_minutes": 45,
                    "preheat_lead_minutes": 90,
                }
            }
        }
    )
    result = await store.async_load()
    bob = result["persons"]["person.bob"]
    assert bob.get("wakeup_advance_minutes") == 45
    assert "preheat_lead_minutes" not in bob


async def test_wakeup_advance_migration_absent_key(hass):
    """Neither key present: no wakeup_advance_minutes added."""
    from custom_components.climate_manager.storage import ClimateManagerStore

    store = ClimateManagerStore(hass)
    await store._store.async_save(
        {
            "persons": {
                "person.carol": {
                    "mode": "scheduled",
                }
            }
        }
    )
    result = await store.async_load()
    carol = result["persons"]["person.carol"]
    assert "wakeup_advance_minutes" not in carol
    assert "preheat_lead_minutes" not in carol


# ---------------------------------------------------------------------------
# Plan 02, Task 2: Coordinator _async_preheat pass tests
# ---------------------------------------------------------------------------

# All-days Normal schedule used in all preheat coordinator tests.
_ALL_NORMAL = {
    day: [{"start": "00:00", "mode": PERIOD_NORMAL}]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}

# Person schedule: absent 00:00-07:00, present from 07:00.
_MORNING_PRESENT = {
    day: [
        {"start": "00:00", "state": "absent"},
        {"start": "07:00", "state": "present"},
    ]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}


def _make_preheat_config(
    *,
    global_mode: str = MODE_TIME_PROGRAM_PRESENCES,
    persons_config: dict | None = None,
    rooms_config: dict | None = None,
    zones: dict | None = None,
    default_zone_preheat_enabled: bool = False,
) -> dict:
    """Build a runtime_config dict for preheat coordinator tests.

    GAP-01: preheat_enabled lives at zone scope, not room scope.
    Phase 14 (D-01): uses default_zone sub-dict (no flat global_mode or
    global_time_program keys).
    Pass default_zone_preheat_enabled=True for rooms with no zone_id.
    Pass zones={<uuid>: {"preheat_enabled": True, ...}} for custom zones.
    """
    return {
        "version": 2,
        "default_zone": {
            "name": "Home",
            "mode": global_mode,
            "time_program": _ALL_NORMAL,
            "preheat_enabled": default_zone_preheat_enabled,
        },
        "period_temperatures": dict(DEFAULT_PERIOD_TEMPERATURES),
        "rooms": rooms_config or {},
        "persons": persons_config or {},
        "zones": zones or {},
        "alignment_enabled": False,
        "alignment_threshold": 0.5,
    }


def _make_mock_data(
    *,
    runtime_config: dict,
    rooms: dict,
    preheat_data: dict | None = None,
) -> MagicMock:
    """Build a mock ClimateManagerData suitable for coordinator init."""
    data = MagicMock()
    data.runtime_config = runtime_config
    data.rooms = rooms
    data.room_auto_sensors = {}
    data.preheat_data = preheat_data or empty_preheat_data()
    data.preheat_store = AsyncMock()
    data.preheat_store.async_save = AsyncMock()
    return data


# ---------------------------------------------------------------------------
# Test: preheat trigger fires for enabled room within lead window
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-06-01 06:30:00")  # Monday 06:30 UTC
async def test_preheat_trigger_fires(hass):
    """Enabled room with next_occupied_at at 07:00.

    now=06:30, default lead=60 min → trigger window [06:00, 07:00).
    06:30 is inside the window.
    current_temp=18.0 (below Normal 20.0 - threshold).
    Expect: preheat_active True, target Normal, set_temperature called at
    Normal + the full boost (valve wide open).
    """
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )

    hass.states.async_set(
        "climate.bedroom_trv",
        "heat",
        {"temperature": 18.0, "current_temperature": 18.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    persons_config = {
        "person.alice": {
            "mode": "scheduled",
            "schedule_type": "single",
            "schedule": _MORNING_PRESENT,
            "room_ids": ["bedroom"],
        }
    }
    # GAP-01: enable pre-heat at zone scope (room has no zone_id → Default Zone)
    rooms_config = {
        "bedroom": {
            "preheat_max_lead_minutes": DEFAULT_PREHEAT_MAX_LEAD_MINUTES,
        }
    }
    config = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        default_zone_preheat_enabled=True,
    )
    data = _make_mock_data(
        runtime_config=config,
        rooms={"bedroom": ["climate.bedroom_trv"]},
    )

    from custom_components.climate_manager.eval_context import EvalContext

    coord = ClimateManagerCoordinator(hass, data)
    # Room.compute_preheat uses room._frost_locked (per-room bool, D-06).
    bedroom_room = coord._rooms.get("bedroom")
    if bedroom_room is not None:
        bedroom_room._frost_locked = False

    now = datetime.datetime(2026, 6, 1, 6, 30, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    if bedroom_room is not None:
        await bedroom_room.compute_preheat(ctx)
    await hass.async_block_till_done()

    assert bedroom_room is not None and bedroom_room._preheat_active is True
    assert (
        bedroom_room._preheat_target
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]
    )
    # set_temperature must have been called
    preheat_calls = [
        c
        for c in temp_calls
        if c.data.get("entity_id") == "climate.bedroom_trv"
    ]
    assert len(preheat_calls) >= 1
    assert (
        preheat_calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL] + PREHEAT_BOOST_MAX
    )


_WEEK = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@pytest.mark.freeze_time("2026-06-01 06:30:00")  # Monday 06:30 UTC
@pytest.mark.parametrize(
    ("zone_mode", "home_all_week"),
    [
        # Someone assigned is home: the zone schedule drives the room.
        (MODE_TIME_PROGRAM_PRESENCES, True),
        # A plain time program ignores presence altogether.
        (MODE_TIME_PROGRAM, False),
    ],
)
async def test_far_arrival_does_not_mask_setpoint_increase(
    hass, zone_mode, home_all_week
):
    """Reduced until 07:00 then Normal; a person away until Saturday.

    Their Saturday arrival is beyond the max lead: it must not hide the
    07:00 increase, which is pre-heated.
    """
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )
    from custom_components.climate_manager.eval_context import EvalContext

    hass.states.async_set(
        "climate.salon_trv",
        "heat",
        {"temperature": 18.0, "current_temperature": 18.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    persons_config = {
        "person.away": {
            "mode": "scheduled",
            "schedule_type": "single",
            "schedule": {
                day: [
                    {
                        "start": "00:00",
                        "state": "present" if day == "sat" else "absent",
                    }
                ]
                for day in _WEEK
            },
            "room_ids": ["salon"],
        },
    }
    if home_all_week:
        persons_config["person.home"] = {
            "mode": "scheduled",
            "schedule_type": "single",
            "schedule": {
                day: [{"start": "00:00", "state": "present"}] for day in _WEEK
            },
            "room_ids": ["salon"],
        }
    config = _make_preheat_config(
        global_mode=zone_mode,
        persons_config=persons_config,
        default_zone_preheat_enabled=True,
    )
    config["default_zone"]["time_program"] = {
        day: [
            {"start": "00:00", "mode": PERIOD_REDUCED},
            {"start": "07:00", "mode": PERIOD_NORMAL},
        ]
        for day in _WEEK
    }
    data = _make_mock_data(
        runtime_config=config,
        rooms={"salon": ["climate.salon_trv"]},
    )
    coord = ClimateManagerCoordinator(hass, data)
    room = coord._rooms["salon"]
    room._frost_locked = False

    ctx = EvalContext(
        now=datetime.datetime(2026, 6, 1, 6, 30, tzinfo=TZ),
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    await room.compute_preheat(ctx)
    await hass.async_block_till_done()

    assert room._preheat_active is True
    assert room._preheat_in_progress["until"] == datetime.datetime(
        2026, 6, 1, 7, 0, tzinfo=TZ
    )


@pytest.mark.freeze_time("2026-06-01 06:30:00")  # Monday 06:30 UTC
async def test_no_preheat_toward_a_setpoint_already_applied(hass):
    """Lucie's room, 2026-10-23: home since noon, so the zone pushes
    Normal while its program is Reduced until 17:00. That 17:00 increase
    is no increase for the room: no pre-heat, and a running one ends."""
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )
    from custom_components.climate_manager.eval_context import EvalContext

    hass.states.async_set(
        "climate.salon_trv",
        "heat",
        {"temperature": 20.0, "current_temperature": 18.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = _make_preheat_config(
        persons_config={
            "person.home": {
                "mode": "scheduled",
                "schedule_type": "single",
                "schedule": {
                    day: [{"start": "00:00", "state": "present"}]
                    for day in _WEEK
                },
                "room_ids": ["salon"],
            }
        },
        default_zone_preheat_enabled=True,
    )
    config["default_zone"]["time_program"] = {
        day: [
            {"start": "00:00", "mode": PERIOD_REDUCED},
            {"start": "07:00", "mode": PERIOD_NORMAL},
        ]
        for day in _WEEK
    }
    data = _make_mock_data(
        runtime_config=config,
        rooms={"salon": ["climate.salon_trv"]},
    )
    coord = ClimateManagerCoordinator(hass, data)
    room = coord._rooms["salon"]
    room._frost_locked = False
    ctx = EvalContext(
        now=datetime.datetime(2026, 6, 1, 6, 30, tzinfo=TZ),
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    normal = DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]

    await room.apply_setpoint(PERIOD_NORMAL, normal, ctx)
    await room.compute_preheat(ctx)
    assert room._preheat_active is False
    assert not room._preheat_in_progress

    # A run started on the Reduced setpoint (before the guard) ends once
    # the zone asks for its target.
    await room.apply_setpoint(
        PERIOD_REDUCED, DEFAULT_PERIOD_TEMPERATURES[PERIOD_REDUCED], ctx
    )
    await room.compute_preheat(ctx)
    assert room._preheat_in_progress
    await room.apply_setpoint(PERIOD_NORMAL, normal, ctx)
    await room.compute_preheat(ctx)
    await hass.async_block_till_done()
    assert not room._preheat_in_progress
    assert room._preheat_active is False


@pytest.mark.freeze_time("2026-06-01 06:30:00")  # Monday 06:30 UTC
@pytest.mark.parametrize("trvs", [[], ["climate.salon_trv"]])
async def test_no_preheat_without_available_trv(hass, trvs):
    """No TRV, or its only TRV offline: the 07:00 increase is not
    pre-heated (nothing could heat the room)."""
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )
    from custom_components.climate_manager.eval_context import EvalContext

    hass.states.async_set("climate.salon_trv", "unavailable")
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    config = _make_preheat_config(
        global_mode=MODE_TIME_PROGRAM, default_zone_preheat_enabled=True
    )
    config["default_zone"]["time_program"] = {
        day: [
            {"start": "00:00", "mode": PERIOD_REDUCED},
            {"start": "07:00", "mode": PERIOD_NORMAL},
        ]
        for day in _WEEK
    }
    data = _make_mock_data(runtime_config=config, rooms={"salon": trvs})
    coord = ClimateManagerCoordinator(hass, data)
    room = coord._rooms["salon"]
    room._frost_locked = False

    ctx = EvalContext(
        now=datetime.datetime(2026, 6, 1, 6, 30, tzinfo=TZ),
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    await room.compute_preheat(ctx)
    await hass.async_block_till_done()

    assert room._preheat_active is False
    assert room._preheat_in_progress == {}


# ---------------------------------------------------------------------------
# Test: frost-locked room never pre-heats (T-12-03)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-06-01 06:30:00")
async def test_preheat_respects_frost_lock(hass):
    """Frost-locked room with preheat_enabled=True must NOT fire set_temperature."""
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )

    hass.states.async_set(
        "climate.living_trv",
        "heat",
        {"temperature": 15.0, "current_temperature": 15.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    persons_config = {
        "person.bob": {
            "mode": "scheduled",
            "schedule_type": "single",
            "schedule": _MORNING_PRESENT,
            "room_ids": ["living"],
        }
    }
    # GAP-01: enable pre-heat at zone scope (room has no zone_id → Default Zone)
    rooms_config = {
        "living": {}  # frost-locked via _frost_locked_rooms (Phase 15)
    }
    config = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        default_zone_preheat_enabled=True,
    )
    data = _make_mock_data(
        runtime_config=config, rooms={"living": ["climate.living_trv"]}
    )

    from custom_components.climate_manager.eval_context import EvalContext

    coord = ClimateManagerCoordinator(hass, data)
    # Mark room as frost-locked (per-room bool after D-06 migration).
    living_room = coord._rooms.get("living")
    if living_room is not None:
        living_room._frost_locked = True

    now = datetime.datetime(2026, 6, 1, 6, 30, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    if living_room is not None:
        await living_room.compute_preheat(ctx)
    await hass.async_block_till_done()

    # No set_temperature calls from preheat for a frost-locked room
    preheat_calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.living_trv"
    ]
    assert len(preheat_calls) == 0


# ---------------------------------------------------------------------------
# Test: inertia model — learned rate and lead (preheat.py)
# ---------------------------------------------------------------------------


def _rate_samples(*rates: float) -> list[dict]:
    return [{"rate": r, "censored": False} for r in rates]


def test_default_lead_time():
    """Fewer than 3 samples, or unknown room temp → the learning lead
    (120 min), capped by the max lead (240 min by default)."""
    max_lead = DEFAULT_PREHEAT_MAX_LEAD_MINUTES
    assert max_lead == 240
    assert learned_rate(_rate_samples(10, 12)) is None
    assert compute_lead(None, 3.0, max_lead) == PREHEAT_LEARNING_LEAD_MINUTES
    assert compute_lead(10.0, None, max_lead) == PREHEAT_LEARNING_LEAD_MINUTES
    assert compute_lead(None, 3.0, 60) == 60
    # A learned rate may use the whole max lead.
    assert compute_lead(80.0, 3.0, max_lead) == max_lead
    assert compute_lead(20.0, 3.0, max_lead, margin=0.5) == pytest.approx(90.0)


def test_learning_lead_follows_the_slowest_sample():
    """While learning, the slowest rate seen lengthens the lead past 120
    min, never shortens it (salon: 230 min/°C, 0.6 °C short)."""
    max_lead = DEFAULT_PREHEAT_MAX_LEAD_MINUTES
    slowest = learning_rate(_rate_samples(134.0, 230.0))
    assert slowest == 230.0
    assert compute_lead(None, 0.6, max_lead, slowest) == pytest.approx(151.8)
    assert compute_lead(None, 0.2, max_lead, slowest) == (
        PREHEAT_LEARNING_LEAD_MINUTES
    )
    assert compute_lead(None, 3.0, max_lead, slowest) == max_lead
    assert compute_lead(None, None, max_lead, slowest) == (
        PREHEAT_LEARNING_LEAD_MINUTES
    )
    assert learning_rate([]) is None


def test_legacy_boost_factor_dropped():
    """The factor model's stored key is removed; samples are kept."""
    data = {"rooms": {"a": {"samples": [{"rate": 10}], "boost_factor": 3}}}
    entry = room_entry(data, "a")
    assert "boost_factor" not in entry
    assert entry["samples"] == [{"rate": 10}]


def test_learned_rate_is_median_of_last_samples():
    """Median of the last 7 rates: one odd day does not move it."""
    assert learned_rate(_rate_samples(10, 12, 11)) == 11
    assert learned_rate(_rate_samples(10, 12, 11, 90)) == 11.5
    # Only the last 7 count: the three 100s drop out.
    assert learned_rate(_rate_samples(100, 100, 100, *[10] * 7)) == 10


def test_lead_formula_and_bounds():
    """lead = rate × gap × 1.1, bounded to [10, max lead]."""
    assert compute_lead(10.0, 3.0, 120) == pytest.approx(33.0)
    # Colder room → longer lead for the same learned rate.
    assert compute_lead(10.0, 5.0, 120) > compute_lead(10.0, 3.0, 120)
    # Tiny / negative gap → minimum lead; huge gap → max lead.
    assert compute_lead(10.0, 0.2, 120) == 10
    assert compute_lead(10.0, -1.0, 120) == 10
    assert compute_lead(30.0, 5.0, 120) == 120


def test_make_sample():
    """rate = duration / gap; no sample for a gap under 0.5 °C."""
    t0 = _dt(2026, 6, 1, 6, 0)
    sample = make_sample(t0, _dt(2026, 6, 1, 6, 45), 17.0, 20.0, censored=False)
    assert sample["duration_minutes"] == 45
    assert sample["rate"] == 15.0
    assert sample["censored"] is False
    assert (
        make_sample(t0, _dt(2026, 6, 1, 6, 45), 19.6, 20.0, censored=False)
        is None
    )
    assert (
        make_sample(t0, _dt(2026, 6, 1, 6, 45), None, 20.0, censored=True)
        is None
    )
    # Under a minute: no duration to learn from.
    assert (
        make_sample(
            t0,
            t0 + datetime.timedelta(seconds=50),
            17.0,
            20.0,
            censored=False,
        )
        is None
    )


def test_run_from_json_drops_a_malformed_run():
    """A stored run that cannot be read back is dropped, not half used."""
    good = {
        "start_time": "2026-06-01T05:00:00+00:00",
        "until": "2026-06-01T07:00:00+00:00",
        "target_temp": "20",
    }
    run = run_from_json(good)
    assert run["target_temp"] == 20.0
    assert run["start_temp"] is None and run["converged"] is False
    for raw in (
        None,
        "run",
        dict(good, until="tomorrow"),
        {k: v for k, v in good.items() if k != "until"},
        dict(good, start_time=7),
        dict(good, target_temp="warm"),
    ):
        assert run_from_json(raw) == {}, raw


# ---------------------------------------------------------------------------
# Test: sample recorded on convergence (D-09)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-06-01 06:50:00")
async def test_sample_recorded_on_convergence(hass):
    """In-progress room whose current_temp reaches target-threshold.

    Expected: a {duration_minutes, timestamp} sample is appended; the run is
    marked converged (its setpoint is still held until the occupied time,
    unless that time is no longer imminent); preheat_store.async_save called.
    """
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )

    target_temp = DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]  # 20.0
    # current_temperature reaches target (within threshold)
    current_temp = target_temp - PREHEAT_CONVERGENCE_THRESHOLD + 0.01  # 19.81

    hass.states.async_set(
        "climate.study_trv",
        "heat",
        {
            "temperature": target_temp,
            "current_temperature": current_temp,
        },
    )

    # GAP-01: enable pre-heat at zone scope (room has no zone_id → Default Zone)
    rooms_config = {
        "study": {
            "preheat_max_lead_minutes": DEFAULT_PREHEAT_MAX_LEAD_MINUTES,
        }
    }
    config = _make_preheat_config(
        rooms_config=rooms_config,
        default_zone_preheat_enabled=True,
    )
    data = _make_mock_data(
        runtime_config=config,
        rooms={"study": ["climate.study_trv"]},
    )

    from custom_components.climate_manager.eval_context import EvalContext

    coord = ClimateManagerCoordinator(hass, data)
    study_room = coord._rooms.get("study")
    if study_room is not None:
        study_room._frost_locked = False

    now = datetime.datetime(2026, 6, 1, 6, 50, tzinfo=datetime.timezone.utc)
    start_time = datetime.datetime(
        2026, 6, 1, 6, 0, tzinfo=datetime.timezone.utc
    )
    # Pre-seed in-progress state on Room (D-06 migration).
    if study_room is not None:
        study_room._preheat_in_progress = {
            "start_time": start_time,
            "start_temp": 17.0,
            "target_temp": target_temp,
            "until": start_time + datetime.timedelta(hours=1),
            "converged": False,
            "measuring": False,
        }

    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    if study_room is not None:
        await study_room.compute_preheat(ctx)
    await hass.async_block_till_done()

    # Sample should be recorded
    samples = data.preheat_data["rooms"]["study"]["samples"]
    assert len(samples) == 1
    assert samples[0]["duration_minutes"] == 50  # 06:50 - 06:00
    assert samples[0]["rate"] == pytest.approx(16.67)  # 50 min / 3 °C
    assert "timestamp" in samples[0]

    # Run converged (held) or ended — never left unconverged
    assert study_room is not None
    ip = study_room._preheat_in_progress
    assert not ip or ip["converged"]

    # Store saved
    data.preheat_store.async_save.assert_called()


# ---------------------------------------------------------------------------
# Test: sample discarded when period starts before convergence (D-07, D-09)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-06-01 06:30:00")
async def test_sample_discarded_when_period_starts(hass):
    """In-progress room; next_occupied is None (force_absent person) and temp
    not reached — the run is cancelled without recording a sample.

    Expected: run cleared (also in the store), no sample recorded.
    """
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )

    target_temp = DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]  # 20.0
    # Temperature NOT reached
    current_temp = 17.0

    hass.states.async_set(
        "climate.kitchen_trv",
        "heat",
        {
            "temperature": target_temp,
            "current_temperature": current_temp,
        },
    )

    # force_absent → next_occupied_at returns None → discard condition fires
    persons_config = {
        "person.carol": {
            "mode": "force_absent",
            "room_ids": ["kitchen"],
        }
    }
    # GAP-01: enable pre-heat at zone scope (room has no zone_id → Default Zone)
    rooms_config = {
        "kitchen": {
            "preheat_max_lead_minutes": DEFAULT_PREHEAT_MAX_LEAD_MINUTES,
        }
    }
    config = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        default_zone_preheat_enabled=True,
    )
    data = _make_mock_data(
        runtime_config=config,
        rooms={"kitchen": ["climate.kitchen_trv"]},
    )

    from custom_components.climate_manager.eval_context import EvalContext

    coord = ClimateManagerCoordinator(hass, data)
    kitchen_room = coord._rooms.get("kitchen")
    if kitchen_room is not None:
        kitchen_room._frost_locked = False

    now = datetime.datetime(2026, 6, 1, 6, 30, tzinfo=datetime.timezone.utc)
    start_time = datetime.datetime(
        2026, 6, 1, 6, 0, tzinfo=datetime.timezone.utc
    )
    # Pre-seed in-progress state on Room (D-06 migration).
    if kitchen_room is not None:
        kitchen_room._preheat_in_progress = {
            "start_time": start_time,
            "start_temp": current_temp,
            "target_temp": target_temp,
            "until": start_time + datetime.timedelta(hours=1),
            "converged": False,
            "measuring": False,
        }

    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    if kitchen_room is not None:
        await kitchen_room.compute_preheat(ctx)
    await hass.async_block_till_done()

    # No sample recorded (discard rule D-07)
    entry = data.preheat_data["rooms"]["kitchen"]
    assert entry["samples"] == []

    # In-progress entry cleared (discarded), also in the store
    assert kitchen_room is not None and not kitchen_room._preheat_in_progress
    assert entry["run"] is None


# ---------------------------------------------------------------------------
# Test: preheat suppressed when all persons use ha mode (D-10)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-06-01 06:00:00")
async def test_preheat_suppressed_for_ha_mode(hass):
    """Room enabled for preheat but only person is in ha mode.

    next_occupied_at returns None for ha mode → preheat_suppressed True.
    """
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )

    hass.states.async_set(
        "climate.bath_trv",
        "heat",
        {"temperature": 18.0, "current_temperature": 18.0},
    )

    persons_config = {
        "person.dave": {
            "mode": "ha",  # ha mode → next_occupied_at returns None
            "room_ids": ["bath"],
        }
    }
    # GAP-01: enable pre-heat at zone scope (room has no zone_id → Default Zone)
    rooms_config = {
        "bath": {
            "preheat_max_lead_minutes": DEFAULT_PREHEAT_MAX_LEAD_MINUTES,
        }
    }
    config = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        default_zone_preheat_enabled=True,
    )
    data = _make_mock_data(
        runtime_config=config, rooms={"bath": ["climate.bath_trv"]}
    )

    from custom_components.climate_manager.eval_context import EvalContext

    coord = ClimateManagerCoordinator(hass, data)
    bath_room = coord._rooms.get("bath")
    if bath_room is not None:
        bath_room._frost_locked = False

    now = datetime.datetime(2026, 6, 1, 6, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    if bath_room is not None:
        await bath_room.compute_preheat(ctx)
    await hass.async_block_till_done()

    assert bath_room is not None and bath_room._preheat_suppressed is True
    assert bath_room._preheat_active is False


# ---------------------------------------------------------------------------
# Test: status payload contains preheat fields (D-10, PREHEAT-04)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-06-01 06:00:00")
async def test_status_payload_preheat_fields(hass):
    """_build_status_payload room entries must include preheat_active,
    preheat_target, preheat_suppressed.
    """

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # GAP-01: preheat_enabled is at zone scope; room config holds no flag
    rooms_config = {"garage": {}}
    config = _make_preheat_config(
        rooms_config=rooms_config,
        default_zone_preheat_enabled=True,
    )
    entry.runtime_data.runtime_config = config
    entry.runtime_data.rooms = {"garage": []}

    coord = entry.runtime_data.coordinator
    # After D-06 migration, preheat state lives on Room domain object.
    # Force-rebuild domain objects so "garage" room exists in coord._rooms.
    coord._build_domain_objects(config)
    garage_room = coord._rooms.get("garage")
    if garage_room is None:
        # If room wasn't created (no entities), create it manually for the test.
        from custom_components.climate_manager.room import Room

        garage_room = Room(area_id="garage", hass=hass)
        coord._rooms["garage"] = garage_room
    garage_room._preheat_active = True
    garage_room._preheat_target = 20.0
    garage_room._preheat_suppressed = False

    payload = coord._build_status_payload()
    garage_entry = next(
        (r for r in payload["rooms_status"] if r["area_id"] == "garage"),
        None,
    )
    assert garage_entry is not None
    assert "preheat_active" in garage_entry
    assert "preheat_target" in garage_entry
    assert "preheat_suppressed" in garage_entry
    assert garage_entry["preheat_active"] is True
    assert garage_entry["preheat_target"] == 20.0
    assert garage_entry["preheat_suppressed"] is False


# ---------------------------------------------------------------------------
# Plan 03, Task 1: ws_get_status preheat field parity (D-10, PREHEAT-04)
# ---------------------------------------------------------------------------


async def test_ws_get_status_preheat_fields(hass, hass_ws_client):
    """get_status rooms_status entries contain preheat_active, preheat_target,
    preheat_suppressed, mirroring the push payload (D-10, Pitfall 1).

    Seeds: one room 'office' with coordinator preheat dicts set.
    Expected: get_status response includes all three fields with correct values.
    Also checks default-absent room returns False/None/False.
    """
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Seed two rooms: 'office' (with preheat state) and 'hall' (absent from dicts)
    entry.runtime_data.rooms = {
        "office": [],
        "hall": [],
    }

    coord = entry.runtime_data.coordinator
    # After D-06 migration, preheat state lives on Room domain object.
    # Force-rebuild domain objects so "office" and "hall" rooms exist.
    coord._build_domain_objects(entry.runtime_data.runtime_config)
    from custom_components.climate_manager.room import Room

    # Ensure office room exists (may be empty if no entity list provided).
    if "office" not in coord._rooms:
        coord._rooms["office"] = Room(area_id="office", hass=hass)
    if "hall" not in coord._rooms:
        coord._rooms["hall"] = Room(area_id="hall", hass=hass)

    office_room = coord._rooms["office"]
    office_room._preheat_active = True
    office_room._preheat_target = 21.0
    office_room._preheat_suppressed = False
    # 'hall' room has default False/None/False — no changes needed

    client = await hass_ws_client()
    await client.send_json_auto_id({"type": f"{DOMAIN}/get_status"})
    msg = await client.receive_json()

    assert msg["success"] is True
    rooms_status = msg["result"]["rooms_status"]

    office_entry = next(
        (r for r in rooms_status if r["area_id"] == "office"), None
    )
    hall_entry = next((r for r in rooms_status if r["area_id"] == "hall"), None)

    assert office_entry is not None, "office missing from rooms_status"
    assert office_entry["preheat_active"] is True
    assert office_entry["preheat_target"] == 21.0
    assert office_entry["preheat_suppressed"] is False

    assert hall_entry is not None, "hall missing from rooms_status"
    assert hall_entry["preheat_active"] is False
    assert hall_entry["preheat_target"] is None
    assert hall_entry["preheat_suppressed"] is False


# ---------------------------------------------------------------------------
# Plan 03, Task 2: Room preheat config validation (D-01, T-12-06)
# and person wakeup_advance_minutes clamp (D-02)
# ---------------------------------------------------------------------------


async def _setup_ws_entry(hass):
    """Set up integration and return entry (mirrors test_calendar.py pattern)."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_ws_set_room_preheat_config(hass, hass_ws_client):
    """set_room_config no longer persists preheat_enabled on the room (GAP-01).

    preheat_enabled has moved to zone scope; the room command silently drops
    the deprecated key.  preheat_max_lead_minutes is still accepted per-room.
    """
    from pytest_homeassistant_custom_component.common import async_mock_service

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = await _setup_ws_entry(hass)
    room_id = "bedroom"

    client = await hass_ws_client()
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_room_config",
            "room_id": room_id,
            "config": {
                "preheat_enabled": True,
                "preheat_max_lead_minutes": 90,
            },
        }
    )
    msg = await client.receive_json()

    assert msg["success"] is True
    persisted = entry.runtime_data.runtime_config.get("rooms", {}).get(
        room_id, {}
    )
    # preheat_enabled must NOT be persisted on the room (GAP-01)
    assert "preheat_enabled" not in persisted, (
        f"Deprecated room preheat_enabled must be dropped, got {persisted}"
    )
    # preheat_max_lead_minutes still persisted per-room
    assert persisted.get("preheat_max_lead_minutes") == 90


async def test_ws_room_max_lead_clamped(hass, hass_ws_client):
    """preheat_max_lead_minutes out of [0, 480] is dropped before persist.

    T-12-06: value 999 dropped; value -5 dropped; non-int ("foo") dropped.
    """
    from pytest_homeassistant_custom_component.common import async_mock_service

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = await _setup_ws_entry(hass)
    room_id = "kitchen"
    client = await hass_ws_client()

    # Case 1: value 999 (out of range) → dropped
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_room_config",
            "room_id": room_id,
            "config": {"preheat_max_lead_minutes": 999},
        }
    )
    await client.receive_json()
    persisted = entry.runtime_data.runtime_config.get("rooms", {}).get(
        room_id, {}
    )
    assert "preheat_max_lead_minutes" not in persisted, (
        f"999 should be dropped, got {persisted}"
    )

    # Case 2: value -5 (negative) → dropped
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_room_config",
            "room_id": room_id,
            "config": {"preheat_max_lead_minutes": -5},
        }
    )
    await client.receive_json()
    persisted = entry.runtime_data.runtime_config.get("rooms", {}).get(
        room_id, {}
    )
    assert "preheat_max_lead_minutes" not in persisted, (
        f"-5 should be dropped, got {persisted}"
    )

    # Case 3: non-int ("foo") → dropped
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_room_config",
            "room_id": room_id,
            "config": {"preheat_max_lead_minutes": "foo"},
        }
    )
    await client.receive_json()
    persisted = entry.runtime_data.runtime_config.get("rooms", {}).get(
        room_id, {}
    )
    assert "preheat_max_lead_minutes" not in persisted, (
        f"'foo' should be dropped, got {persisted}"
    )


async def test_ws_room_enabled_coerced_bool(hass, hass_ws_client):
    """preheat_enabled sent to set_room_config is silently dropped (GAP-01).

    preheat_enabled has moved to zone scope.  Sending it via set_room_config
    (even as a truthy non-bool) must NOT persist any room-level flag.
    """
    from pytest_homeassistant_custom_component.common import async_mock_service

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = await _setup_ws_entry(hass)
    room_id = "study"
    client = await hass_ws_client()

    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_room_config",
            "room_id": room_id,
            "config": {"preheat_enabled": 1},
        }
    )
    msg = await client.receive_json()

    assert msg["success"] is True
    persisted = entry.runtime_data.runtime_config.get("rooms", {}).get(
        room_id, {}
    )
    # GAP-01: deprecated room-level preheat_enabled must be absent
    assert "preheat_enabled" not in persisted, (
        f"Room preheat_enabled must not be persisted, got {persisted}"
    )


# ---------------------------------------------------------------------------
# GAP-01 zone-scope preheat WS command tests
# ---------------------------------------------------------------------------


async def test_ws_set_zone_preheat(hass, hass_ws_client):
    """set_zone_preheat with a custom zone_id writes preheat_enabled to
    zones[zone_id] (GAP-01).

    T-12-11: unknown zone_id returns error; valid zone_id persists bool.
    """
    import uuid as _uuid

    from pytest_homeassistant_custom_component.common import async_mock_service

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = await _setup_ws_entry(hass)
    zone_id = str(_uuid.uuid4())
    # Seed a custom zone into runtime_config
    entry.runtime_data.runtime_config.setdefault("zones", {})[zone_id] = {
        "name": "Upstairs",
        "mode": "time_program",
        "time_program": {},
    }

    client = await hass_ws_client()

    # Enable preheat on the custom zone
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_zone_preheat",
            "zone_id": zone_id,
            "enabled": True,
        }
    )
    msg = await client.receive_json()
    assert msg["success"] is True
    zone = entry.runtime_data.runtime_config["zones"][zone_id]
    assert zone.get("preheat_enabled") is True

    # Disable preheat on the custom zone
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_zone_preheat",
            "zone_id": zone_id,
            "enabled": False,
        }
    )
    msg = await client.receive_json()
    assert msg["success"] is True
    zone = entry.runtime_data.runtime_config["zones"][zone_id]
    assert zone.get("preheat_enabled") is False


async def test_ws_set_zone_preheat_default(hass, hass_ws_client):
    """set_zone_preheat with zone_id="default" writes default_zone.preheat_enabled.

    Phase 14 (D-11): writes to default_zone sub-dict (was flat key
    default_zone_preheat_enabled in GAP-01).
    """
    from pytest_homeassistant_custom_component.common import async_mock_service

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = await _setup_ws_entry(hass)
    client = await hass_ws_client()

    # Enable preheat on the Default Zone
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_zone_preheat",
            "zone_id": "default",
            "enabled": True,
        }
    )
    msg = await client.receive_json()
    assert msg["success"] is True
    # Phase 14 (D-11): reads from default_zone sub-dict
    assert (
        entry.runtime_data.runtime_config["default_zone"].get("preheat_enabled")
        is True
    )

    # Disable preheat on the Default Zone
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_zone_preheat",
            "zone_id": "default",
            "enabled": False,
        }
    )
    msg = await client.receive_json()
    assert msg["success"] is True
    assert (
        entry.runtime_data.runtime_config["default_zone"].get("preheat_enabled")
        is False
    )


# ---------------------------------------------------------------------------
# GAP-01 coordinator zone-scope enable tests
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-06-01 06:30:00")
async def test_preheat_reads_zone_enabled(hass):
    """Room assigned to a custom zone: pre-heat fires iff zone.preheat_enabled.

    T-12-11 / GAP-01: preheat_enabled is read from the zone, not the room.
    """
    import uuid as _uuid

    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )

    hass.states.async_set(
        "climate.office_trv",
        "heat",
        {"temperature": 18.0, "current_temperature": 18.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    zone_id = str(_uuid.uuid4())
    persons_config = {
        "person.alice": {
            "mode": "scheduled",
            "schedule_type": "single",
            "schedule": _MORNING_PRESENT,
            "room_ids": ["office"],
        }
    }
    rooms_config = {
        "office": {
            "zone_id": zone_id,
            "preheat_max_lead_minutes": DEFAULT_PREHEAT_MAX_LEAD_MINUTES,
        }
    }

    # Case 1: zone.preheat_enabled=True → trigger fires
    zones_enabled = {
        zone_id: {
            "name": "Z",
            "mode": "time_program_presences",
            "time_program": _ALL_NORMAL,
            "preheat_enabled": True,
        }
    }
    config = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        zones=zones_enabled,
    )
    data = _make_mock_data(
        runtime_config=config,
        rooms={"office": ["climate.office_trv"]},
    )
    from custom_components.climate_manager.eval_context import EvalContext

    coord = ClimateManagerCoordinator(hass, data)
    now = datetime.datetime(2026, 6, 1, 6, 30, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    office_room = coord._rooms.get("office")
    if office_room is not None:
        office_room._frost_locked = False
        await office_room.compute_preheat(ctx)
    await hass.async_block_till_done()

    assert office_room is not None and office_room._preheat_active is True

    # Case 2: zone.preheat_enabled absent → preheat_active False
    zones_disabled = {
        zone_id: {
            "name": "Z",
            "mode": "time_program_presences",
            "time_program": _ALL_NORMAL,
        }
    }
    config2 = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        zones=zones_disabled,
    )
    data2 = _make_mock_data(
        runtime_config=config2,
        rooms={"office": ["climate.office_trv"]},
    )
    coord2 = ClimateManagerCoordinator(hass, data2)
    ctx2 = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config2["period_temperatures"],
    )
    office_room2 = coord2._rooms.get("office")
    if office_room2 is not None:
        office_room2._frost_locked = False
        await office_room2.compute_preheat(ctx2)
    await hass.async_block_till_done()

    assert office_room2 is None or office_room2._preheat_active is not True


@pytest.mark.freeze_time("2026-06-01 06:30:00")
async def test_preheat_default_zone_enabled(hass):
    """Room with no zone_id: pre-heat fires iff default_zone_preheat_enabled.

    GAP-01: rooms with no zone_id read default_zone_preheat_enabled.
    """
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )

    hass.states.async_set(
        "climate.hall_trv",
        "heat",
        {"temperature": 18.0, "current_temperature": 18.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    persons_config = {
        "person.bob": {
            "mode": "scheduled",
            "schedule_type": "single",
            "schedule": _MORNING_PRESENT,
            "room_ids": ["hall"],
        }
    }
    rooms_config = {
        "hall": {"preheat_max_lead_minutes": DEFAULT_PREHEAT_MAX_LEAD_MINUTES}
    }

    # Case 1: default_zone_preheat_enabled=True → fires
    config = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        default_zone_preheat_enabled=True,
    )
    data = _make_mock_data(
        runtime_config=config,
        rooms={"hall": ["climate.hall_trv"]},
    )
    from custom_components.climate_manager.eval_context import EvalContext

    coord = ClimateManagerCoordinator(hass, data)
    now = datetime.datetime(2026, 6, 1, 6, 30, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
    )
    hall_room = coord._rooms.get("hall")
    if hall_room is not None:
        hall_room._frost_locked = False
        await hall_room.compute_preheat(ctx)
    await hass.async_block_till_done()

    assert hall_room is not None and hall_room._preheat_active is True

    # Case 2: default_zone_preheat_enabled absent → does NOT fire
    config2 = _make_preheat_config(
        persons_config=persons_config,
        rooms_config=rooms_config,
        default_zone_preheat_enabled=False,
    )
    data2 = _make_mock_data(
        runtime_config=config2,
        rooms={"hall": ["climate.hall_trv"]},
    )
    coord2 = ClimateManagerCoordinator(hass, data2)
    ctx2 = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config2["period_temperatures"],
    )
    hall_room2 = coord2._rooms.get("hall")
    if hall_room2 is not None:
        hall_room2._frost_locked = False
        await hall_room2.compute_preheat(ctx2)
    await hass.async_block_till_done()

    assert hall_room2 is None or hall_room2._preheat_active is not True


# ---------------------------------------------------------------------------
# GAP-01 storage migration tests (T-12-13)
# ---------------------------------------------------------------------------


async def test_migration_room_preheat_to_zone(hass):
    """async_load migrates legacy room.preheat_enabled=True to zone scope.

    T-12-13: migration unconditionally pops deprecated room key.
    Variant A: room with zone_id → flag lands on zones[zone_id].
    Variant B: room with no zone_id → flag lands on default_zone_preheat_enabled.
    """
    import uuid as _uuid

    from custom_components.climate_manager.storage import ClimateManagerStore

    zone_id = str(_uuid.uuid4())

    # Variant A: room assigned to a custom zone
    stored_a = {
        "version": 2,
        "global_mode": "time_program",
        "period_temperatures": {},
        "global_time_program": {},
        "zones": {
            zone_id: {
                "name": "Upstairs",
                "mode": "time_program",
                "time_program": {},
            }
        },
        "rooms": {
            "bedroom": {
                "zone_id": zone_id,
                "preheat_enabled": True,
                "preheat_max_lead_minutes": 90,
            }
        },
        "persons": {},
    }

    mock_store_a = AsyncMock()
    mock_store_a.async_load = AsyncMock(return_value=stored_a)
    storage_a = ClimateManagerStore.__new__(ClimateManagerStore)
    storage_a._store = mock_store_a

    result_a = await storage_a.async_load()

    # Flag promoted to zone
    assert result_a["zones"][zone_id].get("preheat_enabled") is True
    # Deprecated room key removed
    assert "preheat_enabled" not in result_a["rooms"]["bedroom"]
    # max_lead still on room
    assert result_a["rooms"]["bedroom"].get("preheat_max_lead_minutes") == 90

    # Variant B: room with no zone_id → Default Zone
    stored_b = {
        "version": 2,
        "global_mode": "time_program",
        "period_temperatures": {},
        "global_time_program": {},
        "zones": {},
        "rooms": {
            "hall": {
                "preheat_enabled": True,
            }
        },
        "persons": {},
    }

    mock_store_b = AsyncMock()
    mock_store_b.async_load = AsyncMock(return_value=stored_b)
    storage_b = ClimateManagerStore.__new__(ClimateManagerStore)
    storage_b._store = mock_store_b

    result_b = await storage_b.async_load()

    # Phase 14 (D-11): GAP-01 flag promoted to default_zone.preheat_enabled
    # (Phase 14 compat shim absorbs the intermediate flat key into default_zone)
    assert result_b["default_zone"].get("preheat_enabled") is True
    # Deprecated room key removed
    assert "preheat_enabled" not in result_b["rooms"]["hall"]


async def test_ws_set_person_wakeup_advance(hass, hass_ws_client):
    """set_person_config with wakeup_advance_minutes=90 persists; 999 is dropped.

    D-02: wakeup_advance_minutes replaces preheat_lead_minutes.
    Legacy preheat_lead_minutes key is mapped to wakeup_advance_minutes.
    """
    from pytest_homeassistant_custom_component.common import async_mock_service

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = await _setup_ws_entry(hass)
    pid = "person.alice"
    client = await hass_ws_client()

    # Valid value: 90 → persisted as wakeup_advance_minutes
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_person_config",
            "person_id": pid,
            "config": {"wakeup_advance_minutes": 90},
        }
    )
    msg = await client.receive_json()
    assert msg["success"] is True
    persisted = entry.runtime_data.runtime_config.get("persons", {}).get(
        pid, {}
    )
    assert persisted.get("wakeup_advance_minutes") == 90

    # Out of range: 999 → dropped
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_person_config",
            "person_id": pid,
            "config": {"wakeup_advance_minutes": 999},
        }
    )
    await client.receive_json()
    persisted = entry.runtime_data.runtime_config.get("persons", {}).get(
        pid, {}
    )
    # Should still be 90 (the previous valid value — 999 was dropped)
    assert persisted.get("wakeup_advance_minutes") == 90

    # Legacy key: preheat_lead_minutes=60 → stored as wakeup_advance_minutes=60
    pid2 = "person.bob"
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/set_person_config",
            "person_id": pid2,
            "config": {"preheat_lead_minutes": 60},
        }
    )
    await client.receive_json()
    persisted2 = entry.runtime_data.runtime_config.get("persons", {}).get(
        pid2, {}
    )
    assert persisted2.get("wakeup_advance_minutes") == 60, (
        f"Legacy preheat_lead_minutes should map to wakeup_advance_minutes: "
        f"{persisted2}"
    )


# ---------------------------------------------------------------------------
# Boiler conditions recorded with each run and sample
# ---------------------------------------------------------------------------


def test_sample_carries_boiler_conditions():
    """Start conditions as is, flow averaged; unknown values left out."""
    from custom_components.climate_manager.preheat import (
        record_flow,
        run_conditions,
        start_conditions,
    )
    from custom_components.climate_manager.vendors import BoilerReadings

    run = start_conditions(
        BoilerReadings(
            outdoor_temp=11.5,
            curve_slope=1.4,
            curve_shift=6.0,
            program="normal",
        )
    )
    for flow in (40.0, None, 61.0):
        record_flow(run, flow)
    start = _dt(2026, 6, 1, 5, 0)
    sample = make_sample(
        start,
        start + datetime.timedelta(minutes=60),
        18.0,
        20.0,
        censored=False,
        conditions=run_conditions(run),
    )
    assert sample["rate"] == 30.0
    assert {k: sample[k] for k in run_conditions(run)} == {
        "outdoor_temp": 11.5,
        "curve_slope": 1.4,
        "curve_shift": 6.0,
        "program": "normal",
        "flow_temp": 50.5,
    }
    assert run_conditions(start_conditions(BoilerReadings())) == {}


@pytest.mark.freeze_time("2026-06-01 06:30:00")  # Monday 06:30 UTC
async def test_run_records_boiler_conditions(hass):
    """The run takes the outdoor temperature at the start and averages the
    flow temperature on every pass (the boiler config's sensors)."""
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )
    from custom_components.climate_manager.eval_context import EvalContext

    hass.states.async_set(
        "climate.salon_trv",
        "heat",
        {"temperature": 18.0, "current_temperature": 18.0},
    )
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("sensor.outdoor", "4.5")
    hass.states.async_set("sensor.flow", "40.0")
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    config = _make_preheat_config(
        global_mode=MODE_TIME_PROGRAM, default_zone_preheat_enabled=True
    )
    config["default_zone"]["time_program"] = {
        day: [
            {"start": "00:00", "mode": PERIOD_REDUCED},
            {"start": "07:00", "mode": PERIOD_NORMAL},
        ]
        for day in _WEEK
    }
    config["boiler"] = {
        "entity_id": "switch.boiler",
        "outdoor_temperature_entity_id": "sensor.outdoor",
        "flow_temperature_entity_id": "sensor.flow",
    }
    data = _make_mock_data(
        runtime_config=config, rooms={"salon": ["climate.salon_trv"]}
    )
    coord = ClimateManagerCoordinator(hass, data)
    room = coord._rooms["salon"]
    room._frost_locked = False

    for minute, flow in ((30, "40.0"), (31, "60.0")):
        hass.states.async_set("sensor.flow", flow)
        await room.compute_preheat(
            EvalContext(
                now=datetime.datetime(2026, 6, 1, 6, minute, tzinfo=TZ),
                hass=hass,
                period_temperatures=config["period_temperatures"],
            )
        )
    await hass.async_block_till_done()

    ip = room._preheat_in_progress
    assert ip["outdoor_temp"] == 4.5
    # The start pass only opens the run: the flow is read from the next.
    assert (ip["flow_sum"], ip["flow_n"]) == (60.0, 1)


# ---------------------------------------------------------------------------
# Dated absences: pre-heat for the return
# ---------------------------------------------------------------------------

# Normal 07–08 and 17–22, Reduced otherwise (a Reduced gap at midday).
_TWO_PEAKS = {
    day: [
        {"start": "00:00", "mode": PERIOD_REDUCED},
        {"start": "07:00", "mode": PERIOD_NORMAL},
        {"start": "08:00", "mode": PERIOD_REDUCED},
        {"start": "17:00", "mode": PERIOD_NORMAL},
        {"start": "22:00", "mode": PERIOD_REDUCED},
    ]
    for day in _WEEK
}


def _trip(end: str, person_ids: list[str] | None = None) -> dict:
    period = {
        "id": "trip",
        "kind": "absent",
        "start": "2026-05-25T08:00",
        "end": end,
    }
    if person_ids is not None:
        period["person_ids"] = person_ids
    return period


async def _preheat_room(
    hass,
    freezer,
    *,
    zone_mode,
    program,
    persons,
    periods,
    now,
    current=18.0,
    rates=(),
    room_config=None,
    settings=None,
):
    """Run one pre-heat pass for a bedroom (18 °C), pre-heat enabled."""
    from custom_components.climate_manager.coordinator import (
        ClimateManagerCoordinator,
    )
    from custom_components.climate_manager.eval_context import EvalContext

    freezer.move_to(now)
    hass.states.async_set(
        "climate.bedroom_trv",
        "heat",
        {"temperature": 18.0, "current_temperature": current},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    preheat_data = empty_preheat_data()
    if rates:
        preheat_data["rooms"]["bedroom"] = {
            "samples": _rate_samples(*rates),
            "run": None,
        }
    config = _make_preheat_config(
        global_mode=zone_mode,
        persons_config=persons,
        rooms_config={"bedroom": room_config or {}},
        default_zone_preheat_enabled=True,
    )
    config["default_zone"]["time_program"] = program
    config["presence_periods"] = periods
    config.update(settings or {})
    data = _make_mock_data(
        runtime_config=config,
        rooms={"bedroom": ["climate.bedroom_trv"]},
        preheat_data=preheat_data,
    )
    coord = ClimateManagerCoordinator(hass, data)
    room = coord._rooms["bedroom"]
    room._frost_locked = False
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures=config["period_temperatures"],
        presence_periods=periods,
    )
    await room.compute_preheat(ctx)
    await hass.async_block_till_done()
    return room


_HA_ALICE = {"person.alice": {"mode": "ha", "room_ids": ["bedroom"]}}


@pytest.mark.parametrize(
    ("hour", "active"),
    [(6, False), (7, True)],
)
async def test_preheat_for_the_return_of_an_ha_tracked_person(
    hass, freezer, hour, active
):
    """HA home tracking has no predictable arrival; a dated absence gives
    one: the return, reached within the learning lead of a return (12 h)."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM_PRESENCES,
        program=_ALL_NORMAL,
        persons=_HA_ALICE,
        periods=[_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, hour, 0),
    )

    assert room._preheat_suppressed is False
    assert room._preheat_active is active
    if active:
        run = room._preheat_in_progress
        assert run["until"] == _dt(2026, 6, 3, 18, 30)
        assert run["target_temp"] == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]


async def test_return_in_a_reduced_gap_targets_the_occupied_setpoint(
    hass, freezer
):
    """A return at 15:00 falls in the Reduced gap between two Normal
    periods, which a present person gets filled: pre-heat to Normal."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM_PRESENCES,
        program=_TWO_PEAKS,
        persons=_HA_ALICE,
        periods=[_trip("2026-06-03T15:00")],
        now=_dt(2026, 6, 3, 14, 0),
    )

    assert room._preheat_active is True
    assert room._preheat_target == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]


@pytest.mark.parametrize(
    ("hour", "minute", "active"),
    [(16, 45, False), (18, 15, True)],
)
async def test_household_absence_moves_the_increase_to_the_return(
    hass, freezer, hour, minute, active
):
    """Time program zone, everyone away until 18:30, 10 min/°C × 2 °C: no
    pre-heat for the 17:00 increase (16:45 is within its 22 min lead),
    pre-heat for the return (30 min lead, +50 %)."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_TWO_PEAKS,
        persons={},
        periods=[_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, hour, minute),
        rates=(10.0, 10.0, 10.0),
    )

    assert room._preheat_active is active
    if active:
        assert room._preheat_in_progress["until"] == _dt(2026, 6, 3, 18, 30)


def _frost_trip(end: str) -> dict:
    return {**_trip(end), "setback": PERIOD_FROST_PROTECTION}


@pytest.mark.parametrize(
    ("hour", "active"),
    [(6, False), (7, True)],
)
async def test_frost_return_learning_starts_at_the_wide_cap(
    hass, freezer, hour, active
):
    """Back at 18:30 from a holiday in Frost protection, the room at 6 °C,
    no rate yet: pre-heat starts 12 h before (not the 120 min learning
    lead), and the run is marked so it teaches no rate."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_ALL_NORMAL,
        persons={},
        periods=[_frost_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, hour, 0),
        current=6.0,
    )

    assert room._preheat_lead == PREHEAT_RETURN_MAX_LEAD_MINUTES
    assert room._preheat_active is active
    if active:
        run = room._preheat_in_progress
        assert run["until"] == _dt(2026, 6, 3, 18, 30)
        assert run["frost_return"] is True
        assert run["max_lead"] == PREHEAT_RETURN_MAX_LEAD_MINUTES


@pytest.mark.parametrize(
    ("rate", "lead"),
    [(30.0, 14 * 30.0 * 1.5), (60.0, PREHEAT_RETURN_MAX_LEAD_MINUTES)],
)
async def test_frost_return_lead_is_rate_times_gap_up_to_the_cap(
    hass, freezer, rate, lead
):
    """A learned rate: rate × the 14 °C gap (+50 %), up to 12 h."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_ALL_NORMAL,
        persons={},
        periods=[_frost_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, 2, 0),
        current=6.0,
        rates=(rate, rate, rate),
    )

    assert room._preheat_lead == pytest.approx(lead)


async def test_reduced_return_learning_starts_at_the_wide_cap(hass, freezer):
    """The same return from a Reduced absence, no rate yet: it starts at
    the 12 h cap too (a bedroom left at 12 °C for a week was late)."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_ALL_NORMAL,
        persons={},
        periods=[_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, 7, 0),
        current=6.0,
    )

    assert room._preheat_lead == PREHEAT_RETURN_MAX_LEAD_MINUTES
    assert room._preheat_active is True
    run = room._preheat_in_progress
    assert run["frost_return"] is False
    assert run["max_lead"] == PREHEAT_RETURN_MAX_LEAD_MINUTES


async def test_reduced_return_lead_goes_beyond_the_room_max_lead(hass, freezer):
    """A learned rate, back from a Reduced absence: rate × the 8 °C gap
    (+50 %) may exceed the room's Max lead time, up to 12 h; the run
    names the period and still teaches a rate."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_ALL_NORMAL,
        persons={},
        periods=[_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, 11, 0),
        current=12.0,
        rates=(40.0, 40.0, 40.0),
    )

    assert room._preheat_lead == pytest.approx(40.0 * 8 * 1.5)
    assert room._preheat_active is True
    run = room._preheat_in_progress
    assert run["return_period"] == "trip"
    assert room.preheat_return_period() == "trip"
    assert run["frost_return"] is False
    assert room._run_sample(run, _dt(2026, 6, 3, 18, 0), False, "x")


@pytest.mark.parametrize("room_lead", [60, 1000])
async def test_return_cap_is_the_setting_not_the_room_max_lead(
    hass, freezer, room_lead
):
    """After an absence of everyone the configured cap applies alone,
    whether the room's Max lead time is below or above it."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_ALL_NORMAL,
        persons={},
        periods=[_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, 13, 0),
        current=6.0,
        room_config={"preheat_max_lead_minutes": room_lead},
        settings={"preheat_return_max_lead_minutes": 360},
    )

    assert room._preheat_lead == 360
    assert room._preheat_active is True
    assert room._preheat_in_progress["max_lead"] == 360


async def test_scheduled_increase_names_no_return_period(hass, freezer):
    """A plain schedule increase, nobody away: no return period."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_TWO_PEAKS,
        persons={},
        periods=[],
        now=_dt(2026, 6, 3, 16, 30),
        current=12.0,
    )

    assert room._preheat_active is True
    assert room._preheat_in_progress["return_period"] is None
    assert room.preheat_return_period() is None


async def test_frost_return_run_gives_no_rate_sample(hass, freezer):
    """The run reaches its target: no sample, the rate stays unlearned."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_ALL_NORMAL,
        persons={},
        periods=[_frost_trip("2026-06-03T18:30")],
        now=_dt(2026, 6, 3, 7, 0),
        current=6.0,
    )
    run = room._preheat_in_progress
    assert room._run_sample(run, _dt(2026, 6, 3, 14, 0), False, "x") is None
    run = {**run, "frost_return": False}
    assert room._run_sample(run, _dt(2026, 6, 3, 14, 0), False, "x")


# ---------------------------------------------------------------------------
# Corner cases (coverage review 2026-11-14)
# ---------------------------------------------------------------------------


def _week(*slots: tuple[str, str]) -> dict:
    return {
        day: [{"start": start, "mode": mode} for start, mode in slots]
        for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    }


async def _next_pass(hass, freezer, room, now):
    from custom_components.climate_manager.eval_context import EvalContext

    freezer.move_to(now)
    await room.compute_preheat(
        EvalContext(
            now=now,
            hass=hass,
            period_temperatures=dict(DEFAULT_PERIOD_TEMPERATURES),
        )
    )
    await hass.async_block_till_done()


async def test_running_preheat_follows_a_moved_period(hass, freezer):
    """Normal moved from 07:00 to 07:30 while pre-heating: the run keeps
    going, aimed at the new start, and is saved."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_week(("00:00", PERIOD_REDUCED), ("07:00", PERIOD_NORMAL)),
        persons={},
        periods=[],
        now=_dt(2026, 6, 1, 6, 0),
    )
    assert room._preheat_in_progress["until"] == _dt(2026, 6, 1, 7, 0)
    store = room._hass._climate_manager_data.preheat_store

    room._zone._time_program = _week(
        ("00:00", PERIOD_REDUCED), ("07:30", PERIOD_NORMAL)
    )
    store.async_save.reset_mock()
    await _next_pass(hass, freezer, room, _dt(2026, 6, 1, 6, 5))

    assert room._preheat_active is True
    assert room._preheat_in_progress["until"] == _dt(2026, 6, 1, 7, 30)
    store.async_save.assert_awaited()


async def test_no_preheat_while_a_warmer_period_runs(hass, freezer):
    """Comfort until 22:00, Reduced for 30 min, then Normal: the room is
    already warmer than Normal, nothing to pre-heat for 22:30."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_week(
            ("00:00", PERIOD_REDUCED),
            ("21:00", PERIOD_COMFORT),
            ("22:00", PERIOD_REDUCED),
            ("22:30", PERIOD_NORMAL),
        ),
        persons={},
        periods=[],
        now=_dt(2026, 6, 1, 21, 50),
    )

    assert room._preheat_active is False
    assert not room._preheat_in_progress


async def test_disabling_preheat_drops_the_overshoot_watch(hass, freezer):
    """Pre-heat switched off while an overshoot was watched: the watch
    ends (it would tune the anticipation on a run that no longer
    exists), and the store is saved."""
    room = await _preheat_room(
        hass,
        freezer,
        zone_mode=MODE_TIME_PROGRAM,
        program=_week(("00:00", PERIOD_REDUCED), ("07:00", PERIOD_NORMAL)),
        persons={},
        periods=[],
        now=_dt(2026, 6, 1, 6, 0),
    )
    entry = room._preheat_store_entry()
    entry["observe"] = {"until": "2026-06-01T08:00:00+00:00", "peak": 20.2}
    store = room._hass._climate_manager_data.preheat_store
    store.async_save.reset_mock()
    room._zone._preheat_enabled = False

    await _next_pass(hass, freezer, room, _dt(2026, 6, 1, 6, 5))

    assert entry["observe"] is None
    assert not room._preheat_in_progress
    store.async_save.assert_awaited()
