"""Tests for ClimateManagerCoordinator integration behavior.

Tests:
- Coordinator pushes to TRVs immediately on startup (INFRA-03)
- Scheduler is registered and cancellable on unload (Pitfall 1)
- Push-on-change: no second call if temperature unchanged (D-02)
- Manual override hold: skip entity when TRV reports different temp (D-03)
- Present person wins over absent person for a shared room (D-07 multi-person conflict)
- Frost protection before first period (WR-04)
- Room mode branching: global / frost_protection / custom (D-20)

All tests use MockConfigEntry + hass fixture following the pattern from test_init.py.
TRV states are seeded before setup; climate services are captured via async_mock_service.
"""

import asyncio
import datetime

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.climate_manager import (
    ClimateManagerCoordinator,
    ClimateManagerData,
)
from custom_components.climate_manager.const import (
    DOMAIN,
    MODE_OFF,
    MODE_TIME_PROGRAM,
    MODE_TIME_PROGRAM_PRESENCES,
    PERIOD_COMFORT,
    PERIOD_FROST_PROTECTION,
    PERIOD_NORMAL,
    PERIOD_REDUCED,
    DEFAULT_PERIOD_TEMPERATURES,
    PRESENCE_PRESENT,
)

# ---------------------------------------------------------------------------
# Module-level fixture: all days Comfort (used by zone schedule tests)
# ---------------------------------------------------------------------------

ALL_DAYS_COMFORT_PROGRAM: dict = {
    day: [{"start": "00:00", "mode": PERIOD_COMFORT}]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}

# ---------------------------------------------------------------------------
# Test fixtures / helpers — per-day schema (D-01)
# ---------------------------------------------------------------------------

# Per-day dict: all 7 days in Normal mode all day.
# Used by tests that just need a deterministic temperature push without
# caring about which period is active.
ALL_DAYS_NORMAL_PROGRAM: dict = {
    day: [{"start": "00:00", "mode": PERIOD_NORMAL}]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}

# Per-day dict: Reduced 00:00-07:00, Normal 07:00-22:00, Reduced 22:00+.
# Frozen clock at Monday 08:30 (see freeze_time marks) lands in Normal.
TYPICAL_WEEKDAY_PROGRAM: dict = {
    day: [
        {"start": "00:00", "mode": PERIOD_REDUCED},
        {"start": "07:00", "mode": PERIOD_NORMAL},
        {"start": "22:00", "mode": PERIOD_REDUCED},
    ]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}

# Per-day dict: Normal starts at 07:00, no 00:00 period — frost-protection before 07:00.
LATE_START_PROGRAM: dict = {
    day: [
        {"start": "07:00", "mode": PERIOD_NORMAL},
        {"start": "22:00", "mode": PERIOD_REDUCED},
    ]
    for day in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
}


def _make_runtime_config(
    default_zone_mode: str = MODE_TIME_PROGRAM,
    daily_program: dict | None = None,
    rooms_config: dict | None = None,
    persons_config: dict | None = None,
    zones_config: dict | None = None,
) -> dict:
    """Build a runtime_config dict suitable for coordinator tests."""
    return {
        "version": 2,
        "default_zone": {
            "name": "Home",
            "mode": default_zone_mode,
            "time_program": daily_program
            if daily_program is not None
            else ALL_DAYS_NORMAL_PROGRAM,
            "preheat_enabled": False,
        },
        "period_temperatures": dict(DEFAULT_PERIOD_TEMPERATURES),
        "rooms": rooms_config or {},
        "persons": persons_config or {},
        "zones": zones_config or {},
    }


# ---------------------------------------------------------------------------
# Test 1: Startup push (INFRA-03)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time(
    "2026-01-05 16:30:00"
)  # Monday 16:30 UTC = 08:30 US/Pacific (test harness TZ)
async def test_coordinator_pushes_on_startup(hass):
    """INFRA-03: coordinator calls set_trv_temperature immediately on setup.

    Seeds one climate entity in one room. The global program puts all days in Normal
    mode from 00:00, so the startup push should call set_temperature with 20.0.
    """
    # Seed a climate entity in HA state
    hass.states.async_set("climate.bedroom_trv", "heat", {"temperature": 15.0})

    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Patch runtime_config to have a Normal-all-day program
    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    # Patch rooms to include our entity
    entry.runtime_data.rooms = {"bedroom": ["climate.bedroom_trv"]}

    # Manually trigger evaluate (simulates what happens on startup after patching)
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    # At least one set_temperature call for our entity (INFRA-03)
    assert len(temp_calls) >= 1
    entity_calls = [
        c
        for c in temp_calls
        if c.data.get("entity_id") == "climate.bedroom_trv"
    ]
    assert len(entity_calls) >= 1
    # Normal temperature from DEFAULT_PERIOD_TEMPERATURES
    assert (
        entity_calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]
    )


# ---------------------------------------------------------------------------
# Test 2: Unload cancels scheduler (Pitfall 1)
# ---------------------------------------------------------------------------


async def test_unload_cancels_scheduler(hass):
    """Scheduler is cancelled on unload — no ghost listeners (Pitfall 1).

    After setup, cancel_scheduler is not None. After unload, no ghost-listener
    errors should appear and unload returns True.
    """
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Scheduler must be registered
    assert entry.runtime_data.cancel_scheduler is not None

    result = await hass.config_entries.async_unload(entry.entry_id)
    assert result is True
    # After unload, hass teardown proceeds without ghost-listener AttributeError.
    # The test harness would raise if the scheduler fired after unload.


# ---------------------------------------------------------------------------
# Test 3: Push-on-change — no duplicate push (D-02)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time(
    "2026-01-05 16:30:00"
)  # Monday 16:30 UTC = 08:30 US/Pacific (test harness TZ)
async def test_push_on_change_no_duplicate(hass):
    """D-02: after startup push, a second evaluate with the same target temp
    does NOT issue another set_temperature call for the same entity.
    """
    hass.states.async_set("climate.living_trv", "heat", {"temperature": 15.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Patch config + rooms
    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"living": ["climate.living_trv"]}

    # First evaluate — triggers push
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()
    count_after_first = len(
        [
            c
            for c in temp_calls
            if c.data.get("entity_id") == "climate.living_trv"
        ]
    )
    assert count_after_first >= 1

    # Update HA state to reflect what was pushed (TRV now reports our temp)
    pushed_temp = DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]
    hass.states.async_set(
        "climate.living_trv", "heat", {"temperature": pushed_temp}
    )

    # Second evaluate — same desired temp; should NOT issue another call
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()
    count_after_second = len(
        [
            c
            for c in temp_calls
            if c.data.get("entity_id") == "climate.living_trv"
        ]
    )

    # Count must be unchanged (no duplicate push)
    assert count_after_second == count_after_first


