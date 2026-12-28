"""Boiler control: heat while at least one room needs heat.

Tests:
- Normal / Comfort / Pre-heat periods switch the boiler on; Reduced, an
  empty room (presence mode) and a zone that is off do not, at setpoint
- Any period: a room 0.5 °C below its setpoint heats until back at it;
  a fresh valve hvac_action (cloud entity included) decides instead
- switch / input_boolean use turn_on / turn_off; climate uses the
  configured hvac modes and is never pushed as a valve
- Commands only on demand changes; resync when the boiler comes back
- Min on / off durations, also from the entity's last_changed at startup,
  but not from a state that appeared after startup or on a return online
- Status payload, demand binary sensor, set_boiler_config WS command
"""

import logging

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.climate_manager.const import (
    DEFAULT_PERIOD_TEMPERATURES,
    DOMAIN,
    MODE_OFF,
    MODE_TIME_PROGRAM,
    MODE_TIME_PROGRAM_PRESENCES,
    PERIOD_COMFORT,
    PERIOD_NORMAL,
    PERIOD_REDUCED,
)

_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

TRV = "climate.a_trv"
SWITCH = "switch.boiler"
CLIMATE_BOILER = "climate.boiler"
DEMAND = "binary_sensor.climate_manager_boiler_demand"


def _program(*slots: tuple[str, str]) -> dict:
    """Same day program every day: (start, period) slots."""
    return {
        day: [{"start": start, "mode": mode} for start, mode in slots]
        for day in _DAYS
    }


# Reduced, Normal 07:00–08:00, then Reduced.
MORNING = _program(
    ("00:00", PERIOD_REDUCED),
    ("07:00", PERIOD_NORMAL),
    ("08:00", PERIOD_REDUCED),
)


def _utc(local_hhmm: str) -> str:
    """Monday 2026-01-05 local (US/Pacific test TZ, UTC-8) → UTC string."""
    hh, mm = (int(x) for x in local_hhmm.split(":"))
    return f"2026-01-05 {hh + 8:02d}:{mm:02d}:00"


def _config(
    boiler: dict | None,
    *,
    program: dict = MORNING,
    zone_mode: str = MODE_TIME_PROGRAM,
    persons: dict | None = None,
    preheat: bool = False,
) -> dict:
    config = {
        "version": 2,
        "default_zone": {
            "name": "Home",
            "mode": zone_mode,
            "time_program": program,
            "preheat_enabled": preheat,
        },
        "period_temperatures": dict(DEFAULT_PERIOD_TEMPERATURES),
        "rooms": {},
        "persons": persons or {},
        "zones": {},
    }
    if boiler is not None:
        config["boiler"] = boiler
    return config


def _switch_boiler(min_on: int = 0, min_off: int = 0) -> dict:
    return {
        "entity_id": SWITCH,
        "min_on_minutes": min_on,
        "min_off_minutes": min_off,
    }


class _Calls:
    """Mocked boiler / TRV service calls."""

    def __init__(self, hass) -> None:
        self.hvac = async_mock_service(hass, "climate", "set_hvac_mode")
        self.temp = async_mock_service(hass, "climate", "set_temperature")
        self.on = async_mock_service(hass, "switch", "turn_on")
        self.off = async_mock_service(hass, "switch", "turn_off")

    def boiler_hvac(self) -> list[str]:
        return [
            c.data["hvac_mode"]
            for c in self.hvac
            if c.data["entity_id"] == CLIMATE_BOILER
        ]


