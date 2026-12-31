# SPDX-License-Identifier: MIT
"""Climate Manager WebSocket command handlers.

Registers 20 WebSocket commands for the panel ↔ backend protocol:
- get_status: delegates to coordinator._build_status_payload() (D-07)
- get_config: returns full runtime_config plus derived climate_entities,
  matter_entities, and pairable_entities lists (A2 Option A/C), and the
  boiler_candidates list (boiler.boiler_candidates)
- set_period_temperatures: updates all 4 period temperatures
- set_time_program: validates and persists the global per-day program
- set_room_config: sparse-merges into rooms[room_id]
- set_person_config: sparse-merges into persons[person_id]
- subscribe_status: registers a push listener in connection.subscriptions
- reset_period_temperatures: resets period_temperatures to DEFAULT_PERIOD_TEMPERATURES
- create_zone: creates new heating zone with UUID, persists; seeds time_program
  from default_zone.time_program (Pitfall 1)
- rename_zone: renames custom zone or Default Zone (zone_id="default" → default_zone.name)
- set_zone_mode: sets zone mode via vol.In(VALID_MODES); zone_id="default" writes
  default_zone.mode (D-08)
- set_zone_preheat: sets preheat_enabled at zone scope (GAP-01; zone_id="default"
  writes default_zone.preheat_enabled — D-11)
- delete_zone: migrates rooms to Default Zone and removes the zone
- set_zone_time_program: validates program via validate_daily_program before any
  mutation
- reset_zone_time_program: restores zone time_program from 'default' or 'global'
  target; zone_id="default" resets default_zone.time_program (D-09)
- set_alignment_config: persists alignment_enabled bool (D-10, CALIB-01)
- set_matter_mapping: persists sparse matter_mappings[entity_id] and
  triggers coordinator listener refresh (D-15/D-16, MCALIB-01/02)
- suggest_matter_mappings: returns the vendors' auto-detected Matter
  pairings (read-only, no mutation)
- set_boiler_config: sets or clears the controlled boiler (climate, switch
  or input_boolean) and its min on/off durations
- set_preheat_return: sets how early pre-heat may start before the return
  from an absence of everyone
- set_presence_period: creates (no id) or replaces (id) a dated presence /
  absence period (an absence of everyone may carry its setback: Reduced or
  Frost protection); the whole list is validated (bounds, overlaps) first
- delete_presence_period: removes a presence / absence period by id

Removed in Phase 15 (D-06):
- reset_room_to_default_zone_program: rooms no longer have independent
  schedules; all rooms follow their zone exclusively

Removed in Phase 14 (D-08/D-09):
- set_global_mode: use set_zone_mode(zone_id="default") instead
- reset_time_program: use reset_zone_time_program(zone_id="default") instead

All handlers access state via the entry closure (never hass.data[DOMAIN]).
No handler writes the configuration: each asks ConfigManager for the change,
and _async_reply turns its outcome into the reply.

Security:
- T-03-04: vol.In/vol.Coerce schema gates reject invalid payloads before handler runs
- T-03-05: validate_daily_program gate rejects partial programs before any save
- T-03-06: HA WebSocket auth gate handles unauthenticated access (not our concern)
- T-03-07: get_status reads only configured sensor entity IDs; every hass.states.get
           result is guarded for None before reading state
- T-09-01: set_alignment_config vol.Required("enabled"): bool rejects non-bool
           payloads before handler runs (T-03-04 parity)
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
import voluptuous as vol

if TYPE_CHECKING:
    from . import ClimateManagerConfigEntry

from .boiler import boiler_candidates
from .config_manager import ConfigInvalid, ConfigNotFound
from .const import (
    BOILER_MAX_MIN_MINUTES,
    DOMAIN,
    PERIOD_COMFORT,
    PERIOD_FROST_PROTECTION,
    PERIOD_NORMAL,
    PERIOD_REDUCED,
    PREHEAT_RETURN_LEAD_RANGE,
    VALID_MODES,
    VALID_ABSENCE_SETBACKS,
    VALID_PRESENCE_PERIOD_KINDS,
)
from .trv import is_trv_entity
from .vendors import cloud_polling, pairable_entities, suggest_mappings

_LOGGER = logging.getLogger(__name__)


def _friendly_name(hass: HomeAssistant, entity_id: str) -> str:
    """Registry name, else the state's friendly_name, else entity_id."""
    reg = er.async_get(hass).async_get(entity_id)
    if reg is not None and reg.name:
        return reg.name
    state = hass.states.get(entity_id)
    if state is not None:
        return state.attributes.get("friendly_name", entity_id)
    return entity_id