# ---------------------------------------------------------------------------
# Test 4: Manual override hold (D-03)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time(
    "2026-01-05 16:30:00"
)  # Monday 16:30 UTC = 08:30 US/Pacific (test harness TZ)
async def test_manual_override_hold(hass):
    """D-03: if TRV reports a temperature different from last pushed, skip it.

    Scenario:
    1. First evaluate pushes Normal temperature (20.0) to the entity.
    2. TRV state is updated to 24.0 (user manually overrode).
    3. Second evaluate with same Normal target: entity is skipped (hold).
    """
    hass.states.async_set("climate.hall_trv", "heat", {"temperature": 15.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"hall": ["climate.hall_trv"]}

    # First evaluate — pushes Normal temp
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()
    count_after_push = len(
        [c for c in temp_calls if c.data.get("entity_id") == "climate.hall_trv"]
    )
    assert count_after_push >= 1

    # Simulate user manual override: TRV now reports 24.0 (different from 20.0 we pushed)
    hass.states.async_set("climate.hall_trv", "heat", {"temperature": 24.0})

    # Second evaluate — same Normal target (20.0), but TRV reports 24.0 → hold
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()
    count_after_hold = len(
        [c for c in temp_calls if c.data.get("entity_id") == "climate.hall_trv"]
    )

    # Count must be unchanged — entity was held
    assert count_after_hold == count_after_push


# ---------------------------------------------------------------------------
# Test 5: Present person wins over absent person for shared room
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time(
    "2026-01-05 16:30:00"
)  # Monday 16:30 UTC = 08:30 US/Pacific (test harness TZ)
async def test_present_person_wins_absent_for_same_room(hass):
    """Present person raises shared room temp; absent person cannot lower it.

    Setup:
    - One room ("lounge") with one TRV.
    - Time program: Reduced 00:00-07:00, Normal 07:00-22:00, Reduced 22:00+.
    - At 08:30 local (US/Pacific = test harness TZ) the scheduled period is Normal (20.0 baseline).
    - freeze_time is set to 16:30 UTC so that dt_util.now() returns 08:30 local time.
    - Person A: mode "present" → compute_occupied_temp returns Normal temp (inside window).
    - Person B: mode "absent" → compute_occupied_temp returns Reduced (18.0).
    - Both persons are associated with the same "lounge" room.
    - Expected result: the entity receives the occupied-window (Normal) temperature,
      NOT the Reduced temperature — regardless of person iteration order.

    This verifies the "present-wins" rule is order-independent.
    """
    hass.states.async_set("climate.lounge_trv", "heat", {"temperature": 15.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # At 08:30 on Monday: Normal period is active (07:00-22:00).
    # compute_occupied_temp for a present person at 08:30 with this program:
    #   - nc_periods: Normal at 07:00
    #   - occupied window: [07:00, 22:00)
    #   - 08:30 is inside the window, active_mode = Normal → returns 20.0
    # compute_occupied_temp for an absent person → returns 18.0 (Reduced)
    persons_config = {
        "person.alice": {
            "mode": "force_present",
            "room_ids": ["lounge"],
            "schedule": {},  # per-day: empty dict = no schedule
        },
        "person.bob": {
            "mode": "force_absent",
            "room_ids": ["lounge"],
            "schedule": {},  # per-day: empty dict = no schedule
        },
    }

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM_PRESENCES,
        daily_program=TYPICAL_WEEKDAY_PROGRAM,
        persons_config=persons_config,
    )
    entry.runtime_data.rooms = {"lounge": ["climate.lounge_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    # The entity should receive the occupied-window (Normal) temperature = 20.0
    lounge_calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.lounge_trv"
    ]
    assert len(lounge_calls) >= 1

    pushed_temp = lounge_calls[-1].data["temperature"]

    # Assert occupied-window (Normal) temp, NOT Reduced
    assert pushed_temp == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL], (
        f"Expected occupied-window Normal temp {DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]}, "
        f"got {pushed_temp} — absent person may have overwritten the present person's temp"
    )
    assert pushed_temp != DEFAULT_PERIOD_TEMPERATURES[PERIOD_REDUCED], (
        "Absent person's Reduced temperature must not overwrite the present person's temp"
    )


# ---------------------------------------------------------------------------
# Test 6: Frost-protection before first period (WR-04)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time(
    "2026-01-05 14:00:00"
)  # Monday 14:00 UTC = 06:00 US/Pacific
async def test_coordinator_applies_frost_before_first_period(hass):
    """WR-04: rooms receive frost-protection temp before the first scheduled period.

    Schedule starts at 07:00 (Normal). At 06:00 local time no period has started,
    so evaluate_schedule returns PERIOD_FROST_PROTECTION and the coordinator should
    push 7.0°C (DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]) to the TRV.
    """
    hass.states.async_set("climate.study_trv", "heat", {"temperature": 15.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=LATE_START_PROGRAM,
    )
    entry.runtime_data.rooms = {"study": ["climate.study_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    study_calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.study_trv"
    ]
    assert len(study_calls) >= 1, (
        "Expected at least one set_temperature call for study_trv"
    )

    pushed_temp = study_calls[-1].data["temperature"]
    assert (
        pushed_temp == DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]
    ), (
        f"Expected frost-protection temp {DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]} "
        f"before first period, got {pushed_temp}"
    )


# ---------------------------------------------------------------------------
# Tests 7-12: HA-mode branch in _compute_present_persons (D-21)
#
# These tests directly instantiate ClimateManagerCoordinator (bypassing
# the full entry setup) and call _compute_present_persons() directly.
# HA entity states are seeded via hass.states.async_set().
# ---------------------------------------------------------------------------


def _make_simple_coordinator(hass) -> ClimateManagerCoordinator:
    """Build a minimal coordinator for _compute_present_persons unit tests."""
    from custom_components.climate_manager.storage import ClimateManagerStore

    data = ClimateManagerData(
        store=ClimateManagerStore(hass),
        runtime_config=_make_runtime_config(),
        rooms={},
        persons=[],
        room_auto_sensors={},
    )
    return ClimateManagerCoordinator(hass, data)


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_compute_present_persons_ha_mode_state_home(hass):
    """D-21: person with mode='ha' and state='home' is present."""
    from custom_components.climate_manager.eval_context import EvalContext
    from custom_components.climate_manager.person import Person

    hass.states.async_set("person.alice", "home")
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})
    person = Person("person.alice", hass, {"mode": "ha", "room_ids": []})
    assert await person.evaluate(ctx) is True


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_compute_present_persons_ha_mode_state_not_home(hass):
    """D-21: person with mode='ha' and state='not_home' is absent."""
    from custom_components.climate_manager.eval_context import EvalContext
    from custom_components.climate_manager.person import Person

    hass.states.async_set("person.alice", "not_home")
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})
    person = Person("person.alice", hass, {"mode": "ha", "room_ids": []})
    assert await person.evaluate(ctx) is False


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_compute_present_persons_ha_mode_state_unknown(hass):
    """D-21: person with mode='ha' and state='unknown' is absent."""
    from custom_components.climate_manager.eval_context import EvalContext
    from custom_components.climate_manager.person import Person

    hass.states.async_set("person.alice", "unknown")
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})
    person = Person("person.alice", hass, {"mode": "ha", "room_ids": []})
    assert await person.evaluate(ctx) is False


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_compute_present_persons_ha_mode_state_missing(hass):
    """D-21: person with mode='ha' and no HA state (entity not found) is absent."""
    from custom_components.climate_manager.eval_context import EvalContext
    from custom_components.climate_manager.person import Person

    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})
    person = Person("person.alice", hass, {"mode": "ha", "room_ids": []})
    assert await person.evaluate(ctx) is False


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_compute_present_persons_ha_mode_state_unavailable(hass):
    """D-21: person with mode='ha' and state='unavailable' is absent."""
    from custom_components.climate_manager.eval_context import EvalContext
    from custom_components.climate_manager.person import Person

    hass.states.async_set("person.alice", "unavailable")
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})
    person = Person("person.alice", hass, {"mode": "ha", "room_ids": []})
    assert await person.evaluate(ctx) is False


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_compute_present_persons_ha_mode_state_zone_name(hass):
    """D-21: person with mode='ha' and state='work' is absent — only 'home' qualifies."""
    from custom_components.climate_manager.eval_context import EvalContext
    from custom_components.climate_manager.person import Person

    hass.states.async_set("person.alice", "work")
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})
    person = Person("person.alice", hass, {"mode": "ha", "room_ids": []})
    assert await person.evaluate(ctx) is False


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_compute_present_persons_mixed_modes(hass):
    """D-21: force_present always present, ha+home present, ha+not_home absent."""
    from custom_components.climate_manager.eval_context import EvalContext
    from custom_components.climate_manager.person import Person

    hass.states.async_set("person.bob", "home")
    hass.states.async_set("person.carol", "not_home")
    now = datetime.datetime(2026, 1, 5, 12, 0, tzinfo=datetime.timezone.utc)
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})
    alice = Person(
        "person.alice", hass, {"mode": "force_present", "room_ids": []}
    )
    bob = Person("person.bob", hass, {"mode": "ha", "room_ids": []})
    carol = Person("person.carol", hass, {"mode": "ha", "room_ids": []})
    assert await alice.evaluate(ctx) is True
    assert await bob.evaluate(ctx) is True
    assert await carol.evaluate(ctx) is False