async def _setup(hass, config: dict, rooms: dict | None = None):
    calls = _Calls(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.runtime_config = config
    entry.runtime_data.rooms = rooms or {"a": [TRV]}
    return entry, entry.runtime_data.coordinator, calls


async def _tick(hass, freezer, coordinator, local: str) -> None:
    freezer.move_to(_utc(local))
    await coordinator.async_evaluate()
    await hass.async_block_till_done()


def _trv(
    hass, current: float | None = 18.0, entity_id: str = TRV, **attrs
) -> None:
    """A TRV at the Reduced setpoint by default (no temperature demand)."""
    attributes = {"temperature": 18.0, "max_temp": 30, **attrs}
    if current is not None:
        attributes["current_temperature"] = current
    hass.states.async_set(entity_id, "heat", attributes)


REDUCED_ALL_DAY = _program(("00:00", PERIOD_REDUCED))


async def test_switch_follows_room_demand(hass, freezer, caplog):
    """Normal 07:00–08:00 → on at 07:00, off at 08:00, no repeat calls."""
    caplog.set_level(logging.INFO, logger="custom_components.climate_manager")
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=20.0)  # at the Normal setpoint
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(hass, _config(_switch_boiler()))

    await _tick(hass, freezer, coordinator, "06:00")
    assert not calls.on and not calls.off

    await _tick(hass, freezer, coordinator, "07:00")
    assert [c.data["entity_id"] for c in calls.on] == [SWITCH]
    assert "boiler | on rooms=a(period)" in caplog.messages
    assert coordinator.boiler.is_on is True

    await _tick(hass, freezer, coordinator, "07:30")
    assert len(calls.on) == 1 and not calls.off

    await _tick(hass, freezer, coordinator, "08:00")
    assert len(calls.off) == 1
    assert "boiler | off" in caplog.messages


async def test_one_room_is_enough(hass, freezer):
    """Room b in Comfort keeps the boiler on while room a is Reduced."""
    freezer.move_to(_utc("06:00"))
    _trv(hass)
    hass.states.async_set("climate.b_trv", "heat", {"max_temp": 30})
    hass.states.async_set(SWITCH, "off")
    config = _config(_switch_boiler())
    config["zones"] = {
        "z": {
            "name": "Living",
            "mode": MODE_TIME_PROGRAM,
            "time_program": _program(("00:00", PERIOD_COMFORT)),
        }
    }
    config["rooms"] = {"b": {"zone_id": "z"}}
    _, coordinator, calls = await _setup(
        hass, config, rooms={"a": [TRV], "b": ["climate.b_trv"]}
    )

    await _tick(hass, freezer, coordinator, "06:00")
    assert len(calls.on) == 1
    assert coordinator.boiler.demand_rooms == ["b"]
    await _tick(hass, freezer, coordinator, "07:00")
    assert coordinator.boiler.demand_rooms == ["a", "b"]
    await _tick(hass, freezer, coordinator, "08:00")
    assert len(calls.on) == 1 and not calls.off


async def test_zone_off_and_empty_room_do_not_heat(hass, freezer):
    """Zone off (frost) or an empty room in presence mode: no demand."""
    freezer.move_to(_utc("07:00"))
    _trv(hass)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), zone_mode=MODE_OFF)
    )
    await _tick(hass, freezer, coordinator, "07:00")
    assert not calls.on

    persons = {"person.x": {"mode": "force_absent", "room_ids": ["a"]}}
    coordinator._data.runtime_config = _config(
        _switch_boiler(),
        zone_mode=MODE_TIME_PROGRAM_PRESENCES,
        persons=persons,
    )
    await _tick(hass, freezer, coordinator, "07:01")
    assert coordinator.rooms["a"].current_period == PERIOD_REDUCED
    assert not calls.on


async def test_room_without_available_trv_does_not_heat(hass, freezer):
    """Room b has no TRV, room c's TRV is offline: only a demands."""
    freezer.move_to(_utc("07:00"))
    _trv(hass)
    hass.states.async_set("climate.c_trv", "unavailable")
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass,
        _config(_switch_boiler()),
        rooms={"a": [TRV], "b": [], "c": ["climate.c_trv"]},
    )

    await _tick(hass, freezer, coordinator, "07:00")
    assert coordinator.rooms["c"].current_period == PERIOD_NORMAL
    assert coordinator.boiler.demand_rooms == ["a"]

    hass.states.async_set(TRV, "unavailable")
    await _tick(hass, freezer, coordinator, "07:01")
    assert coordinator.boiler.demand_rooms == []
    assert len(calls.off) == 1


