# SPDX-License-Identifier: MIT
"""An evaluation works on a single version of the configuration."""

import asyncio

from homeassistant.core import SupportsResponse
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.climate_manager.const import (
    DEFAULT_PERIOD_TEMPERATURES,
    DOMAIN,
    MODE_OFF,
    MODE_TIME_PROGRAM,
    PERIOD_NORMAL,
)
from custom_components.climate_manager.room import Room

TRV = "climate.a_trv"
CALENDAR = "calendar.school"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _temperatures(normal: float) -> dict:
    return dict(DEFAULT_PERIOD_TEMPERATURES, normal=normal)


def _config(**extra) -> dict:
    """One room in the Default Zone, Normal all day at 19 °C."""
    return {
        "period_temperatures": _temperatures(19),
        "default_zone": {
            "name": "Home",
            "mode": MODE_TIME_PROGRAM,
            "time_program": {
                day: [{"start": "00:00", "mode": PERIOD_NORMAL}] for day in DAYS
            },
        },
        "zones": {},
        "rooms": {"a": {"temperature_sensor": "sensor.old"}},
        "persons": {},
        **extra,
    }


async def _setup(hass, config: dict):
    """Set up the integration with `config`; returns the valve commands."""
    async_mock_service(hass, "climate", "set_hvac_mode")
    calls = async_mock_service(hass, "climate", "set_temperature")
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set(
        TRV, "heat", {"temperature": 15, "current_temperature": 18}
    )
    hass.states.async_set("sensor.old", "18")
    hass.states.async_set("sensor.new", "25")
    await hass.async_block_till_done()
    entry.runtime_data.runtime_config = config
    entry.runtime_data.rooms = {"a": ["climate.a_trv"]}
    return entry, calls


def _setpoints(calls) -> list:
    return [call.data["temperature"] for call in calls]


async def test_a_change_waits_for_the_next_evaluation(hass, monkeypatch):
    """Changes made while an evaluation runs apply to the following one."""
    gates = [asyncio.Event(), asyncio.Event()]
    entered = [asyncio.Event(), asyncio.Event()]
    count = 0

    async def _get_events(_call):
        nonlocal count
        cycle, count = count, count + 1
        if cycle < len(gates):
            entered[cycle].set()
            await gates[cycle].wait()
        return {CALENDAR: {"events": []}}

    hass.services.async_register(
        "calendar",
        "get_events",
        _get_events,
        supports_response=SupportsResponse.ONLY,
    )
    seen: list = []
    compute_preheat = Room.compute_preheat

    async def _spy(room, ctx):
        seen.append(room.room_temperature())
        await compute_preheat(room, ctx)

    monkeypatch.setattr(Room, "compute_preheat", _spy)
    person = {
        "mode": "calendar",
        "calendar_id": "c1",
        "calendars": {"c1": {"name": "School", "entity_id": CALENDAR}},
    }
    entry, calls = await _setup(hass, _config(persons={"person.alice": person}))
    manager = entry.runtime_data.config
    evaluation = hass.async_create_task(
        entry.runtime_data.coordinator.async_evaluate()
    )
    await asyncio.wait_for(entered[0].wait(), 5)

    await manager.set_period_temperatures(_temperatures(22))
    await manager.update_room("a", {"temperature_sensor": "sensor.new"})
    gates[0].set()
    await asyncio.wait_for(entered[1].wait(), 5)

    # The first evaluation saw nothing of the changes.
    assert _setpoints(calls) == [19]
    assert seen == [18]

    # The valve reports what it got, or it would look changed by hand.
    hass.states.async_set(
        TRV, "heat", {"temperature": 19, "current_temperature": 18}
    )
    gates[1].set()
    await asyncio.wait_for(evaluation, 5)
    await hass.async_block_till_done()

    assert _setpoints(calls) == [19, 22]
    assert seen == [18, 25]


async def test_change_saved_before_the_pruning_is_wholly_used(
    hass, monkeypatch
):
    """An evaluation waiting to prune takes the version saved meanwhile."""
    ended = {
        "id": "ended",
        "kind": "absent",
        "start": "2020-01-01T08:00",
        "end": "2020-01-02T18:30",
    }
    entry, calls = await _setup(hass, _config(presence_periods=[ended]))
    gate = asyncio.Event()

    async def _slow_save(_config):
        await gate.wait()

    monkeypatch.setattr(entry.runtime_data.store, "async_save", _slow_save)
    change = hass.async_create_task(
        entry.runtime_data.config.set_period_temperatures(_temperatures(22))
    )
    await asyncio.sleep(0)
    evaluation = hass.async_create_task(
        entry.runtime_data.coordinator.async_evaluate()
    )
    await asyncio.sleep(0)
    gate.set()
    await asyncio.wait_for(asyncio.gather(change, evaluation), 5)
    await hass.async_block_till_done()

    assert _setpoints(calls) == [22]
    assert entry.runtime_data.runtime_config["presence_periods"] == []


async def test_a_mode_change_waits_for_the_next_evaluation(hass):
    """The running evaluation keeps the zone's mode."""
    gates = [asyncio.Event(), asyncio.Event()]
    entered = [asyncio.Event(), asyncio.Event()]
    count = 0

    async def _get_events(_call):
        nonlocal count
        cycle, count = count, count + 1
        if cycle < len(gates):
            entered[cycle].set()
            await gates[cycle].wait()
        return {CALENDAR: {"events": []}}

    hass.services.async_register(
        "calendar",
        "get_events",
        _get_events,
        supports_response=SupportsResponse.ONLY,
    )
    person = {
        "mode": "calendar",
        "calendar_id": "c1",
        "calendars": {"c1": {"name": "School", "entity_id": CALENDAR}},
    }
    entry, calls = await _setup(hass, _config(persons={"person.alice": person}))
    evaluation = hass.async_create_task(
        entry.runtime_data.coordinator.async_evaluate()
    )
    await asyncio.wait_for(entered[0].wait(), 5)

    await entry.runtime_data.config.set_zone_mode("default", MODE_OFF)
    gates[0].set()
    await asyncio.wait_for(entered[1].wait(), 5)

    assert _setpoints(calls) == [19]

    hass.states.async_set(
        TRV, "heat", {"temperature": 19, "current_temperature": 18}
    )
    gates[1].set()
    await asyncio.wait_for(evaluation, 5)
    await hass.async_block_till_done()

    frost = DEFAULT_PERIOD_TEMPERATURES["frost_protection"]
    assert _setpoints(calls) == [19, frost]


async def test_a_setting_outside_the_objects_reaches_the_rooms(hass):
    """Rooms get the new version even when nothing is rebuilt."""
    entry, _calls = await _setup(hass, _config())
    coordinator = entry.runtime_data.coordinator
    await coordinator.async_evaluate()
    room = coordinator.rooms["a"]

    await entry.runtime_data.config.set_preheat_return(90)
    await hass.async_block_till_done()

    assert coordinator.rooms["a"] is room
    assert room.config["preheat_return_max_lead_minutes"] == 90