def _current_temperature(hass: HomeAssistant, entity_id: str) -> float | None:
    """current_temperature attribute of a climate entity, if numeric."""
    state = hass.states.get(entity_id)
    value = state.attributes.get("current_temperature") if state else None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def async_register_commands(
    hass: HomeAssistant, entry: ClimateManagerConfigEntry
) -> None:
    """Register all Climate Manager WebSocket commands.

    Called once from async_setup_entry. Commands auto-unregister on entry unload
    (RESEARCH Pattern 3 — no explicit cleanup needed in async_unload_entry).
    """
    websocket_api.async_register_command(hass, _make_ws_get_status(entry))
    websocket_api.async_register_command(hass, _make_ws_get_config(entry))
    # D-08: set_global_mode removed; set_zone_mode handles zone_id="default"
    websocket_api.async_register_command(
        hass, _make_ws_set_period_temperatures(entry)
    )
    websocket_api.async_register_command(hass, _make_ws_set_time_program(entry))
    websocket_api.async_register_command(hass, _make_ws_set_room_config(entry))
    websocket_api.async_register_command(
        hass, _make_ws_set_person_config(entry)
    )
    websocket_api.async_register_command(hass, _make_ws_subscribe_status(entry))
    websocket_api.async_register_command(
        hass, _make_ws_reset_period_temperatures(entry)
    )
    # D-09: reset_time_program removed; reset_zone_time_program handles
    # zone_id="default"
    # D-06 (Phase 15): reset_room_to_default_zone_program removed; rooms follow
    # their zone exclusively
    websocket_api.async_register_command(hass, _make_ws_create_zone(entry))
    websocket_api.async_register_command(hass, _make_ws_rename_zone(entry))
    websocket_api.async_register_command(hass, _make_ws_set_zone_mode(entry))
    websocket_api.async_register_command(hass, _make_ws_set_zone_preheat(entry))
    websocket_api.async_register_command(hass, _make_ws_delete_zone(entry))
    websocket_api.async_register_command(
        hass, _make_ws_set_zone_time_program(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_reset_zone_time_program(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_set_preheat_return(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_set_alignment_config(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_get_alignment_status(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_set_matter_mapping(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_suggest_matter_mappings(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_set_boiler_config(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_set_presence_period(entry)
    )
    websocket_api.async_register_command(
        hass, _make_ws_delete_presence_period(entry)
    )


# ---------------------------------------------------------------------------
# Read commands
# ---------------------------------------------------------------------------


def _make_ws_get_status(entry: ClimateManagerConfigEntry):
    """Factory: create get_status handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/get_status",
        }
    )
    @websocket_api.async_response
    async def ws_get_status(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Return global status delegating to coordinator._build_status_payload().

        D-07 (Phase 14): ws_get_status delegates to _build_status_payload()
        eliminating the sensor-read duplication. The payload includes:
        - zones: {default: {mode, active_period}, <uuid>: {mode, active_period}}
        - present_persons: list of present person entity_ids
        - rooms_status: per-room entries with sensor data, preheat fields

        T-03-07: sensor entity IDs are read from stored config (never from
                 payload); every hass.states.get() result is guarded for None
                 inside _build_status_payload.
        """
        coordinator = entry.runtime_data.coordinator
        payload = coordinator._build_status_payload()
        connection.send_result(msg["id"], payload)

    return ws_get_status


async def _async_reply(
    connection: websocket_api.ActiveConnection,
    msg: dict,
    change: Awaitable,
    result: Callable[[Any], dict] = lambda _: {"success": True},
) -> None:
    """Await a ConfigManager change and send its outcome."""
    try:
        value = await change
    except ConfigNotFound as err:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, str(err))
    except ConfigInvalid as err:
        connection.send_error(
            msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err)
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.error("Saving the configuration: %s", err)
        connection.send_error(
            msg["id"], websocket_api.ERR_UNKNOWN_ERROR, str(err)
        )
    else:
        connection.send_result(msg["id"], result(value))


def _make_ws_get_config(entry: ClimateManagerConfigEntry):
    """Factory: create get_config handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/get_config",
        }
    )
    @websocket_api.async_response
    async def ws_get_config(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Return full runtime_config plus derived entity lists.

        D-25: climate_entities is the sorted list of all climate.* entity IDs
        from the HA entity registry. A2 Option A/C: matter_entities and
        pairable_entities are derived subsets filtered by entity registry
        platform. All three are merged into a NEW dict — runtime_config is
        never mutated so derived keys never pollute persistent storage
        (T-13-06).
        """
        entity_reg = er.async_get(hass)
        climate_reg_entries = [
            reg_entry
            for reg_entry in entity_reg.entities.values()
            if reg_entry.entity_id.split(".")[0] == "climate"
        ]
        climate_entities = sorted(e.entity_id for e in climate_reg_entries)
        # A2 Option A/C: derive platform-filtered lists from entity registry.
        # Merged into a NEW payload dict — runtime_config never mutated so
        # these derived keys never pollute persistent storage (T-13-06/D-25).
        matter_entities = sorted(
            e.entity_id for e in climate_reg_entries if e.platform == "matter"
        )
        # Entities a vendor can pair with Matter entities.
        pairable = pairable_entities(
            hass, [e.entity_id for e in climate_reg_entries]
        )
        payload = {
            **entry.runtime_data.runtime_config,
            "boiler_candidates": boiler_candidates(hass),
            "climate_entities": climate_entities,
            "matter_entities": matter_entities,
            "pairable_entities": pairable,
        }
        connection.send_result(msg["id"], payload)

    return ws_get_config


# ---------------------------------------------------------------------------
# Write commands
# ---------------------------------------------------------------------------


def _make_ws_set_period_temperatures(entry: ClimateManagerConfigEntry):
    """Factory: create set_period_temperatures handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_period_temperatures",
            vol.Required("temperatures"): {
                vol.Required(PERIOD_FROST_PROTECTION): vol.Coerce(float),
                vol.Required(PERIOD_REDUCED): vol.Coerce(float),
                vol.Required(PERIOD_NORMAL): vol.Coerce(float),
                vol.Required(PERIOD_COMFORT): vol.Coerce(float),
            },
        }
    )
    @websocket_api.async_response
    async def ws_set_period_temperatures(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Store the period temperatures."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_period_temperatures(
                msg["temperatures"]
            ),
        )

    return ws_set_period_temperatures


def _make_ws_set_time_program(entry: ClimateManagerConfigEntry):
    """Factory: create set_time_program handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_time_program",
            vol.Required("program"): dict,
        }
    )
    @websocket_api.async_response
    async def ws_set_time_program(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Validate and store the Default Zone's time program."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_zone_program(
                "default", msg["program"]
            ),
        )

    return ws_set_time_program


def _make_ws_set_room_config(entry: ClimateManagerConfigEntry):
    """Factory: create set_room_config handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_room_config",
            vol.Required("room_id"): str,
            vol.Required("config"): dict,
        }
    )
    @websocket_api.async_response
    async def ws_set_room_config(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Sparse-merge config into one room."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.update_room(
                msg["room_id"], msg["config"]
            ),
        )

    return ws_set_room_config


def _make_ws_set_person_config(entry: ClimateManagerConfigEntry):
    """Factory: create set_person_config handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_person_config",
            vol.Required("person_id"): str,
            vol.Required("config"): dict,
        }
    )
    @websocket_api.async_response
    async def ws_set_person_config(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Sparse-merge config into one person.

        Accepted keys: see ConfigManager.update_person.
        """
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.update_person(
                msg["person_id"], msg["config"]
            ),
        )

    return ws_set_person_config


def _make_ws_reset_period_temperatures(entry: ClimateManagerConfigEntry):
    """Factory: create reset_period_temperatures handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/reset_period_temperatures",
        }
    )
    @websocket_api.async_response
    async def ws_reset_period_temperatures(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Restore the default period temperatures."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.reset_period_temperatures(),
        )

    return ws_reset_period_temperatures


# ---------------------------------------------------------------------------
# Zone CRUD commands (Plan 05-01)
# ---------------------------------------------------------------------------


def _make_ws_create_zone(entry: ClimateManagerConfigEntry):
    """Factory: create create_zone handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/create_zone",
            vol.Required("name"): str,
        }
    )
    @websocket_api.async_response
    async def ws_create_zone(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Create a zone seeded with the Default Zone's program."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.create_zone(msg["name"]),
            lambda zone: zone,
        )

    return ws_create_zone


def _make_ws_rename_zone(entry: ClimateManagerConfigEntry):
    """Factory: create rename_zone handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/rename_zone",
            vol.Required("zone_id"): str,
            vol.Required("name"): str,
        }
    )
    @websocket_api.async_response
    async def ws_rename_zone(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Rename a zone; zone_id="default" is the Default Zone."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.rename_zone(msg["zone_id"], msg["name"]),
        )

    return ws_rename_zone