async def test_climate_boiler_uses_hvac_modes(hass, freezer):
    """Climate boiler: configured hvac modes, never a valve setpoint."""
    freezer.move_to(_utc("06:00"))
    _trv(hass)
    hass.states.async_set(
        CLIMATE_BOILER,
        "off",
        {"hvac_modes": ["off", "auto", "heat"], "max_temp": 30},
    )
    boiler = {
        "entity_id": CLIMATE_BOILER,
        "on_hvac_mode": "auto",
        "off_hvac_mode": "off",
        "min_on_minutes": 0,
        "min_off_minutes": 0,
    }
    # The boiler sits in the room's area (and looks like a TRV: max 30 °C).
    _, coordinator, calls = await _setup(
        hass, _config(boiler), rooms={"a": [TRV, CLIMATE_BOILER]}
    )

    await _tick(hass, freezer, coordinator, "07:00")
    assert calls.boiler_hvac() == ["auto"]
    hass.states.async_set(CLIMATE_BOILER, "auto", {"hvac_modes": ["off"]})
    await _tick(hass, freezer, coordinator, "08:00")
    assert calls.boiler_hvac() == ["auto", "off"]
    assert all(c.data["entity_id"] != CLIMATE_BOILER for c in calls.temp)


async def test_min_on_delays_switch_off(hass, freezer, caplog):
    """On at 07:00, demand gone at 07:05 → off only at 07:10 (min on 10)."""
    caplog.set_level(logging.INFO, logger="custom_components.climate_manager")
    freezer.move_to(_utc("06:00"))
    _trv(hass)
    hass.states.async_set(SWITCH, "off")
    program = _program(
        ("00:00", PERIOD_REDUCED),
        ("07:00", PERIOD_NORMAL),
        ("07:05", PERIOD_REDUCED),
    )
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(min_on=10), program=program)
    )

    await _tick(hass, freezer, coordinator, "07:00")
    assert len(calls.on) == 1
    await _tick(hass, freezer, coordinator, "07:05")
    assert not calls.off
    assert coordinator.boiler.waiting_until is not None
    assert "boiler | waiting min_on 5min" in caplog.messages
    await _tick(hass, freezer, coordinator, "07:09")
    assert not calls.off
    await _tick(hass, freezer, coordinator, "07:10")
    assert len(calls.off) == 1
    assert coordinator.boiler.waiting_until is None


async def test_startup_uses_last_changed_for_min_off(hass, freezer):
    """Switched off at 06:58 before the restart → on only at 07:08."""
    freezer.move_to(_utc("06:58"))
    hass.states.async_set(SWITCH, "off")
    freezer.move_to(_utc("07:00"))
    _trv(hass)
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(min_off=10))
    )

    await _tick(hass, freezer, coordinator, "07:00")
    assert not calls.on
    await _tick(hass, freezer, coordinator, "07:08")
    assert len(calls.on) == 1


async def test_state_appearing_after_startup_is_not_a_switch(hass, freezer):
    """The boiler loads after us (unknown → off): on without min off."""
    freezer.move_to(_utc("07:00"))
    hass.states.async_set(SWITCH, "unknown")
    _trv(hass)
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(min_off=10))
    )
    await _tick(hass, freezer, coordinator, "07:00")
    assert not calls.on  # unknown: aligned when it comes up

    freezer.move_to(_utc("07:01"))
    hass.states.async_set(SWITCH, "off")
    await hass.async_block_till_done()
    assert len(calls.on) == 1
    assert coordinator.boiler.waiting_until is None


async def test_back_online_switches_without_min_off(hass, freezer):
    """Off, unavailable, back off: last_changed is the return, no wait."""
    freezer.move_to(_utc("06:00"))
    _trv(hass)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(min_off=10))
    )
    await _tick(hass, freezer, coordinator, "06:00")

    freezer.move_to(_utc("06:58"))
    hass.states.async_set(SWITCH, "unavailable")
    await hass.async_block_till_done()
    hass.states.async_set(SWITCH, "off")
    await hass.async_block_till_done()
    await _tick(hass, freezer, coordinator, "07:00")
    assert len(calls.on) == 1