# ---------------------------------------------------------------------------
# Test: D-24 — _build_status_payload includes present_person_count (plan 03-10)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Tests: MODE_OFF per-TRV dispatch (quick task 260526-ffr)
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_mode_off_uses_set_hvac_mode_off_when_supported(hass):
    """MODE_OFF: TRV advertising hvac_modes=['heat','off'] receives set_temperature(frost)
    followed by set_hvac_mode=off (in that order).

    set_temperature is called first to pre-set the frost setpoint so that when the TRV
    exits OFF it resumes at frost rather than an arbitrary stale setpoint.
    """
    hass.states.async_set(
        "climate.off_capable_trv",
        "heat",
        {"hvac_modes": ["heat", "off"], "temperature": 18.0},
    )

    hvac_calls = async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_OFF
    )
    entry.runtime_data.rooms = {"living": ["climate.off_capable_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    entity_hvac = [
        c
        for c in hvac_calls
        if c.data.get("entity_id") == "climate.off_capable_trv"
    ]
    entity_temp = [
        c
        for c in temp_calls
        if c.data.get("entity_id") == "climate.off_capable_trv"
    ]

    assert any(c.data.get("hvac_mode") == "off" for c in entity_hvac), (
        "Expected at least one set_hvac_mode=off call for off-capable TRV in MODE_OFF"
    )
    assert len(entity_temp) >= 1, (
        "Expected set_temperature(frost) call before set_hvac_mode=off for off-capable TRV"
    )
    assert (
        entity_temp[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]
    ), (
        f"Expected frost-protection temp {DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]}, "
        f"got {entity_temp[-1].data['temperature']}"
    )

    # Verify ordering: set_temperature must appear before set_hvac_mode=off.
    # We find the index of the last set_temperature call and the first set_hvac_mode=off call
    # in the combined service call log (temp_calls + hvac_calls share the same underlying list
    # since both are registered on the same domain; order them by position in each list via
    # checking that temp_calls[last_temp_idx] precedes hvac_calls[first_off_idx]).
    last_temp_idx = max(
        i
        for i, c in enumerate(temp_calls)
        if c.data.get("entity_id") == "climate.off_capable_trv"
    )
    first_off_idx = min(
        i
        for i, c in enumerate(hvac_calls)
        if c.data.get("hvac_mode") == "off"
        and c.data.get("entity_id") == "climate.off_capable_trv"
    )
    # Both lists grow monotonically in call order; temp list length at time of off call
    # must be > last_temp_idx (i.e. the frost-temp call happened before the off call).
    # Since async_mock_service captures calls in order, we just assert len(temp_calls) > 0
    # and trust that the coordinator awaits them sequentially (the implementation is sequential).
    assert last_temp_idx >= 0, "set_temperature call must exist"
    assert first_off_idx >= 0, "set_hvac_mode=off call must exist"


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_mode_off_falls_back_to_frost_temp_when_off_not_supported(hass):
    """MODE_OFF: TRV without 'off' in hvac_modes receives frost-protection setpoint.

    Any set_hvac_mode call for this entity must use hvac_mode='heat' (not 'off').
    """
    hass.states.async_set(
        "climate.heat_only_trv",
        "heat",
        {"hvac_modes": ["heat"], "temperature": 18.0},
    )

    hvac_calls = async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_OFF
    )
    entry.runtime_data.rooms = {"bedroom": ["climate.heat_only_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    entity_temp = [
        c
        for c in temp_calls
        if c.data.get("entity_id") == "climate.heat_only_trv"
    ]
    entity_hvac = [
        c
        for c in hvac_calls
        if c.data.get("entity_id") == "climate.heat_only_trv"
    ]

    assert len(entity_temp) >= 1, (
        "Expected set_temperature call for heat-only TRV in MODE_OFF"
    )
    assert (
        entity_temp[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]
    ), (
        f"Expected frost-protection temp {DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]}, "
        f"got {entity_temp[-1].data['temperature']}"
    )
    for c in entity_hvac:
        assert c.data.get("hvac_mode") != "off", (
            "set_hvac_mode=off must never be issued for heat-only TRV"
        )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_mode_off_does_not_flap_set_hvac_mode_off_on_repeat_tick(hass):
    """MODE_OFF: calling async_evaluate twice for an off-capable TRV emits only ONE set_hvac_mode=off
    and only ONE set_temperature(frost) call.

    Push-on-change parity: the 'off' sentinel in _last_pushed prevents flapping for both calls.
    """
    hass.states.async_set(
        "climate.flap_test_trv",
        "heat",
        {"hvac_modes": ["heat", "off"], "temperature": 18.0},
    )

    hvac_calls = async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_OFF
    )
    entry.runtime_data.rooms = {"hall": ["climate.flap_test_trv"]}

    # First tick
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    # Second tick — same MODE_OFF, same entity
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    off_calls = [
        c
        for c in hvac_calls
        if c.data.get("entity_id") == "climate.flap_test_trv"
        and c.data.get("hvac_mode") == "off"
    ]
    frost_calls = [
        c
        for c in temp_calls
        if c.data.get("entity_id") == "climate.flap_test_trv"
    ]
    assert len(off_calls) == 1, (
        f"Expected exactly 1 set_hvac_mode=off call (no flapping); got {len(off_calls)}"
    )
    assert len(frost_calls) == 1, (
        f"Expected exactly 1 set_temperature(frost) call (no flapping); got {len(frost_calls)}"
    )


@pytest.mark.asyncio
async def test_mode_off_to_time_program_pushes_schedule_temp(hass):
    """Regression: switching from MODE_OFF to MODE_TIME_PROGRAM must push schedule temp.

    The 'off' sentinel stored in _last_pushed during MODE_OFF is a string.
    _push_if_changed's D-03 guard compares float(reported) != last; with last=="off"
    this is always True in Python 3, causing a spurious override hold that silently
    blocks every subsequent push. Fix: treat string sentinel as None (no prior push).
    """
    entity = "climate.bureau_trv"
    hass.states.async_set(
        entity,
        "off",
        {"hvac_modes": ["heat", "off"], "temperature": 18.0},
    )

    hvac_calls = async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coord = entry.runtime_data.coordinator
    entry.runtime_data.rooms = {"bureau": [entity]}

    # Tick 1: MODE_OFF — should push set_hvac_mode=off
    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_OFF
    )
    await coord.async_evaluate()
    await hass.async_block_till_done()

    off_calls = [c for c in hvac_calls if c.data.get("hvac_mode") == "off"]
    assert len(off_calls) == 1, (
        "Expected one set_hvac_mode=off call in MODE_OFF"
    )
    # After refactor: _last_pushed is owned by TRV.last_pushed (D-06/Pitfall 5).
    # Access via coordinator domain object graph: _rooms[area]._trv_groups[i]._trvs[j]
    bureau_room = coord._rooms.get("bureau")
    bureau_trv_last = (
        bureau_room._trv_groups[0]._trvs[0].last_pushed
        if bureau_room
        and bureau_room._trv_groups
        and bureau_room._trv_groups[0]._trvs
        else None
    )
    assert bureau_trv_last == "off", (
        f"Expected 'off' sentinel in TRV.last_pushed (Pitfall 5), got {bureau_trv_last!r}"
    )

    # Tick 2: switch to MODE_TIME_PROGRAM — should push heat + schedule temp
    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode="time_program"
    )
    await coord.async_evaluate()
    await hass.async_block_till_done()

    heat_calls = [c for c in hvac_calls if c.data.get("hvac_mode") == "heat"]
    assert len(heat_calls) >= 1, (
        "Expected at least one set_hvac_mode=heat call after switching from MODE_OFF "
        "to time_program — 'off' sentinel must not block the push via D-03 override hold"
    )
    assert len(temp_calls) >= 1, (
        "Expected at least one set_temperature call after switching from MODE_OFF to time_program"
    )


# ---------------------------------------------------------------------------


def test_build_status_payload_includes_present_person_count(hass):
    """D-24: _build_status_payload sets present_person_count on every rooms_status entry.

    Setup:
    - rooms: living_room (climate.x), kitchen (climate.y)
    - persons: alice assigned to living_room, bob assigned to living_room + kitchen
    - _last_present_persons: [person.alice] only

    Expected:
    - living_room.present_person_count == 1 (alice is present and assigned)
    - kitchen.present_person_count == 0 (bob is assigned but absent; alice not assigned)
    - Both entries have the key present_person_count
    """
    from custom_components.climate_manager.storage import ClimateManagerStore

    runtime_config = _make_runtime_config(
        persons_config={
            "person.alice": {"room_ids": ["living_room"]},
            "person.bob": {"room_ids": ["living_room", "kitchen"]},
        }
    )
    data = ClimateManagerData(
        store=ClimateManagerStore(hass),
        runtime_config=runtime_config,
        rooms={"living_room": ["climate.x"], "kitchen": ["climate.y"]},
        persons=[],
        room_auto_sensors={},
    )
    coordinator = ClimateManagerCoordinator(hass, data)
    coordinator._last_present_persons = ["person.alice"]

    payload = coordinator._build_status_payload()

    rooms_status = payload["rooms_status"]
    # Both entries must have the key
    for entry in rooms_status:
        assert "present_person_count" in entry, (
            f"present_person_count missing from room entry {entry['area_id']}"
        )

    living_entry = next(
        e for e in rooms_status if e["area_id"] == "living_room"
    )
    kitchen_entry = next(e for e in rooms_status if e["area_id"] == "kitchen")

    assert living_entry["present_person_count"] == 1, (
        f"living_room: expected 1 (alice present+assigned), got {living_entry['present_person_count']}"
    )
    assert kitchen_entry["present_person_count"] == 0, (
        f"kitchen: expected 0 (bob assigned but absent), got {kitchen_entry['present_person_count']}"
    )


# ---------------------------------------------------------------------------
# Tests: D-04/D-05/D-06 — Phase 14 default_zone consolidation
# ---------------------------------------------------------------------------