def _make_ws_set_zone_mode(entry: ClimateManagerConfigEntry):
    """Factory: create set_zone_mode handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_zone_mode",
            vol.Required("zone_id"): str,
            vol.Required("mode"): vol.In(VALID_MODES),
        }
    )
    @websocket_api.async_response
    async def ws_set_zone_mode(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Set a zone's mode; vol.In(VALID_MODES) gates it (T-05-02)."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_zone_mode(
                msg["zone_id"], msg["mode"]
            ),
        )

    return ws_set_zone_mode


def _make_ws_set_zone_preheat(entry: ClimateManagerConfigEntry):
    """Factory: create set_zone_preheat handler (GAP-01).

    Persists preheat_enabled at zone scope:
    - zone_id="default" → runtime_config["default_zone"]["preheat_enabled"]
      (D-11, Phase 14: was default_zone_preheat_enabled flat key)
    - custom zone_id    → runtime_config["zones"][zone_id]["preheat_enabled"]
    Modelled on _make_ws_rename_zone (dual-path default sentinel + CR-01
    snapshot/rollback).
    Security: T-12-11 — vol schema gates enabled:bool + zone_id:str;
    unknown custom zone_id returns ERR_NOT_FOUND; save failure rolls back.
    """

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_zone_preheat",
            vol.Required("zone_id"): str,
            vol.Required("enabled"): bool,
        }
    )
    @websocket_api.async_response
    async def ws_set_zone_preheat(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Enable or disable a zone's pre-heat."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_zone_preheat(
                msg["zone_id"], msg["enabled"]
            ),
        )

    return ws_set_zone_preheat


def _make_ws_delete_zone(entry: ClimateManagerConfigEntry):
    """Factory: create delete_zone handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/delete_zone",
            vol.Required("zone_id"): str,
        }
    )
    @websocket_api.async_response
    async def ws_delete_zone(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Delete a zone; its rooms move to the Default Zone."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.delete_zone(msg["zone_id"]),
        )

    return ws_delete_zone