async def test_startup_aligns_and_back_online_resyncs(hass, freezer):
    """Already on at startup → no call; back online while off → turn_on."""
    freezer.move_to(_utc("06:00"))
    hass.states.async_set(SWITCH, "on")
    _trv(hass)
    _, coordinator, calls = await _setup(hass, _config(_switch_boiler()))

    await _tick(hass, freezer, coordinator, "07:00")
    assert not calls.on and not calls.off

    hass.states.async_set(SWITCH, "unavailable")
    await hass.async_block_till_done()
    hass.states.async_set(SWITCH, "off")
    await hass.async_block_till_done()
    assert len(calls.on) == 1


async def test_preheat_turns_boiler_on_same_tick(hass, freezer):
    """A pre-heat started at 06:00 asks for heat at once."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=17.0)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), preheat=True)
    )

    await _tick(hass, freezer, coordinator, "06:00")
    assert coordinator.rooms["a"]._preheat_active
    assert len(calls.on) == 1
    assert coordinator.boiler.demand_rooms == ["a"]


async def test_status_and_demand_sensor(hass, freezer):
    """Status payload and binary sensor follow the demand."""
    freezer.move_to(_utc("07:00"))
    _trv(hass, current=20.0)  # at the Normal setpoint
    hass.states.async_set(SWITCH, "off")
    _, coordinator, _calls = await _setup(hass, _config(_switch_boiler()))

    await _tick(hass, freezer, coordinator, "07:00")
    status = coordinator._build_status_payload()["boiler"]
    assert status == {
        "entity_id": SWITCH,
        "on": True,
        "demand_rooms": ["a"],
        "demand_reasons": {"a": ["period"]},
        "waiting_until": None,
        "vendor": None,
        "demand_entity_id": DEMAND,
    }
    state = hass.states.get(DEMAND)
    assert state.state == "on"
    assert state.attributes["rooms"] == ["a"]
    assert state.attributes["reasons"] == {"a": ["period"]}

    await _tick(hass, freezer, coordinator, "08:00")
    assert hass.states.get(DEMAND).state == "off"

    coordinator._data.runtime_config.pop("boiler")
    await _tick(hass, freezer, coordinator, "08:01")
    assert coordinator._build_status_payload()["boiler"] is None


async def test_room_below_setpoint_heats_until_back(hass, freezer, caplog):
    """Reduced 18 °C: on at 17.5, still on at 17.8, off at 18."""
    caplog.set_level(logging.INFO, logger="custom_components.climate_manager")
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=17.7)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), program=REDUCED_ALL_DAY)
    )

    await _tick(hass, freezer, coordinator, "06:00")
    assert not calls.on  # 0.3 °C below: within the gap

    _trv(hass, current=17.5)
    await _tick(hass, freezer, coordinator, "06:10")
    assert len(calls.on) == 1
    assert coordinator.boiler.demand_reasons == {"a": ["below_setpoint"]}
    assert "boiler | on rooms=a(below_setpoint)" in caplog.messages

    _trv(hass, current=17.8)
    await _tick(hass, freezer, coordinator, "06:20")
    assert not calls.off  # hysteresis: on until back at the setpoint

    _trv(hass, current=18.0)
    await _tick(hass, freezer, coordinator, "06:30")
    assert len(calls.off) == 1
    assert coordinator.boiler.demand_rooms == []


async def test_off_zone_holds_frost_protection(hass, freezer):
    """A zone off holds Frost protection (5 °C): below 4.5 it heats."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=4.4)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), zone_mode=MODE_OFF)
    )
    await _tick(hass, freezer, coordinator, "06:00")
    assert coordinator.boiler.demand_reasons == {"a": ["below_setpoint"]}
    assert len(calls.on) == 1


