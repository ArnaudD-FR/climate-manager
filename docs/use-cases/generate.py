# SPDX-License-Identifier: MIT
"""Generate use-case screenshot data from the real coordinator.

This is not a test in the assertion sense — it is a data generator that reuses
the Home Assistant test harness (the `hass` fixture + custom-integration
plugin). For every ``docs/use-cases/<slug>/scenario.py`` it:

1. sets the integration's runtime config to the scenario's user-authored config,
2. seeds the surrounding HA world (TRV temperatures, person entities, calendar
   events) exactly as the scenario declares it,
3. pins the clock to the scenario's moment and runs the real coordinator
   evaluation,
4. records ``coordinator._build_status_payload()`` — the genuine present-persons,
   per-room and per-zone periods, and pre-heat state — into
   ``docs/use-cases/<slug>/scenario.json``.

The browser harness (``docs/use-cases/_harness.html``) then renders the panel
from that JSON, and ``docs/screenshot.js`` pins the browser clock to the same
moment, so the screenshots are coherent by construction. No status values are
hand-written. The temperature history of the room cards comes from the same
coordinator, replayed over the previous 24 hours: its setpoints drive a simple
thermal model, whose temperature the valves report back to it. See ``docs/use-cases/AGENT.md``.

Run via: ``make use-case-data`` (``pixi run use-case-data``).
"""

from __future__ import annotations

import contextlib
import copy
import datetime
import importlib.util
import json
import math
import pathlib
import re

from freezegun import freeze_time
from homeassistant.components import frontend
from homeassistant.core import SupportsResponse
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.climate_manager.const import DOMAIN

_USE_CASES_DIR = pathlib.Path(__file__).resolve().parent
_REPO_ROOT = _USE_CASES_DIR.parents[1]

# History of the room cards: 24 h, one point every 10 min.
_HISTORY_STEP = datetime.timedelta(minutes=10)
_HISTORY_POINTS = 145
# Thermal model, shaped on real readings. A heated room climbs at
# _HEATING_RATE °C per hour (a scenario may set its own "heating_rate") and
# overshoots a little. An unheated one drops fast, then slowly: towards
# _WALL_GAP below its walls, which follow the air much later.
_HEATING_RATE = 2.0
_OVERSHOOT = 0.4
_WALL_GAP = 2.3
_AIR_HOURS = 3.5
_WALL_HOURS = 30.0


