# SPDX-License-Identifier: MIT
"""Climate Manager storage layer.

Provides ClimateManagerStore: a thin wrapper around HA's Store helper
that implements sparse-merge loading over DEFAULT_CONFIG and async save.

Design decisions (from RESEARCH.md):
- Pattern 3: Store with schema version and sparse defaults
- Pitfall 2: Never use open()/json.load/json.dump — all I/O via Store
- Pitfall 3: Schema goes here, NOT in ConfigEntry.options
- Note: serialize_in_event_loop parameter not present in HA 2024.x Store
  (was added in later HA core; use default Store constructor for compatibility)
"""

import copy

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .calendars import migrate_calendars
from .const import (
    DEFAULT_CONFIG,
    STORAGE_KEY,
    STORAGE_VERSION,
    _DEFAULT_DAILY_PROGRAM,
)


_SENTINEL = (
    object()
)  # sentinel for distinguishing absent key from explicit None (WR-01)


def validate_zone_assignment(config: dict) -> None:
    """Raise ValueError if zone assignment invariants are violated (ZONE-04).

    Checks:
    1. Every zone_id on a room entry references an existing zone in config["zones"].
    2. Explicit zone_id: null is rejected — sparse model prohibits it (D-06/WR-01).

    Returns None silently when configuration is valid OR when every room lacks a
    zone_id key (Default Zone membership per D-06).

    Tolerates absent 'zones' and 'rooms' keys by treating them as empty dicts.

    Called by async_save() before persisting, and by ConfigManager to refuse
    an inconsistent change.

    Note: ZONE-04 ("a room belongs to at most one zone") is structurally guaranteed
    by the rooms dict being keyed by area_id — each room appears exactly once.
    No seen_zone_ids check is needed; multiple rooms may share the same zone_id.
    """
    zones = config.get("zones", {})
    for area_id, room_cfg in config.get("rooms", {}).items():
        zone_id = room_cfg.get("zone_id", _SENTINEL)
        if zone_id is _SENTINEL:
            continue  # D-06: absent zone_id = Default Zone member — valid
        if zone_id is None:
            raise ValueError(
                f"Room '{area_id}' has zone_id: null"
                " — sparse model prohibits explicit null (D-06)"
            )
        if zone_id not in zones:
            raise ValueError(
                f"Room '{area_id}' references unknown zone_id '{zone_id}'"
            )