async def test_off_valve_still_holds_frost_protection(hass, freezer):
    """An Off zone valve reports off: not a valve answer, 4.4 °C heats."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=4.4, hvac_action="off")
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), zone_mode=MODE_OFF)
    )
    await _tick(hass, freezer, coordinator, "06:00")
    assert coordinator.boiler.demand_reasons == {"a": ["below_setpoint"]}
    assert len(calls.on) == 1


async def test_heating_valve_counts_in_an_off_zone(hass, freezer):
    """A valve calling for heat fires the boiler, even in an Off zone."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=19.0, hvac_action="heating")
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), zone_mode=MODE_OFF)
    )
    await _tick(hass, freezer, coordinator, "06:00")
    assert coordinator.boiler.demand_reasons == {"a": ["valve"]}
    assert len(calls.on) == 1


async def test_room_without_temperature_has_no_setpoint_demand(hass, freezer):
    """No room sensor and no TRV temperature: only the period counts."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=None)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), program=REDUCED_ALL_DAY)
    )
    await _tick(hass, freezer, coordinator, "06:00")
    assert not calls.on


async def test_fresh_valve_decides_then_temperature(hass, freezer):
    """A fresh hvac_action wins over the temperature; stale, it does not."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=18.0, hvac_action="heating")
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass, _config(_switch_boiler(), program=REDUCED_ALL_DAY)
    )

    await _tick(hass, freezer, coordinator, "06:05")
    assert coordinator.boiler.demand_reasons == {"a": ["valve"]}
    assert len(calls.on) == 1

    # The valve is satisfied although the room reads 1 °C below.
    _trv(hass, current=17.0, hvac_action="idle")
    await _tick(hass, freezer, coordinator, "06:10")
    assert coordinator.boiler.demand_rooms == []
    assert len(calls.off) == 1

    # No report for 25 min: the temperature decides again.
    await _tick(hass, freezer, coordinator, "06:35")
    assert coordinator.boiler.demand_reasons == {"a": ["below_setpoint"]}
    assert len(calls.on) == 2


async def test_cloud_entity_demand_counts(hass, freezer):
    """A cloud entity mapped to its Matter valve reports the demand."""
    freezer.move_to(_utc("06:00"))
    cloud = "climate.a_cloud"
    _trv(hass)
    _trv(hass, entity_id=cloud, hvac_action="heating")
    hass.states.async_set(SWITCH, "off")
    config = _config(_switch_boiler(), program=REDUCED_ALL_DAY)
    config["matter_mappings"] = {cloud: [TRV]}
    _, coordinator, calls = await _setup(hass, config, rooms={"a": [cloud]})

    await _tick(hass, freezer, coordinator, "06:00")
    assert coordinator.boiler.demand_reasons == {"a": ["valve"]}
    assert len(calls.on) == 1


async def test_boiler_hvac_action_is_not_a_valve(hass, freezer):
    """The boiler's own hvac_action never counts as a room valve."""
    freezer.move_to(_utc("06:00"))
    _trv(hass)
    hass.states.async_set(
        CLIMATE_BOILER,
        "heat",
        {
            "hvac_modes": ["off", "heat"],
            "max_temp": 30,
            "hvac_action": "heating",
        },
    )
    boiler = {
        "entity_id": CLIMATE_BOILER,
        "min_on_minutes": 0,
        "min_off_minutes": 0,
    }
    _, coordinator, calls = await _setup(
        hass,
        _config(boiler, program=REDUCED_ALL_DAY),
        rooms={"a": [TRV, CLIMATE_BOILER]},
    )
    await _tick(hass, freezer, coordinator, "06:00")
    assert coordinator.boiler.demand_rooms == []
    assert calls.boiler_hvac() == ["off"]