def _make_ws_set_zone_time_program(entry: ClimateManagerConfigEntry):
    """Factory: create set_zone_time_program handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_zone_time_program",
            vol.Required("zone_id"): str,
            vol.Required("program"): dict,
        }
    )
    @websocket_api.async_response
    async def ws_set_zone_time_program(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Validate and store a zone's time program."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_zone_program(
                msg["zone_id"], msg["program"]
            ),
        )

    return ws_set_zone_time_program


def _make_ws_reset_zone_time_program(entry: ClimateManagerConfigEntry):
    """Factory: create reset_zone_time_program handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/reset_zone_time_program",
            vol.Required("zone_id"): str,
            vol.Required("target"): vol.In(["default", "global"]),
        }
    )
    @websocket_api.async_response
    async def ws_reset_zone_time_program(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Reset a zone's program (see ConfigManager)."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.reset_zone_program(
                msg["zone_id"], msg["target"]
            ),
        )

    return ws_reset_zone_time_program


# ---------------------------------------------------------------------------
# Subscription command
# ---------------------------------------------------------------------------


def _make_ws_subscribe_status(entry: ClimateManagerConfigEntry):
    """Factory: create subscribe_status handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/subscribe_status",
        }
    )
    @callback
    def ws_subscribe_status(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Subscribe to coordinator status push events.

        Registers a hass.bus listener in connection.subscriptions so HA
        automatically calls unsub() on connection close (RESEARCH A3 — verified in venv).
        Acknowledges the subscription immediately, then forwards fired events.
        """
        msg_id = msg["id"]

        @callback
        def _forward_status(event) -> None:  # noqa: ANN001
            connection.send_message(
                websocket_api.event_message(msg_id, event.data)
            )

        # HA calls unsub() for all connection.subscriptions values on close (A3)
        connection.subscriptions[msg_id] = hass.bus.async_listen(
            f"{DOMAIN}_status_update", _forward_status
        )
        # Acknowledge the subscription immediately
        connection.send_message(websocket_api.result_message(msg_id))

    return ws_subscribe_status


