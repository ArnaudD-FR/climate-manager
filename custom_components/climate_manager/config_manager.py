# SPDX-License-Identifier: MIT
"""The only writer of the integration's configuration.

Every change is a transaction on a copy of the configuration: it replaces
the configuration in use only once it is valid and saved, so a refused or
failed change leaves nothing to undo. Readers use
ClimateManagerData.runtime_config directly.
"""

import asyncio
import copy
import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .calendars import (
    normalise_calendar,
    prune_calendars,
    schedule_periods,
    unknown_calendar_ids,
)
from .const import (
    _DEFAULT_DAILY_PROGRAM,
    BOILER_DOMAINS,
    DEFAULT_BOILER_MIN_OFF_MINUTES,
    DEFAULT_BOILER_MIN_ON_MINUTES,
    DEFAULT_BOILER_OFF_HVAC_MODE,
    DEFAULT_BOILER_ON_HVAC_MODE,
    DEFAULT_PERIOD_TEMPERATURES,
    MODE_TIME_PROGRAM,
)
from .schedule import (
    period_bounds,
    validate_daily_program,
    validate_presence_periods,
)
from .storage import validate_zone_assignment

if TYPE_CHECKING:
    from . import ClimateManagerData


_LOGGER = logging.getLogger(__name__)


class ConfigNotFound(Exception):
    """The change names something that does not exist."""


class ConfigInvalid(Exception):
    """The change is refused: the configuration would be inconsistent."""


def _zone(config: dict, zone_id: str) -> dict:
    """The zone's settings; "default" is the Default Zone (T-05-01)."""
    if zone_id == "default":
        return config["default_zone"]
    zone = config.get("zones", {}).get(zone_id)
    if zone is None:
        raise ConfigNotFound(f"Zone {zone_id!r} not found")
    return zone


def _is_minutes(value: Any) -> bool:
    """A whole number of minutes, up to 8 hours."""
    return type(value) is int and 0 <= value <= 480


_BOILER_READING_SENSORS = (
    "outdoor_temperature_entity_id",
    "flow_temperature_entity_id",
)


def _with_boiler_hvac_defaults(hass: HomeAssistant, msg: dict) -> dict:
    """The payload with the omitted climate hvac modes filled in.

    Taken from the entity's own hvac_modes, like the panel does: on is
    "heat", else its first mode other than "off" (ViCare: off / auto);
    off is "off". An entity without such a mode (offline: no hvac_modes)
    leaves it None, refused by _boiler_config_error, rather than a
    default the boiler would reject at each switch (2026-12-07).
    """
    entity_id = msg["entity_id"]
    if not entity_id.startswith("climate."):
        return msg
    state = hass.states.get(entity_id)
    modes = (state.attributes.get("hvac_modes") or []) if state else []
    msg = dict(msg)
    if "on_hvac_mode" not in msg:
        msg["on_hvac_mode"] = (
            DEFAULT_BOILER_ON_HVAC_MODE
            if DEFAULT_BOILER_ON_HVAC_MODE in modes
            else next(
                (m for m in modes if m != DEFAULT_BOILER_OFF_HVAC_MODE),
                None,
            )
        )
    if "off_hvac_mode" not in msg:
        msg["off_hvac_mode"] = (
            DEFAULT_BOILER_OFF_HVAC_MODE
            if DEFAULT_BOILER_OFF_HVAC_MODE in modes
            else None
        )
    return msg


def _boiler_config_error(hass: HomeAssistant, msg: dict) -> str | None:
    """Validate a set_boiler_config payload against the live entity.

    A climate payload has its hvac modes filled in already
    (_with_boiler_hvac_defaults).
    """
    entity_id = msg["entity_id"]
    if entity_id.split(".", 1)[0] not in BOILER_DOMAINS:
        return f"Boiler must be one of: {', '.join(BOILER_DOMAINS)}"
    state = hass.states.get(entity_id)
    if state is None:
        return f"Unknown entity: {entity_id}"
    for key in _BOILER_READING_SENSORS:
        sensor = msg.get(key)
        if sensor and not sensor.startswith("sensor."):
            return f"{key} must be a sensor"
    if not entity_id.startswith("climate."):
        return None
    hvac_modes = state.attributes.get("hvac_modes") or []
    for key in ("on_hvac_mode", "off_hvac_mode"):
        mode = msg.get(key)
        if mode is None:
            return f"No hvac mode of {entity_id} for {key}: pick one"
        if mode not in hvac_modes:
            return f"{mode} is not a hvac mode of {entity_id}"
    return None


def _ongoing(periods: list, now: datetime) -> list:
    """The presence periods that have not ended."""
    return [p for p in periods if period_bounds(p, now.tzinfo)[1] > now]