async def test_ws_set_boiler_config(hass, hass_ws_client):
    """Validation, defaults, and clearing."""
    hass.states.async_set(SWITCH, "off")
    hass.states.async_set(
        CLIMATE_BOILER, "off", {"hvac_modes": ["off", "heat"]}
    )
    hass.states.async_set("light.x", "off")
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client()

    async def send(**payload):
        await client.send_json_auto_id(
            {"type": f"{DOMAIN}/set_boiler_config", **payload}
        )
        return await client.receive_json()

    for bad in (
        {"entity_id": "light.x"},
        {"entity_id": "switch.missing"},
        {"entity_id": CLIMATE_BOILER, "on_hvac_mode": "auto"},
        {"entity_id": SWITCH, "min_on_minutes": 61},
        {"entity_id": SWITCH, "flow_temperature_entity_id": "light.x"},
    ):
        assert not (await send(**bad))["success"], bad
    assert "boiler" not in entry.runtime_data.runtime_config

    assert (await send(entity_id=CLIMATE_BOILER))["success"]
    assert entry.runtime_data.runtime_config["boiler"] == {
        "entity_id": CLIMATE_BOILER,
        "on_hvac_mode": "heat",
        "off_hvac_mode": "off",
        "min_on_minutes": 10,
        "min_off_minutes": 10,
    }

    # Defaults follow the entity's modes: ViCare offers off / auto only.
    hass.states.async_set(
        CLIMATE_BOILER, "off", {"hvac_modes": ["off", "auto"]}
    )
    assert (await send(entity_id=CLIMATE_BOILER))["success"]
    boiler = entry.runtime_data.runtime_config["boiler"]
    assert (boiler["on_hvac_mode"], boiler["off_hvac_mode"]) == (
        "auto",
        "off",
    )

    # Offline (no hvac_modes): refused rather than a guessed mode.
    hass.states.async_set(CLIMATE_BOILER, "unavailable")
    assert not (await send(entity_id=CLIMATE_BOILER))["success"]
    assert entry.runtime_data.runtime_config["boiler"] == boiler
    hass.states.async_set(CLIMATE_BOILER, "auto", {"hvac_modes": ["auto"]})
    assert not (await send(entity_id=CLIMATE_BOILER))["success"]

    assert (await send(entity_id=SWITCH, min_off_minutes=5))["success"]
    assert entry.runtime_data.runtime_config["boiler"] == {
        "entity_id": SWITCH,
        "min_on_minutes": 10,
        "min_off_minutes": 5,
    }

    assert (
        await send(
            entity_id=SWITCH,
            outdoor_temperature_entity_id="sensor.outdoor",
            flow_temperature_entity_id=None,
        )
    )["success"]
    boiler = entry.runtime_data.runtime_config["boiler"]
    assert boiler["outdoor_temperature_entity_id"] == "sensor.outdoor"
    assert "flow_temperature_entity_id" not in boiler

    assert (await send(entity_id=None))["success"]
    assert "boiler" not in entry.runtime_data.runtime_config


async def test_boiler_candidates_skip_valve_accessories(hass):
    """Heating climate + standalone switch kept; valve accessories not."""
    from homeassistant.helpers import (
        device_registry as dr,
        entity_registry as er,
    )

    from custom_components.climate_manager.boiler import boiler_candidates

    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    def device(name: str, model: str | None = None) -> str:
        return dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("test", name)},
            model=model,
        ).id

    room_dev = device("room")
    valve_dev = device("valve", model="Radiator Valve X")
    relay_dev = device("relay")

    def entity(entity_id: str, device_id: str | None, **kwargs) -> None:
        domain, object_id = entity_id.split(".")
        ent_reg.async_get_or_create(
            domain,
            "test",
            object_id,
            suggested_object_id=object_id,
            device_id=device_id,
            **kwargs,
        )

    entity("climate.room", room_dev)
    entity("switch.room_open_window", room_dev)
    entity("switch.valve_child_lock", valve_dev)
    entity("switch.relay", relay_dev)
    entity(
        "switch.relay_led",
        relay_dev,
        entity_category=er.EntityCategory.CONFIG,
    )
    hass.states.async_set("climate.room", "heat", {"max_temp": 30})
    hass.states.async_set("climate.vitodens", "auto", {"max_temp": 60})
    for switch in (
        "switch.room_open_window",
        "switch.valve_child_lock",
        "switch.relay",
        "switch.relay_led",
    ):
        hass.states.async_set(switch, "off")
    hass.states.async_set("input_boolean.boiler", "off")
    hass.states.async_set("light.kitchen", "off")

    assert boiler_candidates(hass) == [
        "climate.vitodens",
        "input_boolean.boiler",
        "switch.relay",
    ]