# ---------------------------------------------------------------------------
# Alignment config command (Plan 09-03, CALIB-01)
# ---------------------------------------------------------------------------


def _make_ws_set_preheat_return(entry: ClimateManagerConfigEntry):
    """Factory: create set_preheat_return handler."""

    low, high = PREHEAT_RETURN_LEAD_RANGE

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_preheat_return",
            vol.Required("max_lead_minutes"): vol.All(
                int, vol.Range(min=low, max=high)
            ),
        }
    )
    @websocket_api.async_response
    async def ws_set_preheat_return(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Store the pre-heat cap before the return from an absence."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_preheat_return(
                msg["max_lead_minutes"]
            ),
        )

    return ws_set_preheat_return


def _make_ws_set_alignment_config(entry: ClimateManagerConfigEntry):
    """Factory: create set_alignment_config handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_alignment_config",
            vol.Required("enabled"): bool,
        }
    )
    @websocket_api.async_response
    async def ws_set_alignment_config(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Enable or disable sensor alignment (T-09-01: bool only)."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_alignment(msg["enabled"]),
        )

    return ws_set_alignment_config


def _make_ws_get_alignment_status(entry: ClimateManagerConfigEntry):
    """Factory: create get_alignment_status handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/get_alignment_status",
        }
    )
    @websocket_api.async_response
    async def ws_get_alignment_status(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Return per-TRV alignment status for the Options card table.

        For every TRV entity across all managed rooms, returns:
          - entity_id, friendly_name
          - supports_alignment (bool)
          - last_aligned_at (ISO timestamp, or null if never aligned this run)
        """
        coordinator = entry.runtime_data.coordinator
        rooms = entry.runtime_data.rooms

        from homeassistant.helpers import area_registry as ar  # noqa: PLC0415

        area_reg = ar.async_get(hass)
        room_auto_sensors = entry.runtime_data.room_auto_sensors
        # Matter valves paired with another entity are aligned through
        # its rows (same dedup set as TRVGroup).
        matter_mappings: dict[str, list[str]] = (
            entry.runtime_data.runtime_config.get("matter_mappings", {})
        )
        grouped_matter: frozenset[str] = frozenset(
            eid for eids in matter_mappings.values() for eid in eids
        )

        trvs = []
        for area_id, entity_ids in rooms.items():
            # Mirror ws_get_status sensor resolution
            _area = area_reg.async_get_area(area_id)
            auto = room_auto_sensors.get(area_id, {})
            temp_sensor = getattr(
                _area, "temperature_entity_id", None
            ) or auto.get("temperature")
            room_temperature: float | None = None
            if temp_sensor:
                s = hass.states.get(temp_sensor)
                if s and s.state not in ("unavailable", "unknown"):
                    try:
                        room_temperature = float(s.state)
                    except (ValueError, TypeError):
                        pass

            # Alignable offsets, as the vendors resolve them (one row per
            # physical valve when the brand aligns per device).
            aligner = coordinator.aligner if coordinator else None
            targets = (
                aligner.targets(area_id, entry.runtime_data.runtime_config)
                if aligner
                else []
            )
            covered: set[str] = set()
            for target in targets:
                covered.update(
                    eid
                    for eid in (target.entity_id, target.temp_entity_id)
                    if eid is not None
                )
                trvs.append(
                    {
                        "entity_id": target.entity_id or target.temp_entity_id,
                        "device_id": target.device_id,
                        "area_id": area_id,
                        "friendly_name": (
                            target.name
                            if target.device_id is not None
                            else _friendly_name(hass, target.key)
                        ),
                        "supports_alignment": True,
                        "vendor": target.vendor.label,
                        "trv_temperature": _current_temperature(
                            hass, target.temp_entity_id
                        ),
                        "room_temperature": room_temperature,
                        "current_offset": aligner.current_offset(target),
                        "last_aligned_at": aligner.last_changed.get(target.key),
                    }
                )

            # TRVs no vendor can align
            for entity_id in entity_ids:
                if not is_trv_entity(hass, entity_id):
                    continue
                if entity_id in covered or entity_id in grouped_matter:
                    continue  # shown via its alignment row
                trvs.append(
                    {
                        "entity_id": entity_id,
                        "device_id": None,
                        "area_id": area_id,
                        "friendly_name": _friendly_name(hass, entity_id),
                        "supports_alignment": False,
                        "vendor": None,
                        "trv_temperature": _current_temperature(
                            hass, entity_id
                        ),
                        "room_temperature": room_temperature,
                        "current_offset": None,
                        "last_aligned_at": None,
                    }
                )

        connection.send_result(
            msg["id"],
            {
                "trvs": trvs,
                "cloud_polling": cloud_polling(hass),
            },
        )

    return ws_get_alignment_status


def _make_ws_set_matter_mapping(entry: ClimateManagerConfigEntry):
    """Factory: create set_matter_mapping handler.

    D-15/D-16: persists the sparse matter_mappings config and triggers
    atomic listener refresh in the coordinator.
    Security: T-13-04 — filter matter_entity_ids to climate.* only
    (Pitfall 7) before storage; non-climate entity_ids silently dropped.
    """

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_matter_mapping",
            vol.Required("entity_id"): str,
            vol.Required("matter_entity_ids"): list,
        }
    )
    @websocket_api.async_response
    async def ws_set_matter_mapping(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Store or remove the Matter entities paired with an entity."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_matter_mapping(
                msg["entity_id"], msg["matter_entity_ids"]
            ),
        )
        # D-16: watch the newly paired entities.
        coordinator = entry.runtime_data.coordinator
        if coordinator is not None:
            hass.async_create_task(
                coordinator._async_refresh_alignment_listeners()
            )

    return ws_set_matter_mapping


def _make_ws_suggest_matter_mappings(
    entry: ClimateManagerConfigEntry,
):
    """Factory: create suggest_matter_mappings handler."""

    @websocket_api.websocket_command(
        {vol.Required("type"): f"{DOMAIN}/suggest_matter_mappings"}
    )
    @websocket_api.async_response
    async def ws_suggest_matter_mappings(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Return the vendors' suggested Matter pairings (read-only)."""
        result = suggest_mappings(hass)
        connection.send_result(msg["id"], {"mappings": result})

    return ws_suggest_matter_mappings


# ---------------------------------------------------------------------------
# Boiler config command
# ---------------------------------------------------------------------------


def _make_ws_set_boiler_config(entry: ClimateManagerConfigEntry):
    """Factory: create set_boiler_config handler."""

    minutes = vol.All(int, vol.Range(min=0, max=BOILER_MAX_MIN_MINUTES))

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_boiler_config",
            vol.Required("entity_id"): vol.Any(None, str),
            vol.Optional("on_hvac_mode"): str,
            vol.Optional("off_hvac_mode"): str,
            vol.Optional("min_on_minutes"): minutes,
            vol.Optional("min_off_minutes"): minutes,
            vol.Optional("outdoor_temperature_entity_id"): vol.Any(None, str),
            vol.Optional("flow_temperature_entity_id"): vol.Any(None, str),
        }
    )
    @websocket_api.async_response
    async def ws_set_boiler_config(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Set (entity_id) or clear (entity_id=None) the boiler."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.set_boiler(hass, msg),
        )

    return ws_set_boiler_config