class ConfigManager:
    """Applies the changes to the configuration, one at a time."""

    def __init__(self, data: "ClimateManagerData") -> None:
        """Write data.runtime_config through data.store."""
        self._data = data
        self._lock = asyncio.Lock()

    async def _write(
        self,
        change: Callable[[dict], Any],
        *,
        evaluate: bool = True,
        zone_mode: tuple[str, str] | None = None,
        person_mode: tuple[str, str] | None = None,
    ) -> Any:
        """Apply change to a copy, save it, put it in use and notify.

        Returns what change returns. change raises ConfigNotFound or
        ConfigInvalid to refuse.
        """
        async with self._lock:
            config = copy.deepcopy(self._data.runtime_config)
            result = change(config)
            try:
                validate_zone_assignment(config)
            except ValueError as err:
                raise ConfigInvalid(str(err)) from err
            await self._data.store.async_save(config)
            self._data.runtime_config = config
            coordinator = self._data.coordinator
            if coordinator is not None:
                coordinator.config_changed(
                    evaluate=evaluate,
                    zone_mode=zone_mode,
                    person_mode=person_mode,
                )
            return result

    # ------------------------------------------------------------------
    # Zones
    # ------------------------------------------------------------------

    async def create_zone(self, name: str) -> dict:
        """Add a Time program zone; returns it with its zone_id.

        Its program starts as a copy of the Default Zone's.
        """

        def _change(config: dict) -> dict:
            zone_id = str(uuid.uuid4())
            zone = {
                "name": name,
                "mode": MODE_TIME_PROGRAM,
                "time_program": copy.deepcopy(
                    config["default_zone"]["time_program"]
                ),
            }
            config.setdefault("zones", {})[zone_id] = zone
            return {"zone_id": zone_id, **zone}

        return await self._write(_change)

    async def rename_zone(self, zone_id: str, name: str) -> None:
        """Rename a zone."""

        def _change(config: dict) -> None:
            _zone(config, zone_id)["name"] = name

        await self._write(_change)

    async def set_zone_mode(self, zone_id: str, mode: str) -> None:
        """Set a zone's mode (panel and zone mode select entity)."""

        def _change(config: dict) -> None:
            _zone(config, zone_id)["mode"] = mode

        await self._write(_change, zone_mode=(zone_id, mode))

    async def set_zone_preheat(self, zone_id: str, enabled: bool) -> None:
        """Enable or disable a zone's pre-heat."""

        def _change(config: dict) -> None:
            _zone(config, zone_id)["preheat_enabled"] = enabled

        await self._write(_change)

    async def set_zone_program(self, zone_id: str, program: dict) -> None:
        """Store a zone's time program, once validated (T-05-08)."""
        ok, error = validate_daily_program(program)
        if not ok:
            raise ConfigInvalid(error)

        def _change(config: dict) -> None:
            _zone(config, zone_id)["time_program"] = copy.deepcopy(program)

        await self._write(_change)

    async def reset_zone_program(self, zone_id: str, target: str) -> None:
        """Reset a zone's program.

        target "default" is the built-in program, "global" the Default
        Zone's. The Default Zone always gets the built-in one.
        """

        def _change(config: dict) -> None:
            zone = _zone(config, zone_id)
            source = _DEFAULT_DAILY_PROGRAM
            if target == "global" and zone_id != "default":
                source = config["default_zone"]["time_program"]
            zone["time_program"] = copy.deepcopy(source)

        await self._write(_change)

    async def delete_zone(self, zone_id: str) -> None:
        """Delete a custom zone; its rooms move to the Default Zone."""

        def _change(config: dict) -> None:
            if zone_id not in config.get("zones", {}):
                raise ConfigNotFound(f"Zone {zone_id!r} not found")
            # D-06: the key is removed, never set to None.
            for room in config.get("rooms", {}).values():
                if room.get("zone_id") == zone_id:
                    del room["zone_id"]
            del config["zones"][zone_id]

        await self._write(_change)

    # ------------------------------------------------------------------
    # Period temperatures, rooms and persons
    # ------------------------------------------------------------------

    async def set_period_temperatures(self, temperatures: dict) -> None:
        """Store the given period temperatures, keeping the others."""

        def _change(config: dict) -> None:
            config.setdefault("period_temperatures", {}).update(temperatures)

        await self._write(_change)

    async def reset_period_temperatures(self) -> None:
        """Restore the default period temperatures."""

        def _change(config: dict) -> None:
            config["period_temperatures"] = dict(DEFAULT_PERIOD_TEMPERATURES)

        await self._write(_change)

    async def update_room(self, room_id: str, values: dict) -> None:
        """Merge values into one room's settings.

        zone_id None moves the room to the Default Zone (D-06).
        preheat_max_lead_minutes outside [0, 480] is dropped, as are the
        keys that no longer exist.
        """
        values = dict(values)

        def _change(config: dict) -> None:
            room = config.setdefault("rooms", {}).setdefault(room_id, {})
            if "zone_id" in values and values["zone_id"] is None:
                del values["zone_id"]
                room.pop("zone_id", None)
            if "preheat_max_lead_minutes" in values:
                if not _is_minutes(values["preheat_max_lead_minutes"]):
                    del values["preheat_max_lead_minutes"]
            # Learned pre-heat parameters are never set: drop the keys a
            # cached panel may still send, and any value saved before.
            for key in ("preheat_boost_factor", "preheat_anticipation"):
                values.pop(key, None)
                room.pop(key, None)
            # GAP-01, D-07: keys a legacy caller may still send.
            values.pop("preheat_enabled", None)
            values.pop("room_mode", None)
            room.update(values)

        await self._write(_change)

    async def update_person(self, person_id: str, values: dict) -> None:
        """Merge values into one person's settings.

        Accepted keys (all optional, sparse merge per D-09):
          mode: str
          room_ids: list[str]
          schedule / schedule_even / schedule_odd: DailyProgram
          schedule_type: "single" | "even_odd"
          calendars: {id: {
            "name": str,
            "entity_id": str,       # must start with "calendar." (T-11-06)
            "event_means": "absent" | "present",
            "gap_handling": "exact" | "day_span" | "threshold",
            "gap_threshold_minutes": int (0-480, clamped),
          }}: added or replaced by id, never removed here
          calendar_id: str          # the Calendar mode's calendar
          wakeup_advance_minutes: int (0-480; D-02)

        A calendar no timetable nor the Calendar mode names any more is
        removed. An invalid calendar, or an unknown calendar_id, refuses
        the whole change.
        """
        values = dict(values)
        mode_change = (person_id, values["mode"]) if "mode" in values else None

        def _change(config: dict) -> None:
            stored = config.get("persons", {}).get(person_id, {})
            incoming = dict(values)
            # SCHED-05: switching to even_odd seeds both weeks. The guard is
            # the key's absence: an empty schedule is not overwritten.
            if incoming.get("schedule_type") == "even_odd":
                if "schedule_even" not in stored:
                    for week in ("schedule_even", "schedule_odd"):
                        incoming.setdefault(
                            week, copy.deepcopy(stored.get("schedule", {}))
                        )
            incoming.pop("calendar_config", None)
            # T-11-06 (ASVS V5): only calendar entities and known meanings
            # are stored.
            calendars = dict(stored.get("calendars") or {})
            sent = incoming.pop("calendars", {})
            if not isinstance(sent, dict):
                sent = {"": None}
            for calendar_id, raw in sent.items():
                calendar = normalise_calendar(raw)
                if calendar is None or not calendar_id:
                    raise ConfigInvalid("Invalid calendar")
                calendars[calendar_id] = calendar
            unknown = unknown_calendar_ids(
                [incoming, *schedule_periods(incoming)], calendars
            )
            if unknown:
                raise ConfigInvalid(
                    f"Unknown calendar_id: {', '.join(sorted(unknown))}"
                )
            if calendars:
                incoming["calendars"] = calendars
            # D-02: the old name of wakeup_advance_minutes.
            if "preheat_lead_minutes" in incoming:
                incoming["wakeup_advance_minutes"] = incoming.pop(
                    "preheat_lead_minutes"
                )
            if "wakeup_advance_minutes" in incoming:
                if not _is_minutes(incoming["wakeup_advance_minutes"]):
                    del incoming["wakeup_advance_minutes"]
            person = config.setdefault("persons", {}).setdefault(person_id, {})
            person.update(incoming)
            prune_calendars(person)

        await self._write(_change, person_mode=mode_change)

    # ------------------------------------------------------------------
    # Presence and absence periods
    # ------------------------------------------------------------------

    async def save_presence_period(
        self, values: dict, period_id: str | None = None
    ) -> str:
        """Create (no period_id) or replace a period; returns its id.

        values: kind, start, end and, optionally, person_ids (absent =
        everyone) and setback. The resulting list is validated as a whole
        (bounds, kinds, overlaps between periods sharing a person); a
        return already past is refused, the period would be pruned at
        once.
        """
        period = {"id": period_id or uuid.uuid4().hex, **values}
        if "person_ids" in period:
            period["person_ids"] = sorted(set(period["person_ids"]))

        def _change(config: dict) -> str:
            periods = list(config.get("presence_periods") or [])
            if period_id is None:
                periods.append(period)
            else:
                ids = [p.get("id") for p in periods]
                if period_id not in ids:
                    raise ConfigNotFound(
                        f"Presence period {period_id!r} not found"
                    )
                periods[ids.index(period_id)] = period
            valid, error = validate_presence_periods(periods)
            if not valid:
                raise ConfigInvalid(error)
            now = dt_util.now()
            if period_bounds(period, now.tzinfo)[1] <= now:
                raise ConfigInvalid("The period has already ended")
            periods.sort(key=lambda p: p["start"])
            config["presence_periods"] = periods
            return period["id"]

        return await self._write(_change)

    async def delete_presence_period(self, period_id: str) -> None:
        """Remove a period by id."""

        def _change(config: dict) -> None:
            old = config.get("presence_periods") or []
            kept = [p for p in old if p.get("id") != period_id]
            if len(kept) == len(old):
                raise ConfigNotFound(f"Presence period {period_id!r} not found")
            config["presence_periods"] = kept

        await self._write(_change)

    async def prune_presence_periods(self, now: datetime) -> list:
        """Drop the periods that have ended; returns those left.

        Called by the evaluation, which uses the result: no other one is
        requested. A failed save leaves them stored, to be retried by the
        next evaluation.
        """
        periods = self._data.runtime_config.get("presence_periods") or []
        kept = _ongoing(periods, now)
        if len(kept) == len(periods):
            return periods

        def _change(config: dict) -> list:
            left = _ongoing(config.get("presence_periods") or [], now)
            config["presence_periods"] = left
            return left

        _LOGGER.info(
            "presence | %d period(s) ended, removed", len(periods) - len(kept)
        )
        try:
            return await self._write(_change, evaluate=False)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Saving the pruned presence periods: %s", err)
            return kept

    # ------------------------------------------------------------------
    # Pre-heat, alignment, Matter pairings and boiler
    # ------------------------------------------------------------------

    async def set_preheat_return(self, max_lead_minutes: int) -> None:
        """Store the pre-heat cap before the return from an absence."""

        def _change(config: dict) -> None:
            config["preheat_return_max_lead_minutes"] = max_lead_minutes

        await self._write(_change)

    async def set_alignment(self, enabled: bool) -> None:
        """Enable or disable sensor alignment.

        No evaluation: alignment runs on the next scheduled cycle, so as
        not to spend the vendor's cloud quota.
        """

        def _change(config: dict) -> None:
            config["alignment_enabled"] = enabled

        await self._write(_change, evaluate=False)

    async def set_matter_mapping(
        self, entity_id: str, matter_entity_ids: list
    ) -> None:
        """Store or remove the Matter entities paired with an entity.

        Only climate entities are kept (T-13-04); none removes the key.
        """
        matter = [
            e
            for e in matter_entity_ids
            if isinstance(e, str) and e.startswith("climate.")
        ]

        def _change(config: dict) -> None:
            mappings = config.setdefault("matter_mappings", {})
            if matter:
                mappings[entity_id] = matter
            else:
                mappings.pop(entity_id, None)

        await self._write(_change)

    async def add_matter_mappings(self, suggestions: dict) -> bool:
        """Add the pairings of entities that have none; True if any."""
        current = self._data.runtime_config.get("matter_mappings", {})
        if all(entity_id in current for entity_id in suggestions):
            return False

        def _change(config: dict) -> None:
            mappings = config.setdefault("matter_mappings", {})
            for entity_id, matter in suggestions.items():
                mappings.setdefault(entity_id, matter)

        await self._write(_change)
        return True

    async def set_boiler(self, hass: HomeAssistant, payload: dict) -> None:
        """Set (entity_id) or clear (entity_id None) the boiler.

        The hvac modes only apply to a climate entity and must be among
        its hvac_modes.
        """
        boiler = None
        if payload["entity_id"] is not None:
            payload = _with_boiler_hvac_defaults(hass, payload)
            error = _boiler_config_error(hass, payload)
            if error is not None:
                raise ConfigInvalid(error)
            boiler = {
                "entity_id": payload["entity_id"],
                "min_on_minutes": payload.get(
                    "min_on_minutes", DEFAULT_BOILER_MIN_ON_MINUTES
                ),
                "min_off_minutes": payload.get(
                    "min_off_minutes", DEFAULT_BOILER_MIN_OFF_MINUTES
                ),
            }
            if payload["entity_id"].startswith("climate."):
                boiler["on_hvac_mode"] = payload["on_hvac_mode"]
                boiler["off_hvac_mode"] = payload["off_hvac_mode"]
            # Optional sensors recorded with each pre-heat sample.
            for key in _BOILER_READING_SENSORS:
                if payload.get(key):
                    boiler[key] = payload[key]

        def _change(config: dict) -> None:
            if boiler is None:
                config.pop("boiler", None)
            else:
                config["boiler"] = boiler

        await self._write(_change)