def _load_scenarios() -> list[dict]:
    """Load every ``docs/use-cases/<slug>/scenario.py`` SCENARIO dict."""
    scenarios: list[dict] = []
    for path in sorted(_USE_CASES_DIR.glob("*/scenario.py")):
        mod_name = f"scenario_{path.parent.name.replace('-', '_')}"
        spec = importlib.util.spec_from_file_location(mod_name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if hasattr(module, "SCENARIO"):
            scenarios.append(module.SCENARIO)
    return scenarios


def _variants(scenario: dict) -> list[dict]:
    """Return the scenario's variants.

    A scenario may declare ``variants`` — a list of ``{id, now, caption,
    states}`` showing the same configuration at different moments / world
    states (e.g. a person present vs. away). Legacy single-moment scenarios
    (no ``variants`` key) yield one variant with ``id=None`` written to the
    old ``scenario.json`` filename for back-compat.
    """
    if "variants" in scenario:
        return scenario["variants"]
    return [{"id": None, "now": scenario["now"]}]


def _merge_states(base: dict, overrides: dict) -> dict:
    """Deep-merge per-variant state overrides onto the base world states."""
    merged = copy.deepcopy(base)
    for entity_id, override in overrides.items():
        if entity_id in merged:
            if "state" in override:
                merged[entity_id]["state"] = override["state"]
            if "attributes" in override:
                merged[entity_id].setdefault("attributes", {}).update(
                    override["attributes"]
                )
        else:
            merged[entity_id] = copy.deepcopy(override)
    return merged


def _register_calendar(hass, calendars: dict) -> None:
    """Register a calendar.get_events handler returning scenario events."""

    async def _get_events(call):
        targets = call.data.get("entity_id") or []
        if isinstance(targets, str):
            targets = [targets]
        return {
            eid: {"events": calendars.get(eid, {}).get("events", [])}
            for eid in targets
        }

    hass.services.async_register(
        "calendar",
        "get_events",
        _get_events,
        supports_response=SupportsResponse.ONLY,
    )


@contextlib.asynccontextmanager
async def _integration(hass, scenario: dict):
    """The integration set up on the scenario's config, torn down after."""
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entry.runtime_data.runtime_config = scenario["config"]
    entry.runtime_data.rooms = scenario["rooms"]

    coord = entry.runtime_data.coordinator
    coord._build_domain_objects(scenario["config"])
    yield coord

    # Tear down so the next setup starts fresh. The integration registers a
    # sidebar panel on setup but does not remove it on unload, so drop it here
    # to avoid an "Overwriting panel" error on the next setup.
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    frontend.async_remove_panel(hass, DOMAIN)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()


class _Room:
    """Air and wall temperatures of one simulated room."""

    def __init__(self, temp: float, rate: float, seed: int) -> None:
        self.temp = self.walls = temp
        self.rate = rate
        self.seed = seed
        self.overshoot = 0.0
        self.heating = False

    def step(self, k: int, setpoint: float) -> float:
        """Advance one history step; return what a sensor would read."""
        hours = _HISTORY_STEP.total_seconds() / 3600
        self.heating = self.temp < setpoint - 0.05
        if not self.heating:
            # Holding a setpoint takes heat now and then.
            self.heating = (
                abs(self.temp - setpoint) < 0.15
                and math.sin(k * 0.5 + self.seed) > 0.4
            )
        if self.temp < setpoint - 0.05:
            self.temp = min(setpoint, self.temp + self.rate * hours)
            if self.temp == setpoint:
                self.overshoot = _OVERSHOOT
        else:
            low = max(setpoint, min(self.temp, self.walls - _WALL_GAP))
            self.temp += (low - self.temp) * hours / _AIR_HOURS
        self.walls += (self.temp - self.walls) * hours / _WALL_HOURS
        # A valve holding its setpoint makes the reading waver.
        waver = 0.0
        if abs(self.temp - setpoint) < 0.15:
            waver = 0.15 * math.sin(k * 1.9 + self.seed) + 0.1 * math.sin(
                k * 0.6 + self.seed
            )
        reading = self.temp + waver + self.overshoot
        self.overshoot *= 0.7
        return reading


def _report(hass, entity_id: str, **attributes) -> None:
    """Update a valve's attributes, as the device reporting them would."""
    state = hass.states.get(entity_id)
    hass.states.async_set(
        entity_id, state.state, {**state.attributes, **attributes}
    )


async def _history(
    hass, scenario: dict, now: datetime.datetime, calls: list
) -> dict[str, dict[str, list[float]]]:
    """{climate entity_id: {"current": [...], "target": [...]}}.

    The real coordinator is replayed over the past day: the setpoints it sends
    heat a simulated room, whose temperature the valve reports back. A valve
    reports the setpoint it was sent, as a real one does, so that no push looks
    like a manual change.
    """
    entity_ids = [e for ids in scenario["rooms"].values() for e in ids]
    sent = {
        e: hass.states.get(e).attributes.get("temperature") for e in entity_ids
    }
    rooms: dict[str, _Room] = {}
    history = {
        e: {"current": [], "target": [], "heating": []} for e in entity_ids
    }
    rate = scenario.get("heating_rate", _HEATING_RATE)
    normal = scenario["config"]["period_temperatures"]["normal"]
    async with _integration(hass, scenario) as coord:
        # The steps before the window are not recorded. There is always one:
        # nothing is sent to the valves before it, so the rooms start on what
        # it sends.
        first = _HISTORY_POINTS + 6 * scenario.get("warmup_hours", 0)
        for k in range(first, -1, -1):
            moment = now - _HISTORY_STEP * k
            with freeze_time(moment):
                await coord.async_evaluate(moment)
                await hass.async_block_till_done()
            for call in calls:
                sent[call.data["entity_id"]] = call.data["temperature"]
            calls.clear()
            for seed, entity_id in enumerate(entity_ids):
                _report(hass, entity_id, temperature=sent[entity_id])
                if k == first:
                    continue
                room = rooms.setdefault(
                    # Never start on a boosted setpoint.
                    entity_id,
                    _Room(min(sent[entity_id], normal), rate, seed),
                )
                reading = round(room.step(k, sent[entity_id]), 1)
                _report(hass, entity_id, current_temperature=reading)
                if k >= _HISTORY_POINTS:
                    continue
                history[entity_id]["current"].append(reading)
                history[entity_id]["target"].append(sent[entity_id])
                history[entity_id]["heating"].append(room.heating)
    return history


def _end_on(temps: list[float], current: float) -> list[float]:
    """The card's value is the scenario's: bend the recent end towards it."""
    gap = current - temps[-1]
    # A larger rise shows as a room warming by itself. A drop reads as a
    # window left open, within reason.
    assert -2.5 <= gap <= 0.4, (
        f"scenario says {current}, its simulated day ends at {temps[-1]:.1f}"
    )
    last = len(temps) - 1
    return [round(t + gap * (k / last) ** 8, 1) for k, t in enumerate(temps)]


def _preheat_marks(scenario, variant, history) -> list[dict]:
    """Callouts for the open room's graph: each pre-heat and its target step.

    Read from the replayed setpoints, so that they cannot contradict them: a
    pre-heat is a run boosted above Normal, ahead of the next Normal or
    Comfort step of the (single) zone program.
    """
    if not scenario.get("mark_preheats"):
        return []
    now = datetime.datetime.fromisoformat(variant["now"])
    entity_id = scenario["rooms"][scenario["open_room"]][0]
    config = scenario["config"]
    normal = config["period_temperatures"]["normal"]
    program = config["default_zone"]["time_program"]
    targets = history[entity_id]["target"]

    runs: list[list[datetime.datetime]] = []
    for k, target in enumerate(targets):
        if target <= normal:
            continue
        time = now - _HISTORY_STEP * (len(targets) - 1 - k)
        if runs and time - runs[-1][1] == _HISTORY_STEP:
            runs[-1][1] = time
        else:
            runs.append([time, time])

    marks = []
    for start, last in runs:
        step, mode = next(
            (entry["start"], entry["mode"])
            for entry in program[f"{start:%a}".lower()]
            if entry["start"] > f"{start:%H:%M}"
            and entry["mode"] in ("normal", "comfort")
        )
        at = datetime.datetime.fromisoformat(f"{start.date()}T{step}+00:00")
        marks.append(
            {
                "from": start.isoformat(),
                "to": (last + _HISTORY_STEP).isoformat(),
                "at": at.isoformat(),
                "label": (f"{start:%H:%M} pre-heat → {mode.title()} at {step}"),
            }
        )
    return marks


async def _generate_variant(
    hass, hass_storage: dict, scenario: dict, variant: dict
) -> pathlib.Path:
    """Generate one variant's scenario.json with a fresh integration setup.

    Each variant gets its own setup → evaluate → teardown so no coordinator
    state (cached calendar presence, pre-heat baselines) can leak between a
    use case's present/away moments.
    """
    world = scenario["hass"]
    areas = world.get("areas", {})
    humidity = scenario.get("humidity", {})
    now_dt = datetime.datetime.fromisoformat(variant["now"])
    states = _merge_states(world["states"], variant.get("states", {}))

    # Seed the HA world for this variant (TRVs, persons, trackers).
    for entity_id, state in states.items():
        hass.states.async_set(
            entity_id, state["state"], state.get("attributes", {})
        )

    # Mock the climate services the evaluation issues, plus calendar events.
    # These handlers are stateless; re-registering per variant just overwrites.
    # A variant may override the calendar event set (e.g. a canceled class) via
    # its own "calendars"; otherwise the scenario-level calendars are used.
    calls = async_mock_service(hass, "climate", "set_temperature")
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")
    _register_calendar(
        hass, variant.get("calendars", scenario.get("calendars", {}))
    )

    # Pin HA's timezone to UTC so schedule "HH:MM" values are interpreted in
    # UTC — the same clock the browser harness is pinned to (no tz drift).
    await hass.config.async_set_time_zone("UTC")

    history = await _history(hass, scenario, now_dt, calls)
    # What the replay learned must not change the status computed next.
    hass_storage.clear()
    # It also moved the valves: restore the scenario's world.
    for entity_id, state in states.items():
        hass.states.async_set(
            entity_id, state["state"], state.get("attributes", {})
        )

    async with _integration(hass, scenario) as coord:
        # Pin the clock and run the real evaluation.
        with freeze_time(now_dt):
            await coord.async_evaluate(now_dt)
            status = coord._build_status_payload()

    # Inject cosmetic, non-engine fields (display names, humidity).
    for room in status["rooms_status"]:
        area_id = room["area_id"]
        if area_id in areas:
            room["name"] = areas[area_id]["name"]
        if area_id in humidity:
            room["humidity"] = humidity[area_id]

    variant_world = dict(world)
    variant_world["states"] = states
    for entity_id, series in history.items():
        current = states[entity_id]["attributes"]["current_temperature"]
        series["current"] = _end_on(series["current"], current)
        # A valve calls for heat in a room well below its setpoint.
        series["heating"] = [
            heating or temp < target - 0.5
            for heating, temp, target in zip(
                series["heating"], series["current"], series["target"]
            )
        ]
    variant_world["history"] = history
    variant_world["history_marks"] = _preheat_marks(scenario, variant, history)
    out = {
        "now": variant["now"],
        "variant": variant["id"],
        "open_room": scenario.get("open_room"),
        "edit_period": scenario.get("edit_period"),
        "caption": variant.get("caption", ""),
        "config": scenario["config"],
        "status": status,
        "hass": variant_world,
    }
    folder = _USE_CASES_DIR / scenario["slug"]
    folder.mkdir(parents=True, exist_ok=True)
    name = (
        "scenario.json"
        if variant["id"] is None
        else f"scenario.{variant['id']}.json"
    )
    out_path = folder / name
    text = json.dumps(out, indent=2, default=str, ensure_ascii=False)
    text = re.sub(
        r"\[(?:[\d.,\s]|true|false)+\]", lambda m: "".join(m[0].split()), text
    )
    out_path.write_text(text + "\n")

    return out_path


async def _generate_one(
    hass, hass_storage: dict, scenario: dict
) -> list[pathlib.Path]:
    return [
        await _generate_variant(hass, hass_storage, scenario, variant)
        for variant in _variants(scenario)
    ]


async def test_generate_use_cases(hass, hass_storage) -> None:
    """Generate scenario.json for every use case (data generator, not a test)."""
    scenarios = _load_scenarios()
    assert scenarios, "no docs/use-cases/<slug>/scenario.py files found"
    for scenario in scenarios:
        paths = await _generate_one(hass, hass_storage, scenario)
        for path in paths:
            print(f"  wrote {path.relative_to(_REPO_ROOT)}")