def _make_ws_set_presence_period(entry: ClimateManagerConfigEntry):
    """Factory: create set_presence_period handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_presence_period",
            vol.Optional("period_id"): str,
            vol.Required("kind"): vol.In(VALID_PRESENCE_PERIOD_KINDS),
            vol.Required("start"): str,
            vol.Required("end"): str,
            # Absent = everyone (time program zones included).
            vol.Optional("person_ids"): [vol.All(str, vol.Match(r"^person\."))],
            # What an absence of everyone holds; Reduced when missing.
            vol.Optional("setback"): vol.In(VALID_ABSENCE_SETBACKS),
        }
    )
    @websocket_api.async_response
    async def ws_set_presence_period(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Create (no period_id) or replace a presence / absence period."""
        keys = ("kind", "start", "end", "person_ids", "setback")
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.save_presence_period(
                {key: msg[key] for key in keys if key in msg},
                msg.get("period_id"),
            ),
            lambda period_id: {"success": True, "period_id": period_id},
        )

    return ws_set_presence_period


def _make_ws_delete_presence_period(entry: ClimateManagerConfigEntry):
    """Factory: create delete_presence_period handler."""

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/delete_presence_period",
            vol.Required("period_id"): str,
        }
    )
    @websocket_api.async_response
    async def ws_delete_presence_period(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict,
    ) -> None:
        """Remove a presence / absence period by id."""
        await _async_reply(
            connection,
            msg,
            entry.runtime_data.config.delete_presence_period(msg["period_id"]),
        )

    return ws_delete_presence_period