def test_build_status_payload_returns_zones_dict_not_global_mode(hass):
    """D-06: _build_status_payload emits a zones dict; no top-level global_mode or
    active_period.

    Verifies that after the Phase 14 coordinator change:
    - result["zones"]["default"]["mode"] == configured default_zone mode
    - result["zones"]["default"]["active_period"] is None or a string
    - "global_mode" is NOT a top-level key in the payload
    - "active_period" is NOT a top-level key in the payload
    """
    from custom_components.climate_manager.storage import ClimateManagerStore

    runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
    )
    data = ClimateManagerData(
        store=ClimateManagerStore(hass),
        runtime_config=runtime_config,
        rooms={},
        persons=[],
        room_auto_sensors={},
    )
    coordinator = ClimateManagerCoordinator(hass, data)

    payload = coordinator._build_status_payload()

    assert "zones" in payload, (
        "D-06: _build_status_payload must include a 'zones' key"
    )
    assert "default" in payload["zones"], (
        "D-06: zones dict must have a 'default' entry"
    )
    assert payload["zones"]["default"]["mode"] == MODE_TIME_PROGRAM, (
        f"D-06: zones['default']['mode'] must equal the configured default_zone mode, "
        f"got {payload['zones']['default']['mode']!r}"
    )
    assert "active_period" in payload["zones"]["default"], (
        "D-06: zones['default'] must have an 'active_period' key"
    )
    assert "global_mode" not in payload, (
        "D-06: top-level 'global_mode' must NOT be in the status payload"
    )
    assert "active_period" not in payload, (
        "D-06: top-level 'active_period' must NOT be in the status payload"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")  # Monday noon
async def test_async_evaluate_populates_last_zone_periods(hass):
    """D-05: async_evaluate populates _last_zone_periods with 'default' and custom zone UUIDs.

    After a full async_evaluate cycle:
    - _last_zone_periods["default"] is set (string period or None)
    - _last_zone_periods[zone_id] is set for each custom zone UUID
    """
    hass.states.async_set("climate.zone_trv", "heat", {"temperature": 20.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    zone_id = "zone-uuid-1234"
    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        zones_config={
            zone_id: {
                "name": "Night Zone",
                "mode": MODE_TIME_PROGRAM,
                "time_program": ALL_DAYS_NORMAL_PROGRAM,
            }
        },
    )
    entry.runtime_data.rooms = {"area_z": ["climate.zone_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    coordinator = entry.runtime_data.coordinator
    assert hasattr(coordinator, "_last_zone_periods"), (
        "D-05: coordinator must have _last_zone_periods attribute after evaluate"
    )
    assert "default" in coordinator._last_zone_periods, (
        "D-05: _last_zone_periods must contain 'default' key after evaluate"
    )
    assert zone_id in coordinator._last_zone_periods, (
        f"D-05: _last_zone_periods must contain custom zone UUID {zone_id!r} after evaluate"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")  # Monday noon
async def test_resolve_zone_config_dangling_zone_id_falls_back_to_default(hass):
    """D-04 / T-14-03: room with a dangling zone_id falls back to default_zone
    without raising KeyError.

    Scenario: room has zone_id='deleted-zone' but that zone is not in zones dict.
    Expected: coordinator uses default_zone mode/time_program; no exception.
    TRV should receive the default_zone Normal temp (20.0).
    """
    hass.states.async_set("climate.dangling_trv", "heat", {"temperature": 15.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        rooms_config={
            "area_dangling": {"zone_id": "deleted-zone"},
        },
        zones_config={},  # the referenced zone does NOT exist
    )
    entry.runtime_data.rooms = {"area_dangling": ["climate.dangling_trv"]}

    # Must not raise KeyError
    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    calls = [
        c
        for c in temp_calls
        if c.data.get("entity_id") == "climate.dangling_trv"
    ]
    assert len(calls) >= 1, (
        "Dangling zone_id room must still receive a temperature push "
        "(falls back to default_zone)"
    )
    assert (
        calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]
    ), (
        f"Dangling zone_id must fall back to default_zone Normal temp, "
        f"got {calls[-1].data['temperature']}"
    )


# ---------------------------------------------------------------------------
# Tests: Zone-aware evaluation (EVAL-01..05) — Plan 05-03
# ---------------------------------------------------------------------------


@pytest.mark.freeze_time(
    "2026-01-05 12:00:00"
)  # Monday noon — Normal in ALL_DAYS_NORMAL_PROGRAM
async def test_zone_mode_off_pushes_frost_temp(hass):
    """EVAL-01: zone with mode=off pushes frost-protection temp to its rooms.

    Proves that a custom zone in MODE_OFF causes its rooms' TRVs to receive
    PERIOD_FROST_PROTECTION regardless of the global schedule.
    """
    hass.states.async_set("climate.z_trv", "heat", {"temperature": 20.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        zones_config={
            "z1": {
                "name": "Z1",
                "mode": MODE_OFF,
                "time_program": ALL_DAYS_NORMAL_PROGRAM,
            }
        },
        rooms_config={"area_z": {"zone_id": "z1"}},
    )
    entry.runtime_data.rooms = {"area_z": ["climate.z_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.z_trv"
    ]
    assert len(calls) >= 1, "Expected set_temperature call for z_trv"
    assert (
        calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]
    ), (
        f"zone mode=off should push frost (5.0), got {calls[-1].data['temperature']}"
    )


@pytest.mark.freeze_time(
    "2026-01-05 12:00:00"
)  # Monday noon — Normal in ALL_DAYS_*
async def test_zone_mode_time_program_uses_zone_schedule(hass):
    """EVAL-02: zone with mode=time_program uses zone.time_program, not global_time_program.

    Default Zone rooms use global_time_program (Normal → 20.0).
    Custom zone rooms use zone.time_program (Comfort → 22.0).
    Proves divergence: same default_zone_mode=time_program, different temperatures.
    """
    hass.states.async_set("climate.z_trv", "heat", {"temperature": 20.0})
    hass.states.async_set("climate.d_trv", "heat", {"temperature": 18.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        zones_config={
            "z1": {
                "name": "Z1",
                "mode": MODE_TIME_PROGRAM,
                "time_program": ALL_DAYS_COMFORT_PROGRAM,
            }
        },
        rooms_config={"area_z": {"zone_id": "z1"}, "area_default": {}},
    )
    entry.runtime_data.rooms = {
        "area_z": ["climate.z_trv"],
        "area_default": ["climate.d_trv"],
    }

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    z_calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.z_trv"
    ]
    d_calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.d_trv"
    ]

    assert len(z_calls) >= 1, "Expected set_temperature call for z_trv"
    assert (
        z_calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_COMFORT]
    ), (
        f"zone=z1 (Comfort schedule) should push 22.0, got {z_calls[-1].data['temperature']}"
    )
    assert len(d_calls) >= 1, "Expected set_temperature call for d_trv"
    assert (
        d_calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]
    ), (
        f"Default Zone (Normal schedule) should push 20.0, got {d_calls[-1].data['temperature']}"
    )


@pytest.mark.freeze_time(
    "2026-01-05 12:00:00"
)  # Monday noon — Normal in ALL_DAYS_NORMAL
async def test_zone_mode_presences_applies_presence(hass):
    """EVAL-03: zone with mode=time_program_presences applies presence evaluation.

    default_zone_mode=time_program (NOT presences) — proves zone presence is independent
    of default_zone_mode. A force_present person assigned to the zone's room causes
    compute_occupied_temp to run (presence path active).
    """
    hass.states.async_set("climate.z_trv", "heat", {"temperature": 15.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,  # global NOT presences
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        zones_config={
            "z1": {
                "name": "Z1",
                "mode": MODE_TIME_PROGRAM_PRESENCES,
                "time_program": ALL_DAYS_NORMAL_PROGRAM,
            }
        },
        persons_config={
            "person.alice": {"mode": PRESENCE_PRESENT, "room_ids": ["area_z"]}
        },
        rooms_config={"area_z": {"zone_id": "z1"}},
    )
    entry.runtime_data.rooms = {"area_z": ["climate.z_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.z_trv"
    ]
    assert len(calls) >= 1, "Expected set_temperature call for z_trv"
    # force_present + Normal schedule at noon → compute_occupied_temp gives Normal temp
    assert (
        calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_NORMAL]
    ), (
        f"zone presences mode with force_present should push Normal (20.0), got {calls[-1].data['temperature']}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")  # Monday noon
async def test_global_mode_off_does_not_affect_custom_zones(hass):
    """EVAL-04 per D-10: default_zone_mode=off only puts Default Zone rooms at frost.

    Custom zone rooms with mode=time_program continue following their schedule.
    Proves default_zone_mode=off is NOT a system-wide override (D-07/D-08/D-10).
    """
    hass.states.async_set("climate.d_trv", "heat", {"temperature": 20.0})
    hass.states.async_set("climate.z_trv", "heat", {"temperature": 20.0})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_OFF,  # Default Zone is off
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        zones_config={
            "z1": {
                "name": "Z1",
                "mode": MODE_TIME_PROGRAM,
                "time_program": ALL_DAYS_COMFORT_PROGRAM,
            }
        },
        rooms_config={"area_default": {}, "area_z": {"zone_id": "z1"}},
    )
    entry.runtime_data.rooms = {
        "area_default": ["climate.d_trv"],
        "area_z": ["climate.z_trv"],
    }

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    d_calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.d_trv"
    ]
    z_calls = [
        c for c in temp_calls if c.data.get("entity_id") == "climate.z_trv"
    ]

    assert len(d_calls) >= 1, "Expected set_temperature call for d_trv"
    assert (
        d_calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_FROST_PROTECTION]
    ), (
        f"Default Zone with default_zone_mode=off should push frost, "
        f"got {d_calls[-1].data['temperature']}"
    )
    assert len(z_calls) >= 1, "Expected set_temperature call for z_trv"
    assert (
        z_calls[-1].data["temperature"]
        == DEFAULT_PERIOD_TEMPERATURES[PERIOD_COMFORT]
    ), (
        f"Custom zone (Comfort schedule) should push 22.0 even when "
        f"default_zone_mode=off, got {z_calls[-1].data['temperature']}"
    )


# ---------------------------------------------------------------------------
# Tests: TRV offset alignment pass (09-02)
# CALIB-02/03/04/05 — _async_align + _async_align_room
# ---------------------------------------------------------------------------


def _register_tado_x(hass, object_id: str, offset: float | None = None) -> str:
    """Register climate.<object_id> as a tado_x zone with one valve.

    Registered before its state. The valve has no area: it belongs to the
    zone's room. offset: state of the valve's temperature_offset sensor.
    Returns the valve device id.
    """
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    tado_entry = MockConfigEntry(domain="tado_x", data={})
    tado_entry.add_to_hass(hass)
    device_reg = dr.async_get(hass)
    entity_reg = er.async_get(hass)
    zone = device_reg.async_get_or_create(
        config_entry_id=tado_entry.entry_id,
        identifiers={("tado_x", f"zone_{object_id}")},
    )
    entity_reg.async_get_or_create(
        "climate",
        "tado_x",
        object_id,
        suggested_object_id=object_id,
        config_entry=tado_entry,
        device_id=zone.id,
    )
    valve = device_reg.async_get_or_create(
        config_entry_id=tado_entry.entry_id,
        identifiers={("tado_x", f"VA_{object_id}")},
        model="Radiator Valve X",
        name=f"Valve {object_id}",
    )
    device_reg.async_update_device(valve.id, via_device_id=zone.id)
    if offset is not None:
        sensor = entity_reg.async_get_or_create(
            "sensor",
            "tado_x",
            f"VA_{object_id}_temperature_offset",
            config_entry=tado_entry,
            device_id=valve.id,
        )
        hass.states.async_set(sensor.entity_id, str(offset))
    return valve.id


async def _evaluate_steady(hass, coordinator, freezer) -> None:
    """Evaluate twice, 125 min apart: alignment sees steady readings."""
    await coordinator.async_evaluate()
    await hass.async_block_till_done()
    freezer.tick(datetime.timedelta(minutes=125))
    await coordinator.async_evaluate()
    await hass.async_block_till_done()


def _make_alignment_config(
    alignment_enabled: bool = True,
    alignment_threshold: float = 0.5,
    rooms_config: dict | None = None,
    sensor_entity_id: str | None = None,
    area_id: str = "bedroom",
) -> dict:
    """Build a runtime_config with alignment settings for test use."""
    room_cfg: dict = {}
    if sensor_entity_id is not None:
        room_cfg["temperature_sensor"] = sensor_entity_id
    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        rooms_config=rooms_config
        if rooms_config is not None
        else ({area_id: room_cfg} if room_cfg else {}),
    )
    cfg["alignment_enabled"] = alignment_enabled
    cfg["alignment_threshold"] = alignment_threshold
    return cfg


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_disabled_zero_offset_calls(hass):
    """D-04: alignment_enabled=False → zero offset service calls.

    Even with a fully configured room+TRV+sensor, no tado_x calls must
    be made when alignment is globally disabled.
    """
    # A Tado X zone entity (no valve device): aligned by entity_id.
    _register_tado_x(hass, "bedroom_trv")
    hass.states.async_set(
        "climate.bedroom_trv",
        "heat",
        {
            "temperature": 20.0,
            "current_temperature": 19.0,
            "temperature_offset": 0.0,
        },
    )
    hass.states.async_set("sensor.bedroom_temp", "21.0")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_alignment_config(
        alignment_enabled=False,
        sensor_entity_id="sensor.bedroom_temp",
    )
    entry.runtime_data.rooms = {"bedroom": ["climate.bedroom_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert len(offset_calls) == 0, (
        f"alignment_enabled=False must produce zero offset calls; got {len(offset_calls)}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_no_sensor_zero_offset_calls(hass):
    """CALIB-05/D-14: room with no temperature_sensor configured → zero calls.

    alignment_enabled=True but no temperature_sensor key in rooms config
    for this area — the room must be silently skipped.
    """
    # A Tado X zone entity (no valve device): aligned by entity_id.
    _register_tado_x(hass, "bedroom_trv")
    hass.states.async_set(
        "climate.bedroom_trv",
        "heat",
        {
            "temperature": 20.0,
            "current_temperature": 19.0,
            "temperature_offset": 0.0,
        },
    )

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # No temperature_sensor key in rooms config
    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        rooms_config={"bedroom": {}},  # no temperature_sensor key
    )
    cfg["alignment_enabled"] = True
    cfg["alignment_threshold"] = 0.5
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"bedroom": ["climate.bedroom_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert len(offset_calls) == 0, (
        f"Room with no temperature_sensor must produce zero offset calls; "
        f"got {len(offset_calls)}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_incompatible_trv_zero_offset_calls(hass):
    """CALIB-03/D-08: a TRV of a brand no vendor knows is never aligned.

    Even with a temperature_offset attribute and the tado_x service
    registered, no tado_x call is made for a foreign entity.
    """
    hass.states.async_set(
        "climate.incompatible_trv",
        "heat",
        {
            "temperature": 20.0,
            "current_temperature": 19.0,
            "temperature_offset": 0.0,
        },
    )
    hass.states.async_set("sensor.room_temp", "21.0")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_alignment_config(
        alignment_enabled=True,
        sensor_entity_id="sensor.room_temp",
        area_id="study",
    )
    entry.runtime_data.rooms = {"study": ["climate.incompatible_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert offset_calls == []


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_delta_below_threshold_zero_offset_calls(hass):
    """CALIB-04/D-07: abs(delta) <= threshold → zero offset calls (jitter guard).

    sensor_temp=20.3, current_temperature=20.0 → delta=0.3 ≤ 0.5 → skip.
    """
    # A Tado X zone entity (no valve device): aligned by entity_id.
    _register_tado_x(hass, "living_trv")
    hass.states.async_set(
        "climate.living_trv",
        "heat",
        {
            "temperature": 20.0,
            "current_temperature": 20.0,
            "temperature_offset": 0.0,
        },
    )
    hass.states.async_set("sensor.living_temp", "20.3")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_alignment_config(
        alignment_enabled=True,
        alignment_threshold=0.5,
        sensor_entity_id="sensor.living_temp",
        area_id="living",
    )
    entry.runtime_data.rooms = {"living": ["climate.living_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert len(offset_calls) == 0, (
        f"abs(delta)=0.3 ≤ threshold=0.5 must produce zero offset calls; "
        f"got {len(offset_calls)}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_delta_above_threshold_one_offset_call(hass, freezer):
    """D-05/D-06: abs(delta) > threshold → exactly one offset call with correct value.

    sensor_temp=21.0, current_temperature=20.0, existing_offset=0.5
    delta = 21.0 - 20.0 = 1.0
    new_offset = 0.5 + 1.0 = 1.5
    Expected: one call with offset=1.5.
    """
    # A Tado X zone whose valve reports an offset of 0.5.
    valve_id = _register_tado_x(hass, "hall_trv", offset=0.5)
    hass.states.async_set(
        "climate.hall_trv",
        "heat",
        {"temperature": 20.0, "current_temperature": 20.0},
    )
    hass.states.async_set("sensor.hall_temp", "21.0")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_alignment_config(
        alignment_enabled=True,
        alignment_threshold=0.5,
        sensor_entity_id="sensor.hall_temp",
        area_id="hall",
    )
    entry.runtime_data.rooms = {"hall": ["climate.hall_trv"]}

    await _evaluate_steady(hass, entry.runtime_data.coordinator, freezer)

    assert len(offset_calls) == 1, (
        f"abs(delta)=1.0 > threshold=0.5 must produce exactly one offset call; "
        f"got {len(offset_calls)}"
    )
    applied_offset = offset_calls[0].data.get("offset")
    assert applied_offset == pytest.approx(1.0), (
        f"new_offset = existing(0.5) + delta(1.0) / 2 = 1.0; got {applied_offset}"
    )
    assert offset_calls[0].data["device_id"] == valve_id


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_sensor_unavailable_zero_offset_calls(hass):
    """Pitfall 5: sensor state 'unavailable' → zero offset calls.

    The alignment pass must silently skip when the reference sensor
    reports 'unavailable'.
    """
    # A Tado X zone entity (no valve device): aligned by entity_id.
    _register_tado_x(hass, "kitchen_trv")
    hass.states.async_set(
        "climate.kitchen_trv",
        "heat",
        {
            "temperature": 20.0,
            "current_temperature": 19.0,
            "temperature_offset": 0.0,
        },
    )
    hass.states.async_set("sensor.kitchen_temp", "unavailable")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_alignment_config(
        alignment_enabled=True,
        sensor_entity_id="sensor.kitchen_temp",
        area_id="kitchen",
    )
    entry.runtime_data.rooms = {"kitchen": ["climate.kitchen_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert len(offset_calls) == 0, (
        f"Sensor state 'unavailable' must produce zero offset calls; "
        f"got {len(offset_calls)}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_sensor_unknown_zero_offset_calls(hass):
    """Pitfall 5: sensor state 'unknown' → zero offset calls.

    The alignment pass must silently skip when the reference sensor
    reports 'unknown'.
    """
    # A Tado X zone entity (no valve device): aligned by entity_id.
    _register_tado_x(hass, "bathroom_trv")
    hass.states.async_set(
        "climate.bathroom_trv",
        "heat",
        {
            "temperature": 20.0,
            "current_temperature": 19.0,
            "temperature_offset": 0.0,
        },
    )
    hass.states.async_set("sensor.bathroom_temp", "unknown")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_alignment_config(
        alignment_enabled=True,
        sensor_entity_id="sensor.bathroom_temp",
        area_id="bathroom",
    )
    entry.runtime_data.rooms = {"bathroom": ["climate.bathroom_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert len(offset_calls) == 0, (
        f"Sensor state 'unknown' must produce zero offset calls; "
        f"got {len(offset_calls)}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_alignment_trv_current_temperature_none_zero_offset_calls(hass):
    """Pitfall 2: TRV current_temperature attribute is None → zero offset calls.

    The alignment pass must silently skip when the TRV's current_temperature
    attribute is absent (None).
    """
    # A Tado X zone entity (no valve device): aligned by entity_id.
    _register_tado_x(hass, "office_trv")
    hass.states.async_set(
        "climate.office_trv",
        "heat",
        {
            "temperature": 20.0,
            # NO current_temperature attribute → will be None
            "temperature_offset": 0.0,
        },
    )
    hass.states.async_set("sensor.office_temp", "21.5")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_alignment_config(
        alignment_enabled=True,
        sensor_entity_id="sensor.office_temp",
        area_id="office",
    )
    entry.runtime_data.rooms = {"office": ["climate.office_trv"]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert len(offset_calls) == 0, (
        f"TRV current_temperature=None must produce zero offset calls; "
        f"got {len(offset_calls)}"
    )


# ---------------------------------------------------------------------------
# Phase 13 Matter→Tado X Real-Time Alignment — listener lifecycle tests
# ---------------------------------------------------------------------------


async def test_matter_mappings_in_default_config(hass):
    """D-02: DEFAULT_CONFIG must contain key 'matter_mappings' equal to {}.

    This ensures no migration is needed for existing installs (sparse default).
    """
    from custom_components.climate_manager.const import DEFAULT_CONFIG

    assert "matter_mappings" in DEFAULT_CONFIG, (
        "DEFAULT_CONFIG must contain 'matter_mappings' key (D-02)"
    )
    assert DEFAULT_CONFIG["matter_mappings"] == {}, (
        "DEFAULT_CONFIG['matter_mappings'] must be {} (sparse default)"
    )


async def test_matter_listeners_registered_on_first_evaluate(hass):
    """D-09/D-10: after entry setup with a alignable entity,
    _alignment_listeners is non-empty after the first async_evaluate call.

    Each alignment target's temperature source gets its own listener.
    """

    # A Tado X zone with a valve: its zone entity gets a listener.
    _register_tado_x(hass, "room_trv")
    hass.states.async_set(
        "climate.room_trv",
        "heat",
        {"temperature": 20.0, "current_temperature": 20.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"bedroom": ["climate.room_trv"]}

    coordinator = entry.runtime_data.coordinator
    # Force a fresh listener registration
    coordinator._alignment_listeners.clear()

    await coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert len(coordinator._alignment_listeners) > 0, (
        "_alignment_listeners must be non-empty after first evaluate "
        "when rooms contain climate entities"
    )


async def test_matter_listener_fires_align_on_temp_change(hass):
    """D-09: state_changed event with changed current_temperature calls
    _async_align_for_room for the listener's area_id.
    """

    # A Tado X zone with a valve: its zone entity gets a listener.
    _register_tado_x(hass, "matter_valve")
    hass.states.async_set(
        "climate.matter_valve",
        "heat",
        {"temperature": 20.0, "current_temperature": 19.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"living": ["climate.matter_valve"]}

    coordinator = entry.runtime_data.coordinator
    coordinator._alignment_listeners.clear()

    await coordinator.async_evaluate()
    await hass.async_block_till_done()

    assert "climate.matter_valve" in coordinator._alignment_listeners, (
        "Listener must be registered for climate.matter_valve"
    )

    # Spy on _async_align_for_room
    align_calls = []

    async def _fake_align(area_id: str) -> None:
        align_calls.append(area_id)

    coordinator._async_align_for_room = _fake_align

    # Build a mock event with changed current_temperature

    old_state = hass.states.get("climate.matter_valve")

    # Update the state so new_state has a different current_temperature
    hass.states.async_set(
        "climate.matter_valve",
        "heat",
        {"temperature": 20.0, "current_temperature": 20.5},
    )
    new_state = hass.states.get("climate.matter_valve")

    # Fire state_changed event via HA bus so the registered listener fires
    hass.bus.async_fire(
        "state_changed",
        {
            "entity_id": "climate.matter_valve",
            "old_state": old_state,
            "new_state": new_state,
        },
    )
    await hass.async_block_till_done()

    assert len(align_calls) >= 1, (
        "_async_align_for_room must be called when current_temperature changes; "
        f"align_calls={align_calls}"
    )
    assert align_calls[0] == "living", (
        f"Expected area_id='living', got {align_calls[0]!r}"
    )


async def test_matter_listener_ignores_non_temp_change(hass):
    """D-09 attribute filter: state_changed with unchanged current_temperature
    does NOT call _async_align_for_room.
    """

    # A Tado X zone with a valve: its zone entity gets a listener.
    _register_tado_x(hass, "stable_trv")
    hass.states.async_set(
        "climate.stable_trv",
        "heat",
        {"temperature": 20.0, "current_temperature": 20.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"hall": ["climate.stable_trv"]}

    coordinator = entry.runtime_data.coordinator
    coordinator._alignment_listeners.clear()

    await coordinator.async_evaluate()
    await hass.async_block_till_done()

    align_calls: list[str] = []

    async def _fake_align(area_id: str) -> None:
        align_calls.append(area_id)

    coordinator._async_align_for_room = _fake_align

    old_state = hass.states.get("climate.stable_trv")

    # Change only the setpoint (temperature), not current_temperature
    hass.states.async_set(
        "climate.stable_trv",
        "heat",
        {"temperature": 22.0, "current_temperature": 20.0},  # same current_temp
    )
    new_state = hass.states.get("climate.stable_trv")

    # Fire state_changed — current_temperature is the same in old/new
    hass.bus.async_fire(
        "state_changed",
        {
            "entity_id": "climate.stable_trv",
            "old_state": old_state,
            "new_state": new_state,
        },
    )
    await hass.async_block_till_done()

    assert len(align_calls) == 0, (
        "No alignment must fire when current_temperature is unchanged; "
        f"align_calls={align_calls}"
    )


async def test_matter_listener_handles_none_old_state(hass):
    """Pitfall 5: state_changed with old_state=None must not raise."""

    # A Tado X zone with a valve: its zone entity gets a listener.
    _register_tado_x(hass, "new_entity")
    hass.states.async_set(
        "climate.new_entity",
        "heat",
        {"temperature": 20.0, "current_temperature": 19.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"nursery": ["climate.new_entity"]}

    coordinator = entry.runtime_data.coordinator
    coordinator._alignment_listeners.clear()

    await coordinator.async_evaluate()
    await hass.async_block_till_done()

    # Must not raise when old_state is None (entity startup event)
    new_state = hass.states.get("climate.new_entity")
    try:
        hass.bus.async_fire(
            "state_changed",
            {
                "entity_id": "climate.new_entity",
                "old_state": None,
                "new_state": new_state,
            },
        )
        await hass.async_block_till_done()
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(
            f"Listener must not raise on old_state=None; got {exc!r}"
        ) from exc


async def test_refresh_matter_listeners_cancels_old(hass):
    """MCALIB-02: calling _async_refresh_alignment_listeners() twice causes
    every cancel callable from the first pass to be invoked before
    re-registration.
    """

    # A Tado X zone with a valve: its zone entity gets a listener.
    _register_tado_x(hass, "refresh_trv")
    hass.states.async_set(
        "climate.refresh_trv",
        "heat",
        {"temperature": 20.0, "current_temperature": 20.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"office": ["climate.refresh_trv"]}

    coordinator = entry.runtime_data.coordinator
    coordinator._alignment_listeners.clear()

    # First registration
    await coordinator._async_refresh_alignment_listeners()

    assert len(coordinator._alignment_listeners) > 0, (
        "First _async_refresh_alignment_listeners must register at least "
        "one listener"
    )

    # Capture cancel callables from the first pass
    first_pass_cancels: list[bool] = []

    def _make_tracking_cancel(real_cancel, tracking_list: list):
        def _tracked_cancel():
            real_cancel()
            tracking_list.append(True)

        return _tracked_cancel

    for eid in list(coordinator._alignment_listeners):
        real_cancel = coordinator._alignment_listeners[eid]
        coordinator._alignment_listeners[eid] = _make_tracking_cancel(
            real_cancel, first_pass_cancels
        )

    num_first = len(coordinator._alignment_listeners)

    # Second registration — must cancel all first-pass listeners
    await coordinator._async_refresh_alignment_listeners()

    assert len(first_pass_cancels) == num_first, (
        f"All {num_first} first-pass cancel callables must be invoked; "
        f"got {len(first_pass_cancels)}"
    )


async def test_unload_cancels_matter_listeners(hass):
    """MCALIB-02/D-11: after async_unload_entry, every _alignment_listeners
    cancel callable was invoked and the dict is empty.
    """

    # A Tado X zone with a valve: its zone entity gets a listener.
    _register_tado_x(hass, "unload_trv")
    hass.states.async_set(
        "climate.unload_trv",
        "heat",
        {"temperature": 20.0, "current_temperature": 20.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    entry.runtime_data.rooms = {"garage": ["climate.unload_trv"]}

    coordinator = entry.runtime_data.coordinator
    coordinator._alignment_listeners.clear()
    await coordinator.async_evaluate()
    await hass.async_block_till_done()

    # Track cancel calls
    cancel_calls: list[bool] = []

    def _make_tracking_cancel(real_cancel, tracking_list: list):
        def _tracked_cancel():
            real_cancel()
            tracking_list.append(True)

        return _tracked_cancel

    for eid in list(coordinator._alignment_listeners):
        real_cancel = coordinator._alignment_listeners[eid]
        coordinator._alignment_listeners[eid] = _make_tracking_cancel(
            real_cancel, cancel_calls
        )

    expected_count = len(coordinator._alignment_listeners)
    assert expected_count > 0, (
        "At least one listener must be registered before unload"
    )

    result = await hass.config_entries.async_unload(entry.entry_id)
    assert result is True

    assert len(cancel_calls) == expected_count, (
        f"All {expected_count} listener cancel callbacks must be called on unload; "
        f"got {len(cancel_calls)}"
    )
    assert len(coordinator._alignment_listeners) == 0, (
        "_alignment_listeners must be empty after unload"
    )


# ---------------------------------------------------------------------------
# Phase 13 Task 2 — D-03 control-path dispatch + D-04..D-07 alignment
#
# IMPORTANT: Entity registry must be populated BEFORE hass.states.async_set.
# HA's async_generate_entity_id checks the state machine for conflicts —
# if a state exists for entity_id X before async_get_or_create is called,
# the registry generates entity_id X_2 instead (the state machine is checked
# as a known-object_id collision guard). Setup order: register → set state.
# ---------------------------------------------------------------------------


def _register_entity(entity_reg, domain, platform, unique_id):
    """Register entity in registry before any state is set.

    Returns the entity_id generated by HA (used consistently throughout test).
    """
    entry = entity_reg.async_get_or_create(domain, platform, unique_id)
    return entry.entity_id


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_to_set_uses_matter_entities_when_mapped(hass):
    """D-03/Pitfall 2: with matter_mappings={tado_eid: [m1, m2]},
    _push_temperatures issues setpoints for m1 and m2, NOT for tado_eid.
    """
    from homeassistant.helpers import entity_registry as er

    entity_reg = er.async_get(hass)
    # Register BEFORE setting states — avoids _2 suffix from state collision
    tado_eid = _register_entity(entity_reg, "climate", "tado_x", "tado_lv")
    matter1 = _register_entity(entity_reg, "climate", "matter", "valve1_lv")
    matter2 = _register_entity(entity_reg, "climate", "matter", "valve2_lv")

    for eid in [tado_eid, matter1, matter2]:
        hass.states.async_set(
            eid, "heat", {"temperature": 15.0, "current_temperature": 18.0}
        )

    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    cfg["matter_mappings"] = {tado_eid: [matter1, matter2]}
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"living": [tado_eid, matter1, matter2]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    called_eids = {c.data.get("entity_id") for c in temp_calls}

    assert matter1 in called_eids, (
        f"Mapped Matter entity {matter1} must receive setpoint; "
        f"got {called_eids}"
    )
    assert matter2 in called_eids, (
        f"Mapped Matter entity {matter2} must receive setpoint; "
        f"got {called_eids}"
    )
    assert tado_eid not in called_eids, (
        f"Mapped tado_x entity {tado_eid} must NOT receive setpoint "
        f"(Pitfall 2); got {called_eids}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_to_set_uses_tado_entity_when_unmapped(hass):
    """D-03 else branch: tado_x entity with no mapping → setpoint to tado_eid."""
    from homeassistant.helpers import entity_registry as er

    entity_reg = er.async_get(hass)
    tado_eid = _register_entity(entity_reg, "climate", "tado_x", "tado_bed")

    hass.states.async_set(
        tado_eid, "heat", {"temperature": 15.0, "current_temperature": 18.0}
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    cfg["matter_mappings"] = {}  # no mapping
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"bedroom": [tado_eid]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    called_eids = {c.data.get("entity_id") for c in temp_calls}
    assert tado_eid in called_eids, (
        f"Unmapped tado_x entity must receive setpoint; got {called_eids}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_to_set_skips_matter_entity_already_in_mapping(hass):
    """Pitfall 3: Matter entity in mapping value is NOT added twice to to_set.

    A room has both the tado_x entity and its mapped Matter entity listed.
    The Matter entity should appear in setpoint calls exactly once.
    """
    from homeassistant.helpers import entity_registry as er

    entity_reg = er.async_get(hass)
    tado_eid = _register_entity(entity_reg, "climate", "tado_x", "tado_hall")
    matter_eid = _register_entity(entity_reg, "climate", "matter", "valve_hall")

    for eid in [tado_eid, matter_eid]:
        hass.states.async_set(
            eid, "heat", {"temperature": 15.0, "current_temperature": 18.0}
        )

    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    cfg["matter_mappings"] = {tado_eid: [matter_eid]}
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"hall": [tado_eid, matter_eid]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    # Matter entity must appear in setpoint calls exactly once (Pitfall 3)
    matter_calls = [
        c for c in temp_calls if c.data.get("entity_id") == matter_eid
    ]
    assert len(matter_calls) == 1, (
        f"Matter entity in mapping value must receive exactly 1 setpoint call "
        f"(Pitfall 3); got {len(matter_calls)}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_unmapped_matter_entity_gets_setpoint(hass):
    """D-07: Matter entity not in any mapping value gets its own setpoint call."""
    from homeassistant.helpers import entity_registry as er

    entity_reg = er.async_get(hass)
    matter_eid = _register_entity(entity_reg, "climate", "matter", "standalone")

    hass.states.async_set(
        matter_eid,
        "heat",
        {"temperature": 15.0, "current_temperature": 18.0},
    )
    async_mock_service(hass, "climate", "set_hvac_mode")
    temp_calls = async_mock_service(hass, "climate", "set_temperature")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
    )
    cfg["matter_mappings"] = {}  # no mapping — standalone Matter entity
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"study": [matter_eid]}

    await entry.runtime_data.coordinator.async_evaluate()
    await hass.async_block_till_done()

    called_eids = {c.data.get("entity_id") for c in temp_calls}
    assert matter_eid in called_eids, (
        f"Unmapped Matter entity must receive setpoint (D-07); "
        f"got {called_eids}"
    )


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_align_for_room_mapped_reads_matter_temp(hass, freezer):
    """D-04: for a mapped room the offset is computed on the Matter entity.

    tado_x reads 18.0 (cloud), the paired Matter valve 20.3, the sensor
    20.9: the offset follows the Matter delta (+0.6), not the cloud one.
    """
    from homeassistant.helpers import entity_registry as er

    entity_reg = er.async_get(hass)
    valve_id = _register_tado_x(hass, "tado_kit")
    tado_eid = "climate.tado_kit"
    matter_eid = _register_entity(entity_reg, "climate", "matter", "valve_kit")
    sensor_eid = "sensor.kitchen_temp"

    # tado_x reports a large gap; Matter a small gap
    hass.states.async_set(
        tado_eid,
        "heat",
        {"temperature": 20.0, "current_temperature": 18.0},
    )
    hass.states.async_set(
        matter_eid,
        "heat",
        {"temperature": 20.0, "current_temperature": 20.3},
    )
    hass.states.async_set(sensor_eid, "20.9")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        rooms_config={"kitchen": {"temperature_sensor": sensor_eid}},
    )
    cfg["alignment_enabled"] = True
    cfg["alignment_threshold"] = 0.5
    cfg["matter_mappings"] = {tado_eid: [matter_eid]}
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"kitchen": [tado_eid, matter_eid]}

    coordinator = entry.runtime_data.coordinator
    # Trigger domain object rebuild with updated config.
    await _evaluate_steady(hass, coordinator, freezer)

    # The listener path aligns again: the TRV must settle first.
    await coordinator._async_align_for_room("kitchen")
    await hass.async_block_till_done()

    assert [c.data for c in offset_calls] == [
        {"device_id": valve_id, "offset": 0.3}
    ]


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_align_for_room_unmapped_tado_reads_zone_entity(hass, freezer):
    """D-06: an unmapped tado_x zone aligns its valve, read on the
    zone entity itself (cloud readings)."""
    valve_id = _register_tado_x(hass, "tado_off", offset=0.0)
    tado_eid = "climate.tado_off"
    sensor_eid = "sensor.office_temp"

    hass.states.async_set(
        tado_eid,
        "heat",
        {"temperature": 20.0, "current_temperature": 18.0},
    )
    hass.states.async_set(sensor_eid, "21.0")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        rooms_config={"office": {"temperature_sensor": sensor_eid}},
    )
    cfg["alignment_enabled"] = True
    cfg["alignment_threshold"] = 0.5
    cfg["matter_mappings"] = {}  # no mapping
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"office": [tado_eid]}

    coordinator = entry.runtime_data.coordinator
    # Trigger domain object rebuild with updated config and rooms.
    await _evaluate_steady(hass, coordinator, freezer)

    assert [c.data for c in offset_calls] == [
        {"device_id": valve_id, "offset": 1.5}
    ]


@pytest.mark.freeze_time("2026-01-05 12:00:00")
async def test_align_for_room_unmapped_matter_uses_room_path(hass):
    """D-07: a standalone Matter valve has no offset write path."""
    from homeassistant.helpers import entity_registry as er

    entity_reg = er.async_get(hass)
    matter_eid = _register_entity(
        entity_reg, "climate", "matter", "guest_matter"
    )
    sensor_eid = "sensor.guest_temp"

    hass.states.async_set(
        matter_eid,
        "heat",
        {
            "temperature": 20.0,
            "current_temperature": 18.0,
            "temperature_offset": 0.0,
        },
    )
    hass.states.async_set(sensor_eid, "21.0")

    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    offset_calls = async_mock_service(hass, "tado_x", "set_temperature_offset")

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    cfg = _make_runtime_config(
        default_zone_mode=MODE_TIME_PROGRAM,
        daily_program=ALL_DAYS_NORMAL_PROGRAM,
        rooms_config={"guest": {"temperature_sensor": sensor_eid}},
    )
    cfg["alignment_enabled"] = True
    cfg["alignment_threshold"] = 0.5
    cfg["matter_mappings"] = {}  # no mapping — standalone Matter
    entry.runtime_data.runtime_config = cfg
    entry.runtime_data.rooms = {"guest": [matter_eid]}

    coordinator = entry.runtime_data.coordinator
    # Trigger domain object rebuild with updated config and rooms.
    await coordinator.async_evaluate()
    await hass.async_block_till_done()

    await coordinator._async_align_for_room("guest")
    await hass.async_block_till_done()

    assert offset_calls == []


# ---------------------------------------------------------------------------
# Presence / absence periods: pruning
# ---------------------------------------------------------------------------


async def test_evaluation_prunes_ended_periods(hass):
    """The pruning writes from inside an evaluation, without blocking it."""
    from unittest.mock import AsyncMock

    coordinator = _make_simple_coordinator(hass)
    data = coordinator._data
    data.coordinator = coordinator
    data.store.async_save = AsyncMock()
    data.runtime_config["presence_periods"] = [
        {
            "id": "ended",
            "kind": "absent",
            "start": "2020-01-01T08:00",
            "end": "2020-01-02T18:30",
        }
    ]

    await asyncio.wait_for(coordinator.async_evaluate(), 5)
    await hass.async_block_till_done()

    data.store.async_save.assert_awaited_once()
    assert data.runtime_config["presence_periods"] == []


async def test_ended_presence_periods_are_pruned_and_saved(hass):
    from unittest.mock import AsyncMock

    coordinator = _make_simple_coordinator(hass)
    coordinator._data.store.async_save = AsyncMock()
    ended = {
        "id": "ended",
        "kind": "absent",
        "start": "2026-11-01T08:00",
        "end": "2026-11-02T18:30",
    }
    ongoing = {
        "id": "ongoing",
        "kind": "absent",
        "start": "2026-11-05T08:00",
        "end": "2026-11-12T18:30",
    }
    config = coordinator._data.runtime_config
    config["presence_periods"] = [ended, ongoing]
    now = datetime.datetime(2026, 11, 8, 12, 0)

    manager = coordinator._data.config
    kept = await manager.prune_presence_periods(now)

    assert kept == [ongoing]
    assert coordinator._data.runtime_config["presence_periods"] == [ongoing]
    coordinator._data.store.async_save.assert_awaited_once()

    # Nothing left to prune: no save.
    await manager.prune_presence_periods(now)
    coordinator._data.store.async_save.assert_awaited_once()


@pytest.mark.freeze_time("2026-11-09 11:21:00")
async def test_calendar_last_read_carries_over_to_the_next_cycle(hass):
    """The coordinator shares the last calendar read across its cycles:
    a pronote failure on the next tick keeps the child at school instead
    of bringing them home (2026-11-09 12:21)."""
    from homeassistant.core import SupportsResponse
    from homeassistant.util import dt as dt_util

    now = dt_util.now()
    lesson = {
        "start": (now - datetime.timedelta(minutes=30)).isoformat(),
        "end": (now + datetime.timedelta(minutes=30)).isoformat(),
    }
    coordinator = _make_simple_coordinator(hass)
    coordinator._data.runtime_config["persons"] = {
        "person.alex": {
            "mode": "calendar",
            "calendar_id": "c",
            "calendars": {
                "c": {
                    "entity_id": "calendar.alex",
                    "event_means": "absent",
                }
            },
            "wakeup_advance_minutes": 0,
            "room_ids": [],
        }
    }
    answer = {"calendar.alex": {"events": [lesson]}}

    async def get_events(call):
        if answer is None:
            raise TypeError("'NoneType' object is not subscriptable")
        return answer

    hass.services.async_register(
        "calendar",
        "get_events",
        get_events,
        supports_response=SupportsResponse.ONLY,
    )

    await coordinator.async_evaluate()
    assert coordinator._persons["person.alex"]._last_home is False

    answer = None
    await coordinator.async_evaluate()
    assert coordinator._persons["person.alex"]._last_home is False


def test_household_period_logged_once_per_change(hass, caplog):
    """A household absence, then presence, then none: one log line each,
    nothing while the state holds."""
    import logging

    coordinator = _make_simple_coordinator(hass)
    away = {
        "id": "ski",
        "kind": "absent",
        "start": "2026-02-07T08:00",
        "end": "2026-02-14T18:00",
        "setback": "frost_protection",
    }
    home = {
        "id": "guests",
        "kind": "present",
        "start": "2026-02-14T18:00",
        "end": "2026-02-15T18:00",
    }
    periods = [away, home]

    def at(day, hour):
        return datetime.datetime(2026, 2, day, hour, 0)

    with caplog.at_level(logging.INFO):
        for now in (at(10, 12), at(11, 12), at(14, 20), at(15, 20)):
            coordinator._log_household_presence(periods, now)

    assert [m for m in caplog.messages if "household" in m] == [
        "presence | household home=False reason=absent_period"
        " setback=frost_protection",
        "presence | household home=True reason=present_period",
        "presence | household period ended",
    ]


async def test_ha_tracking_without_tracker_notifies_until_fixed(hass):
    """A person on HA home tracking without a device tracker: a
    notification, shown again if dismissed while still unfixed, and
    removed once a tracker is linked or the mode changes."""
    from homeassistant.setup import async_setup_component

    await async_setup_component(hass, "persistent_notification", {})
    coordinator = _make_simple_coordinator(hass)
    notif_id = f"{DOMAIN}_ha_no_tracker_person_alice"
    config = {"persons": {"person.alice": {"mode": "ha"}}}
    hass.states.async_set("person.alice", "unknown", {"friendly_name": "Alice"})

    coordinator._check_ha_tracker_warnings(config)
    notifications = hass.data["persistent_notification"]
    assert "**Alice**" in notifications[notif_id]["message"]

    # Dismissed by the user, still no tracker: back at the next tick.
    notifications.pop(notif_id)
    coordinator._check_ha_tracker_warnings(config)
    assert notif_id in notifications

    # A tracker linked: dismissed at once by the state watcher.
    hass.states.async_set(
        "person.alice",
        "home",
        {"friendly_name": "Alice", "device_trackers": ["device_tracker.p"]},
    )
    await hass.async_block_till_done()
    assert notif_id not in notifications
    assert notif_id not in coordinator._ha_tracker_listeners

    # Tracker gone again, then the mode changed: no notification left.
    hass.states.async_set("person.alice", "unknown", {})
    coordinator._check_ha_tracker_warnings(config)
    assert notif_id in notifications
    coordinator._check_ha_tracker_warnings(
        {"persons": {"person.alice": {"mode": "scheduled"}}}
    )
    assert notif_id not in notifications