async def test_climate_boiler_in_another_mode_switched_at_once(hass, freezer):
    """A boiler left in auto is neither on nor off: switched to the wanted
    mode at the first tick, without waiting for min off."""
    freezer.move_to(_utc("06:00"))
    _trv(hass)
    hass.states.async_set(
        CLIMATE_BOILER, "auto", {"hvac_modes": ["off", "heat", "auto"]}
    )
    boiler = {
        "entity_id": CLIMATE_BOILER,
        "min_on_minutes": 0,
        "min_off_minutes": 30,
    }
    _, coordinator, calls = await _setup(
        hass, _config(boiler, program=REDUCED_ALL_DAY)
    )

    await _tick(hass, freezer, coordinator, "06:00")
    assert calls.boiler_hvac() == ["off"]
    assert coordinator.boiler.is_on is False


async def test_offline_valve_demand_ignored(hass, freezer):
    """An unavailable valve keeping a "heating" hvac_action does not ask
    for heat; the fresh one of the same room decides."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=17.0, hvac_action="idle")
    hass.states.async_set(
        "climate.a_trv2", "unavailable", {"hvac_action": "heating"}
    )
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(
        hass,
        _config(_switch_boiler(), program=REDUCED_ALL_DAY),
        rooms={"a": [TRV, "climate.a_trv2"]},
    )

    await _tick(hass, freezer, coordinator, "06:00")
    assert coordinator.boiler.demand_rooms == []
    assert not calls.on


async def test_failed_switch_retried_next_tick(hass, freezer, caplog):
    """A switch command that fails leaves the state unknown to the
    integration: logged, and sent again at the next tick."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=20.0)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(hass, _config(_switch_boiler()))
    attempts = []

    async def broken(call):
        attempts.append(call)
        raise RuntimeError("zigbee timeout")

    hass.services.async_register("switch", "turn_on", broken)

    await _tick(hass, freezer, coordinator, "07:00")
    tried = len(attempts)
    assert tried >= 1
    assert coordinator.boiler.is_on is False
    failed = f"Failed to switch boiler {SWITCH} on: zigbee timeout"

    def warned() -> int:
        return sum(
            r.levelno == logging.WARNING and r.getMessage() == failed
            for r in caplog.records
        )

    assert warned() == 1

    # Retried, the same cause not warned again.
    await _tick(hass, freezer, coordinator, "07:01")
    assert len(attempts) > tried
    assert warned() == 1


async def test_switch_timeout_logged_and_retried(hass, freezer, caplog):
    """A boiler that does not answer in time: a timeout warning, and the
    command is sent again at the next tick."""
    freezer.move_to(_utc("06:00"))
    _trv(hass, current=20.0)
    hass.states.async_set(SWITCH, "off")
    _, coordinator, calls = await _setup(hass, _config(_switch_boiler()))
    attempts = []

    async def stuck(call):
        # What asyncio.timeout raises once TRV_COMMAND_TIMEOUT is over;
        # time is frozen here, so a real wait would never end.
        attempts.append(call)
        raise TimeoutError

    hass.services.async_register("switch", "turn_on", stuck)

    await _tick(hass, freezer, coordinator, "07:00")
    tried = len(attempts)
    assert tried >= 1
    assert coordinator.boiler.is_on is False
    assert any(m.startswith("timeout | boiler=") for m in caplog.messages)

    await _tick(hass, freezer, coordinator, "07:01")
    assert len(attempts) > tried