class ClimateManagerStore:
    """Manages persistence of the Climate Manager configuration.

    Wraps homeassistant.helpers.storage.Store.
    - async_load(): Returns DEFAULT_CONFIG merged with any stored sparse data.
      Fresh install (no stored data) returns a deep copy of DEFAULT_CONFIG.
    - async_save(config): Persists config via the Store helper.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the store wrapper."""
        self._store = Store(
            hass,
            version=STORAGE_VERSION,
            key=STORAGE_KEY,
            # Flushed to disk before replacing the file: a power cut leaves
            # the old configuration or the new one, never an empty file.
            atomic_writes=True,
        )

    async def async_load(self) -> dict:
        """Load and return the merged configuration.

        Merges stored sparse data over a deep copy of DEFAULT_CONFIG so that:
        - Fresh installs get full defaults (no mutation risk).
        - Stored overrides win at the top level (sparse storage model — D-11).
        - Unset top-level keys fall back to defaults automatically.

        Post-merge fill: any day in global_time_program that has an empty period
        list (never configured) receives the default day periods so that the
        time-bar is pre-populated on first use.
        """
        stored = await self._store.async_load()
        if stored is None:
            # Fresh install: return a deep copy so callers cannot mutate DEFAULT_CONFIG
            return copy.deepcopy(DEFAULT_CONFIG)
        # Sparse deep-merge: deep-copy defaults first, then overlay stored values.
        # Only "period_temperatures" uses key-by-key merging because it is the one
        # nested dict where stored data may be a partial sub-dict (missing keys fall
        # back to defaults).  All collection keys ("rooms", "persons", "zones") are
        # replaced wholesale — the stored value IS the full collection, not a diff.
        # This prevents a non-empty DEFAULT_CONFIG["rooms"/"zones"/"persons"] from
        # ever accidentally merging with stored data (CR-02 guard).
        result = copy.deepcopy(DEFAULT_CONFIG)
        for key, value in stored.items():
            if (
                key in ("period_temperatures",)
                and isinstance(value, dict)
                and isinstance(result.get(key), dict)
            ):
                # Only period_temperatures needs key-by-key merge (partial stored sub-dict).
                # rooms, persons, zones are replaced wholesale — the stored value IS the full collection.
                result[key].update(value)
            else:
                result[key] = value

        # Migration: rename person presence modes to current wire values.
        for person_cfg in result.get("persons", {}).values():
            # Pre-D-21: "automatic" → "scheduled"
            if person_cfg.get("mode") == "automatic":
                person_cfg["mode"] = "scheduled"
            # D-21: "present" → "force_present", "absent" → "force_absent"
            elif person_cfg.get("mode") == "present":
                person_cfg["mode"] = "force_present"
            elif person_cfg.get("mode") == "absent":
                person_cfg["mode"] = "force_absent"

        # "Calibration" renamed "sensor alignment": move the stored keys.
        # Only renames when the new key is absent from the stored data
        # (the merged result always has it, from DEFAULT_CONFIG).
        for old_key, new_key in (
            ("calibration_enabled", "alignment_enabled"),
            ("calibration_threshold", "alignment_threshold"),
        ):
            if old_key in result:
                value = result.pop(old_key)
                if new_key not in stored:
                    result[new_key] = value

        # D-02 (Phase 12): rename preheat_lead_minutes →
        # wakeup_advance_minutes.  Only renames when the new key is absent;
        # never overwrites an existing wakeup_advance_minutes value (Pitfall 6:
        # migration runs on post-merge result, not DEFAULT_CONFIG).
        for person_cfg in result.get("persons", {}).values():
            if (
                "preheat_lead_minutes" in person_cfg
                and "wakeup_advance_minutes" not in person_cfg
            ):
                person_cfg["wakeup_advance_minutes"] = person_cfg.pop(
                    "preheat_lead_minutes"
                )
            elif "preheat_lead_minutes" in person_cfg:
                # New key already present — just remove the legacy key
                person_cfg.pop("preheat_lead_minutes")

        # Per-period calendar settings → named calendars the periods refer to.
        for person_id, person_cfg in result.get("persons", {}).items():
            migrate_calendars(person_id, person_cfg)

        # GAP-01 (Phase 12): migrate preheat_enabled from per-room to
        # per-zone scope.  Unconditionally pop the deprecated room key so it
        # never silently re-gates behaviour after upgrade (T-12-13).
        for room_cfg in result.get("rooms", {}).values():
            was_enabled = room_cfg.get("preheat_enabled") is True
            room_cfg.pop("preheat_enabled", None)
            if was_enabled:
                zone_id = room_cfg.get("zone_id")
                if zone_id and zone_id in result.get("zones", {}):
                    # Custom zone — promote flag to the zone entry.
                    result["zones"][zone_id]["preheat_enabled"] = True
                else:
                    # No zone_id or dangling → Default Zone (D-11).
                    result["default_zone"]["preheat_enabled"] = True

        # Phase 14 compat shim (D-02/D-03): promote old flat keys to
        # default_zone sub-dict on every load.
        # Guard: stored (raw) data has global_mode AND no default_zone.
        # Checked against stored (not merged result) so the guard fires
        # correctly even after DEFAULT_CONFIG gained a default_zone key.
        if "global_mode" in stored and "default_zone" not in stored:
            # Day-fill pass on legacy time_program before absorbing it.
            tp = result.get("global_time_program", {})
            for day, periods in tp.items():
                if not periods:
                    tp[day] = copy.deepcopy(_DEFAULT_DAILY_PROGRAM[day])
            # Collect preheat_enabled: GAP-01 migration may have already
            # written to result["default_zone"]["preheat_enabled"] (when
            # DEFAULT_CONFIG merge gave result a default_zone sub-dict before
            # this shim runs). Prefer that value over the flat key.
            preheat_from_gap01 = (
                result.get("default_zone", {}).get("preheat_enabled") is True
            )
            preheat_enabled = preheat_from_gap01 or bool(
                result.pop("default_zone_preheat_enabled", False)
            )
            result["default_zone"] = {
                "name": result.pop("default_zone_name", "Home"),
                "mode": result.pop("global_mode"),
                "time_program": result.pop(
                    "global_time_program",
                    copy.deepcopy(_DEFAULT_DAILY_PROGRAM),
                ),
                "preheat_enabled": preheat_enabled,
            }
        else:
            # New format: day-fill pass on default_zone["time_program"].
            tp = result.get("default_zone", {}).get("time_program", {})
            for day, periods in tp.items():
                if not periods:
                    tp[day] = copy.deepcopy(_DEFAULT_DAILY_PROGRAM[day])

        # Phase 15 compat shim (D-01/D-03): strip room_mode and time_program
        # from all room records on every load.  Silent — no log emitted (D-02).
        # pop() is safe regardless of storage format: absent key → no-op.
        # Scope: result.get("rooms", {}) — NOT result.values() (Pitfall 2).
        for room_cfg in result.get("rooms", {}).values():
            room_cfg.pop("room_mode", None)
            room_cfg.pop("time_program", None)

        return result

    async def async_save(self, config: dict) -> None:
        """Persist the configuration via the Store helper.

        Validates zone assignment invariants (ZONE-04) before writing.
        Never uses open(), json.load, or json.dump (Pitfall 2).
        """
        validate_zone_assignment(config)
        await self._store.async_save(config)
