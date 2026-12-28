# SPDX-License-Identifier: MIT
"""Climate Manager Room domain class (D-06).

Room is a plain class (no state machine) that owns:
  - Its assigned TRV groups (_trv_groups: list[TRVGroup])
  - Its assigned persons (_assigned_persons: list)
  - Preheat state migrated from coordinator dicts, collapsed to per-room
    scalars: _preheat_active, _preheat_target, _preheat_suppressed,
    _preheat_in_progress
  - A reference to its owning Zone (_zone) so compute_preheat can read
    zone.preheat_enabled

Public methods:
  apply_setpoint(period, temp, ctx) — push temp to all TRVGroups
  compute_preheat(ctx)              — per-room preheat pass (D-09)
"""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_PREHEAT_MAX_LEAD_MINUTES,
    DEFAULT_TRV_MAX_TEMP,
    MODE_OFF,
    MODE_TIME_PROGRAM,
    MODE_TIME_PROGRAM_PRESENCES,
    PERIOD_FROST_PROTECTION,
    PERIOD_PREHEAT,
    PREHEAT_ANTICIPATION_DEFAULT_MINUTES,
    PREHEAT_BOOST_MAX,
    PREHEAT_CONVERGENCE_THRESHOLD,
    PREHEAT_LEAD_MARGIN,
    PREHEAT_RETURN_LEAD_MARGIN,
    PREHEAT_RETURN_MAX_LEAD_MINUTES,
    PREHEAT_OVERSHOOT_WINDOW_MINUTES,
    PRESENCE_ABSENT,
    PRESENCE_HA,
    PRESENCE_PRESENT,
)
from .preheat import (
    add_reading,
    add_sample,
    compute_lead,
    heating_slope,
    learned_anticipation,
    learned_rate,
    learning_rate,
    make_sample,
    measure_cap,
    record_flow,
    room_entry,
    run_conditions,
    run_from_json,
    run_to_json,
    start_conditions,
    tune_anticipation,
)
from .schedule import (
    compute_occupied_temp,
    evaluate_schedule,
    absence_setback,
    has_presence_periods,
    household_absence_at,
    next_arrival as person_next_arrival,
    next_increase_with_absences,
    next_setpoint_increase_at,
    period_bounds,
    presence_override,
)
from .trv import is_trv_entity
from .vendors import BoilerReadings, boiler_readings

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .eval_context import EvalContext

_LOGGER = logging.getLogger(__name__)


def resolve_room_sensor(
    hass: HomeAssistant, area_id: str, config: dict
) -> str | None:
    """Return the temperature sensor entity_id of a room.

    Resolution order:
      1. area_reg.temperature_entity_id (HA 2026.5+ area registry)
      2. room_auto_sensors (discovered from device registry)
      3. rooms_config explicit override (test + manual config)
    """
    from homeassistant.helpers import area_registry as ar  # noqa: PLC0415

    area = ar.async_get(hass).async_get_area(area_id)
    data = getattr(hass, "_climate_manager_data", None)
    return (
        getattr(area, "temperature_entity_id", None)
        or (
            data.room_auto_sensors.get(area_id, {}).get("temperature")
            if data is not None
            else None
        )
        or config.get("rooms", {}).get(area_id, {}).get("temperature_sensor")
    )


class Room:
    """Room domain class — plain class owning TRV groups and preheat state.

    One Room instance is created per HA area that the coordinator manages.
    The coordinator populates _trv_groups and _zone at setup time.

    Design decisions:
    - D-06: preheat/alignment state is per-room (not coordinator dicts)
    - D-07: TRVGroup assembly happens at coordinator init
    - D-09: apply_setpoint delegates to every TRVGroup via asyncio.gather
    - T-16-09: inertia-model corruption guard (exclude samples that never
      reached target) preserved verbatim from _async_preheat_room (PREHEAT-03)
    - T-16-10: no unguarded service calls added here; TRV methods are already
      exception-safe (plan 16-03)
    """

    def __init__(
        self,
        area_id: str,
        hass: "HomeAssistant | None" = None,
    ) -> None:
        """Initialise the Room.

        Args:
            area_id: The HA area_id this room represents.
            hass:    The HomeAssistant instance (optional at test time).
        """
        self.area_id: str = area_id
        self._hass: "HomeAssistant | None" = hass

        # TRV groups populated at coordinator init (D-07).
        self._trv_groups: list = []
        # The room's configured climate entities (a cloud entity before its
        # Matter valves are resolved), boiler excluded. Set at coordinator
        # init; read for the valves' heating demand (boiler.py).
        self.climate_entity_ids: list[str] = []

        # Persons assigned to this room (list of person config dicts or ids).
        self.assigned_persons: list = []

        # Reference to the owning Zone (set at coordinator init so
        # compute_preheat can read zone.preheat_enabled without re-reading
        # the config dict — per 16-PATTERNS preheat zone-enabled lookup).
        self._zone: object | None = None

        # Effective period last applied to this room (status display). In
        # presence mode each room resolves its own period, so the zone-level
        # _current_period is not accurate per-room — track it here instead.
        self._last_period: str | None = None

        # ---------------------------------------------------------------
        # Preheat state — migrated from coordinator dicts (D-06)
        # Original coordinator __init__ lines 155-159; keys collapsed to
        # per-room scalars.
        # ---------------------------------------------------------------
        self._preheat_active: bool = False
        self._preheat_target: float | None = None
        self._preheat_suppressed: bool = False
        # Running pre-heat, or empty dict (layout in preheat.py "run"):
        # {start_time, start_temp, target_temp, until, converged, measuring}.
        # Before `until` (and not measuring) apply_setpoint holds
        # target_temp when warmer than the scheduled setpoint. Persisted in
        # the pre-heat Store so it survives a restart.
        self._preheat_in_progress: dict = {}
        # Lead (minutes) computed at the last pre-heat pass, for status.
        self._preheat_lead: float | None = None
        # °C added to the setpoint pushed to the TRVs (None when no boost).
        self._preheat_boost_applied: float | None = None
        # Last setpoint actually applied (zone or pre-heat). A measuring run
        # ends when the zone setpoint drops below its target.
        self._last_setpoint: float | None = None
        # Last setpoint the zone asked for, before any pre-heat override:
        # no pre-heat toward a target the room already gets.
        self._scheduled_setpoint: float | None = None

        # ---------------------------------------------------------------
        # Frost-lock flag — set at zone evaluation time (coordinator
        # _frost_locked_rooms snapshot migrated to per-room bool).
        # ---------------------------------------------------------------
        self._frost_locked: bool = False

    @property
    def current_period(self) -> str | None:
        """Effective period last applied (None before first evaluation)."""
        return self._last_period

    # -------------------------------------------------------------------
    # Core delegation
    # -------------------------------------------------------------------

    async def apply_setpoint(
        self, period: str, temp: float, ctx: "EvalContext"
    ) -> None:
        """Push temp to all TRV groups in this room.

        D-09 apply_setpoint → TRVGroup delegation.
        Uses asyncio.gather for concurrent pushes (16-PATTERNS asyncio.gather
        pattern).  Zero groups is a no-op.

        While a pre-heat runs (until the occupied time it anticipates), its
        target overrides a lower scheduled setpoint and the room reports the
        "preheat" period — the zone evaluation never undoes a pre-heat.
        Until the room reaches the target, the TRVs get a boosted setpoint
        (see _preheat_boost); _last_setpoint keeps the unboosted one.
        """
        if period != PERIOD_PREHEAT:
            self._scheduled_setpoint = temp
        ip = self._preheat_in_progress
        if (
            ip
            and not ip["measuring"]
            and ctx.now < ip["until"]
            and ip["target_temp"] > temp
        ):
            period, temp = PERIOD_PREHEAT, ip["target_temp"]
        # Record the effective period for status display before any early
        # return so even TRV-less rooms surface the correct badge.
        self._last_period = period
        self._last_setpoint = temp
        boost = self._preheat_boost(temp)
        self._preheat_boost_applied = boost or None
        if boost and ip:
            # Only a boosted run tunes the anticipation.
            ip["boosted"] = True
        if not self._trv_groups:
            return
        await asyncio.gather(
            *(
                group.push(temp + boost, period, ctx)
                for group in self._trv_groups
            )
        )

    @property
    def preheat_boosting(self) -> bool:
        """True while a pre-heat runs and its boost is not released."""
        ip = self._preheat_in_progress
        return bool(ip) and not ip.get("released") and not ip["converged"]

    def _preheat_boost(self, base: float) -> float:
        """°C added to base for the TRVs while a pre-heat runs.

        The valve is kept wide open: the full boost allowed, capped at
        PREHEAT_BOOST_MAX and at the TRVs' max_temp, rounded down to
        0.5 °C so TRVs with coarse steps report back what was pushed. A TRV
        next to the radiator reads high while heating and would throttle
        before the room is warm. Zero once the boost is released (see
        _release_due), when base is below the pre-heat target, or without
        a room temperature.
        """
        if self._hass is None or not self.preheat_boosting:
            return 0.0
        if (
            base
            < self._preheat_in_progress["target_temp"]
            - PREHEAT_CONVERGENCE_THRESHOLD
        ):
            return 0.0
        if self._room_temperature(self._runtime_config()) is None:
            return 0.0
        cap = min(PREHEAT_BOOST_MAX, self._trv_max_temp() - base)
        if cap <= 0:
            return 0.0
        return max(0.0, math.floor((base + cap) * 2) / 2 - base)

    @property
    def has_available_trv(self) -> bool:
        """True when at least one of the room's TRVs is available."""
        if self._hass is None:
            return False
        for group in self._trv_groups:
            for trv in getattr(group, "_trvs", []):
                state = self._hass.states.get(trv.entity_id)
                if state is not None and state.state not in (
                    STATE_UNAVAILABLE,
                    STATE_UNKNOWN,
                ):
                    return True
        return False

    @property
    def current_setpoint(self) -> float | None:
        """Setpoint last applied, unboosted (None before evaluation)."""
        return self._last_setpoint

    def room_temperature(self) -> float | None:
        """Current room temperature (room sensor first, else a TRV)."""
        if self._hass is None:
            return None
        return self._room_temperature(self._runtime_config())

    @property
    def valve_entity_ids(self) -> list[str]:
        """Configured climate entities and TRV push targets, deduplicated."""
        ids = list(self.climate_entity_ids)
        for group in self._trv_groups:
            for trv in getattr(group, "_trvs", []):
                if trv.entity_id not in ids:
                    ids.append(trv.entity_id)
        return ids

    def _runtime_config(self) -> dict:
        """The integration's runtime config ({} without coordinator data)."""
        return getattr(
            getattr(self._hass, "_climate_manager_data", None),
            "runtime_config",
            {},
        )

    def preheat_return_period(self) -> str | None:
        """Id of the absence whose return the held pre-heat is for."""
        ip = self._preheat_in_progress
        if not ip or not self._preheat_active:
            return None
        return ip.get("return_period")

    def anticipation(self) -> float:
        """Learned anticipation of the room, minutes (default until tuned).

        Always the default in a room read on its TRV: never tuned there
        (see _watch_overshoot), a value tuned before is ignored (kitchen
        at 20 min, 2026-10-26: released at its start, never boosted, 16
        min late).
        """
        entry = self._preheat_store_entry()
        if entry is None or self._reads_on_trv():
            return float(PREHEAT_ANTICIPATION_DEFAULT_MINUTES)
        return learned_anticipation(entry)

    def _release_due(self, temp: float) -> tuple[bool, float | None]:
        """(release the boost now, heating speed in °C/min or None).

        Released once the time left to the target, at the current heating
        speed, is within the anticipation: the radiator's residual heat
        covers the rest. The speed is the room's slope over the last
        readings, else 1 / learned rate (radiator still warming up, or the
        run just started). Without either, released within the
        convergence threshold of the target.
        """
        ip = self._preheat_in_progress
        left = ip["target_temp"] - temp
        slope = heating_slope(ip)
        if slope is None:
            rate = self.learned_rate()
            slope = 1 / rate if rate else None
        if left <= 0:
            return True, slope
        if slope is None:
            return left <= PREHEAT_CONVERGENCE_THRESHOLD, None
        return left / slope <= self.anticipation(), slope

    async def _release(
        self, now: datetime, temp: float, ctx: "EvalContext"
    ) -> None:
        """Release the boost when due; the caller persists the run."""
        ip = self._preheat_in_progress
        due, slope = self._release_due(temp)
        if not due:
            return
        ip["released"] = True
        left = ip["target_temp"] - temp
        _LOGGER.info(
            "preheat | room=%s released left=%s slope=%s",
            self.area_id,
            f"{max(left, 0) / slope:.0f}min" if slope else "n/a",
            f"{slope:.3f}°C/min" if slope else "n/a",
        )
        self._watch_overshoot(now, temp)
        await self._drop_boost(ctx)

    def _watch_overshoot(self, now: datetime, room_temp: float | None) -> None:
        """Start watching the overshoot of a boosted run whose boost ends.

        Not in a room read on a TRV: the reading peaks with the radiator,
        not with the room (WC +1.0 °C after a 9 min boost, kitchen 20.3
        then 19.4 an hour later, 2026-10-25). The caller persists the
        store.
        """
        ip = self._preheat_in_progress
        entry = self._preheat_store_entry()
        if entry is None or not ip.get("boosted") or self._reads_on_trv():
            return
        entry["observe"] = {
            "target_temp": ip["target_temp"],
            "until": (
                now + timedelta(minutes=PREHEAT_OVERSHOOT_WINDOW_MINUTES)
            ).isoformat(),
            "peak": room_temp,
        }

    def _reads_on_trv(self) -> bool:
        """True when the room temperature comes from one of its TRVs.

        No room sensor, or one on a TRV's device (the valve's own sensor
        set as the area's temperature): it reads next to the radiator.
        """
        from homeassistant.helpers import (  # noqa: PLC0415
            entity_registry as er,
        )

        if self._hass is None:
            return False
        sensor_id = self._resolve_room_sensor(self._runtime_config())
        if not sensor_id:
            return True
        registry = er.async_get(self._hass)
        sensor = registry.async_get(sensor_id)
        if sensor is None or sensor.device_id is None:
            return False
        for group in self._trv_groups:
            for trv in getattr(group, "_trvs", []):
                entry = registry.async_get(trv.entity_id)
                if entry is not None and entry.device_id == sensor.device_id:
                    return True
        return False

    def _tune_anticipation(self, overshoot: float) -> None:
        """Move the learned anticipation after one boosted run.

        The caller persists the store.
        """
        entry = self._preheat_store_entry()
        if entry is None:
            return
        old = learned_anticipation(entry)
        new = tune_anticipation(old, overshoot)
        entry["anticipation"] = new
        _LOGGER.log(
            logging.INFO if new != old else logging.DEBUG,
            "preheat | room=%s anticipation=%.0f→%.0fmin overshoot=%+.1f°C",
            self.area_id,
            old,
            new,
            overshoot,
        )

    async def _observe_overshoot(
        self, now: datetime, room_temp: float | None
    ) -> None:
        """Follow the peak after a boost release; tune when the window ends.

        A warmer setpoint during the window (next period) makes the rise
        legitimate: the watch is dropped without tuning.
        """
        entry = self._preheat_store_entry()
        observe = entry.get("observe") if entry is not None else None
        if not observe:
            return
        target = observe["target_temp"]
        if (
            self._last_setpoint is not None
            and self._last_setpoint > target + PREHEAT_CONVERGENCE_THRESHOLD
        ):
            entry["observe"] = None
            await self._save_preheat()
            return
        changed = False
        if room_temp is not None and (
            observe["peak"] is None or room_temp > observe["peak"]
        ):
            observe["peak"] = room_temp
            changed = True
        until = dt_util.parse_datetime(observe["until"])
        if until is None or now >= until:
            peak = observe["peak"]
            if peak is not None:
                self._tune_anticipation(round(peak - target, 2))
            entry["observe"] = None
            changed = True
        if changed:
            await self._save_preheat()

    def _trv_max_temp(self) -> float:
        """Lowest max_temp among this room's TRVs (default 30 °C)."""
        max_temps: list[float] = []
        for group in self._trv_groups:
            for trv in getattr(group, "_trvs", []):
                state = self._hass.states.get(trv.entity_id)
                raw = state.attributes.get("max_temp") if state else None
                try:
                    max_temps.append(float(raw))
                except (ValueError, TypeError):
                    continue
        return min(max_temps, default=DEFAULT_TRV_MAX_TEMP)

    async def apply_off(self, frost_temp: float, ctx: "EvalContext") -> None:
        """Push MODE_OFF to all TRV groups: off for off-capable, frost for others."""
        self._last_period = PERIOD_FROST_PROTECTION
        self._last_setpoint = frost_temp
        self._scheduled_setpoint = frost_temp
        if not self._trv_groups:
            return
        await asyncio.gather(
            *(group.push_off(frost_temp, ctx) for group in self._trv_groups)
        )

    # -------------------------------------------------------------------
    # Preheat pass (migrated from coordinator._async_preheat_room)
    # -------------------------------------------------------------------

    def _preheat_store_entry(self) -> dict | None:
        """This room's persisted pre-heat entry (samples + run), or None."""
        data = getattr(self._hass, "_climate_manager_data", None)
        preheat_data = getattr(data, "preheat_data", None)
        if not isinstance(preheat_data, dict):
            return None
        return room_entry(preheat_data, self.area_id)

    async def _save_preheat(self, sample: dict | None = None) -> None:
        """Persist the running pre-heat (and a new sample, if any)."""
        entry = self._preheat_store_entry()
        if entry is None:
            return
        if sample is not None:
            add_sample(entry, sample)
        entry["run"] = run_to_json(self._preheat_in_progress)
        data = getattr(self._hass, "_climate_manager_data", None)
        store = getattr(data, "preheat_store", None)
        if store is not None:
            await store.async_save(data.preheat_data)

    def restore_preheat_run(self) -> None:
        """Resume a pre-heat persisted before a restart."""
        entry = self._preheat_store_entry()
        if entry is None:
            return
        self._preheat_in_progress = run_from_json(entry.get("run"))
        ip = self._preheat_in_progress
        if ip and not ip["measuring"]:
            self._preheat_active = True
            self._preheat_target = ip["target_temp"]

    def learned_rate(self) -> float | None:
        """Learned heating rate (min/°C), or None while learning."""
        entry = self._preheat_store_entry()
        return learned_rate(entry["samples"]) if entry is not None else None

    def preheat_sample_count(self) -> int:
        """Number of stored pre-heat samples for this room."""
        entry = self._preheat_store_entry()
        return len(entry["samples"]) if entry is not None else 0

    async def _end_preheat(self, sample: dict | None = None) -> None:
        """End the running pre-heat, persisting the outcome."""
        had_run = bool(self._preheat_in_progress)
        self._clear_preheat()
        if had_run or sample is not None:
            await self._save_preheat(sample)

    def _clear_preheat(self) -> None:
        """Stop any pre-heat; the next zone push restores the schedule."""
        self._preheat_active = False
        self._preheat_target = None
        self._preheat_in_progress = {}

    def carry_preheat_state(self, old: "Room") -> None:
        """Copy pre-heat state from the Room it replaces on a rebuild."""
        self._preheat_active = old._preheat_active
        self._preheat_target = old._preheat_target
        self._preheat_suppressed = old._preheat_suppressed
        self._preheat_in_progress = old._preheat_in_progress
        self._preheat_lead = old._preheat_lead
        self._preheat_boost_applied = old._preheat_boost_applied
        self._last_period = old._last_period
        self._last_setpoint = old._last_setpoint
        self._scheduled_setpoint = old._scheduled_setpoint

    def _room_temperature(self, config: dict) -> float | None:
        """Current room temperature: room sensor first, else the first TRV.

        The room sensor is the same reference alignment aims for; a TRV
        reads the radiator's surroundings and reaches the target early.
        """
        candidates: list[tuple[str, str | None]] = []
        sensor_id = self._resolve_room_sensor(config)
        if sensor_id:
            candidates.append((sensor_id, None))
        trv_id = next(
            (
                trv.entity_id
                for group in self._trv_groups
                for trv in getattr(group, "_trvs", [])
                if is_trv_entity(self._hass, trv.entity_id)
            ),
            None,
        )
        if trv_id:
            candidates.append((trv_id, "current_temperature"))
        for entity_id, attribute in candidates:
            state = self._hass.states.get(entity_id)
            if state is None or state.state in ("unavailable", "unknown"):
                continue
            raw = (
                state.state
                if attribute is None
                else state.attributes.get(attribute)
            )
            try:
                return float(raw)
            except (ValueError, TypeError):
                continue
        return None

    async def compute_preheat(self, ctx: "EvalContext") -> None:
        """Pre-heat logic for this room (runs after the zone pushes).

        Lifecycle of a run (_preheat_in_progress, persisted):
        1. TRIGGER: inside the lead window before the next occupied time
           (scheduled person arrival, else the next zone setpoint
           increase). Lead = learned rate (min/°C) × gap to the upcoming
           setpoint × (1 + margin), bounded [min lead, max lead]; max lead
           while learning. Pushes the upcoming setpoint at once. For the
           return from a household absence, the max lead is the setting
           preheat_return_max_lead_minutes (not the room's), the learning
           lead is that cap and the margin PREHEAT_RETURN_LEAD_MARGIN; from Frost protection,
           the run records no sample.
        2. HOLD: until the occupied time, apply_setpoint keeps the upcoming
           setpoint, so the zone schedule never undoes the pre-heat. The
           TRVs get it boosted, valve wide open (_preheat_boost).
        2b. RELEASE: once the time left to the target at the current
           heating speed is within the learned anticipation, the boost is
           dropped; the overshoot over the next hour tunes the
           anticipation.
        3. CONVERGENCE (room sensor within threshold of the target): one
           rate sample; the setpoint is still held until the occupied time.
        4. MEASURING: not converged at the occupied time — the zone
           setpoint takes over and the run keeps timing until the target is
           reached (real duration, may exceed the lead → the lead grows).
           Ends censored (elapsed time as a lower bound) when the zone
           setpoint drops below the target or after 2 × max lead.
        5. CANCEL: pre-heat disabled, zone off, presence suppressed, or the
           occupied time no longer within max lead — no sample.
        """
        if self._hass is None or ctx is None:
            return

        zone_mode: str = (
            getattr(self._zone, "mode", MODE_TIME_PROGRAM)
            if self._zone is not None
            else MODE_TIME_PROGRAM
        )
        preheat_enabled = (
            getattr(self._zone, "preheat_enabled", False)
            if self._zone is not None
            else False
        )

        if not preheat_enabled or zone_mode == MODE_OFF:
            entry = self._preheat_store_entry()
            if entry is not None and entry.get("observe"):
                entry["observe"] = None
                await self._save_preheat()
            await self._end_preheat()
            self._preheat_suppressed = False
            self._preheat_lead = None
            return

        # Room config for max lead; read from coordinator data via hass
        # (fallback to default when not available).
        config = getattr(
            getattr(self._hass, "_climate_manager_data", None),
            "runtime_config",
            {},
        )
        room_config = (config.get("rooms") or {}).get(self.area_id, {})
        preheat_max_lead = room_config.get(
            "preheat_max_lead_minutes", DEFAULT_PREHEAT_MAX_LEAD_MINUTES
        )

        now = ctx.now
        current_temp = self._room_temperature(config)
        await self._observe_overshoot(now, current_temp)

        # ----------------------------------------------------------------
        # Running pre-heat: release, convergence, measuring, hold, cancel
        # ----------------------------------------------------------------
        ip = self._preheat_in_progress
        if ip:
            record_flow(ip, self._boiler_readings(config).flow_temp)
            if current_temp is not None and self.preheat_boosting:
                add_reading(ip, now, current_temp)
                await self._release(now, current_temp, ctx)
                if ip.get("released"):
                    await self._save_preheat()
            reached = (
                current_temp is not None
                and current_temp
                >= ip["target_temp"] - PREHEAT_CONVERGENCE_THRESHOLD
            )
            if reached and not ip["converged"]:
                if not ip.get("released"):
                    # Too slow a rise for the release: the boost ends
                    # here, its overshoot tunes the anticipation too.
                    self._watch_overshoot(now, current_temp)
                ip["converged"] = True
                sample = self._run_sample(ip, now, False, "reached")
                if ip["measuring"]:
                    await self._end_preheat(sample)
                    return
                await self._save_preheat(sample)

            if ip["measuring"]:
                setpoint_dropped = (
                    self._last_setpoint is not None
                    and self._last_setpoint
                    < ip["target_temp"] - PREHEAT_CONVERGENCE_THRESHOLD
                )
                cap = ip.get("max_lead", preheat_max_lead)
                if setpoint_dropped or (
                    now - ip["start_time"] > measure_cap(cap)
                ):
                    sample = self._run_sample(
                        ip, now, True, "not reached, censored"
                    )
                    await self._end_preheat(sample)
                return

            if now >= ip["until"]:
                if ip["converged"]:
                    await self._end_preheat()
                else:
                    # Occupied time reached first: keep timing (no hold).
                    ip["measuring"] = True
                    self._preheat_active = False
                    self._preheat_target = None
                    await self._save_preheat()
                    return
                # fall through: maybe a later occupancy is already due

        # ----------------------------------------------------------------
        # Next occupied time: in a presence zone nobody assigned is home,
        # the earliest arrival (schedule, or the return of a dated
        # absence); else (someone home, a plain time program, or no
        # arrival) the next zone setpoint increase, which a household
        # absence holds back until its return.
        # ----------------------------------------------------------------
        persons_config: dict = config.get("persons", {})
        assigned = {
            person_id: pc
            for person_id, pc in persons_config.items()
            if self.area_id in pc.get("room_ids", [])
        }
        unpredictable = {PRESENCE_HA, PRESENCE_PRESENT, PRESENCE_ABSENT}
        periods = getattr(ctx, "presence_periods", None)
        if not isinstance(periods, list):
            periods = []

        calendar_cache = getattr(ctx, "_calendar_cache", {})
        start_of_local_day = __import__(
            "homeassistant.util.dt",
            fromlist=["start_of_local_day"],
        ).start_of_local_day

        someone_home = False
        for person in self.assigned_persons:
            if await person.evaluate(ctx):
                someone_home = True
        watch_arrivals = (
            zone_mode == MODE_TIME_PROGRAM_PRESENCES and not someone_home
        )

        next_arrival: datetime | None = None
        for person_id, pc in assigned.items() if watch_arrivals else []:
            candidate = person_next_arrival(
                person_id, pc, periods, now, calendar_cache, start_of_local_day
            )
            if candidate is not None:
                if next_arrival is None or candidate < next_arrival:
                    next_arrival = candidate

        time_program: dict = (
            getattr(self._zone, "time_program", {})
            if self._zone is not None
            else {}
        )
        period_temperatures: dict[str, float] = config.get(
            "period_temperatures", {}
        )

        household_away = presence_override(periods, now) is False
        if next_arrival is not None:
            next_occupied: datetime | None = next_arrival
        elif zone_mode == MODE_TIME_PROGRAM:
            next_occupied = next_increase_with_absences(
                time_program, period_temperatures, periods, now
            )
        else:
            next_occupied = next_setpoint_increase_at(
                time_program, period_temperatures, now
            )

        # Returning from a household absence: a bigger rise, slower per °C,
        # so a longer max lead (also the lead while learning) and a wider
        # margin; from Frost protection, no rate sample either.
        absence = household_absence_at(periods, now)
        absence_return = (
            next_occupied is not None
            and absence is not None
            and next_occupied >= period_bounds(absence, now.tzinfo)[1]
        )
        frost_return = (
            absence_return
            and absence_setback(absence) == PERIOD_FROST_PROTECTION
        )
        max_lead = (
            config.get(
                "preheat_return_max_lead_minutes",
                PREHEAT_RETURN_MAX_LEAD_MINUTES,
            )
            if absence_return
            else preheat_max_lead
        )

        # A dated period makes any mode's arrival predictable.
        presence_suppressed = (
            zone_mode == MODE_TIME_PROGRAM_PRESENCES
            and bool(assigned)
            and all(
                pc.get("mode") in unpredictable
                and not has_presence_periods(periods, now, person_id)
                for person_id, pc in assigned.items()
            )
        )
        # Pre-heat impossible because nobody's presence can be scheduled;
        # merely having no upcoming increase is not reported as such.
        self._preheat_suppressed = presence_suppressed

        ip = self._preheat_in_progress
        if ip:
            if (
                next_occupied is None
                or presence_suppressed
                or self._frost_locked
                or next_occupied - now
                > timedelta(minutes=ip.get("max_lead", max_lead))
                or self._scheduled_reaches(ip["target_temp"])
            ):
                # The pre-heat lost its reason: cancel, no sample.
                await self._end_preheat()
            else:
                # HOLD — follow a moved occupied time (edited schedule).
                if ip["until"] != next_occupied:
                    ip["until"] = next_occupied
                    await self._save_preheat()
                self._preheat_active = True
                self._preheat_target = ip["target_temp"]
                return

        # ----------------------------------------------------------------
        # TRIGGER (D-08, T-12-03)
        # ----------------------------------------------------------------
        # No available TRV (none assigned, or all offline): nothing can heat.
        if (
            next_occupied is None
            or presence_suppressed
            or self._frost_locked
            or not self.has_available_trv
        ):
            self._preheat_active = False
            self._preheat_lead = None
            return

        # Determine the upcoming setpoint: an arrival gets what the zone
        # gives a present person then (a Reduced gap between two Normal
        # periods is filled), else the program's period.
        if next_arrival is not None:
            upcoming_setpoint, _ = compute_occupied_temp(
                time_program, next_occupied, True, period_temperatures
            )
        else:
            upcoming_setpoint = period_temperatures.get(
                evaluate_schedule(time_program, next_occupied)
            )
        if upcoming_setpoint is None:
            self._preheat_active = False
            self._preheat_lead = None
            return

        rate = self.learned_rate()
        delta = (
            upcoming_setpoint - current_temp
            if current_temp is not None
            else None
        )
        entry = self._preheat_store_entry()
        slowest = learning_rate(entry["samples"]) if entry else None
        if absence_return and rate is None:
            # Learning: start early rather than late for such a rise.
            lead = float(max_lead)
        else:
            margin = (
                PREHEAT_RETURN_LEAD_MARGIN
                if absence_return
                else PREHEAT_LEAD_MARGIN
            )
            lead = compute_lead(rate, delta, max_lead, slowest, margin)
        self._preheat_lead = lead

        trigger_start = next_occupied - timedelta(minutes=lead)
        if not (trigger_start <= now < next_occupied):
            self._preheat_active = False
            return

        # Guard: in TIME_PROGRAM mode, skip if current period already warm
        # (a household absence holds Reduced instead).
        if zone_mode == MODE_TIME_PROGRAM and not household_away:
            current_period = evaluate_schedule(time_program, now)
            current_period_temp = period_temperatures.get(current_period)
            if (
                current_period_temp is not None
                and current_period_temp >= upcoming_setpoint
            ):
                self._preheat_active = False
                return

        # Guard: the room already gets that setpoint (someone home in a
        # presence zone: the zone pushes its occupied period now).
        if self._scheduled_reaches(upcoming_setpoint):
            self._preheat_active = False
            return

        # Guard: room already warm.
        if (
            current_temp is not None
            and current_temp
            >= upcoming_setpoint - PREHEAT_CONVERGENCE_THRESHOLD
        ):
            self._preheat_active = False
            return

        # Start the run, then push now (the zone already pushed its
        # scheduled setpoint this tick); later ticks hold it via
        # apply_setpoint.
        self._preheat_in_progress = {
            "start_time": now,
            "start_temp": current_temp,
            "target_temp": upcoming_setpoint,
            "until": next_occupied,
            "converged": False,
            "measuring": False,
            "boosted": False,
            "released": False,
            "readings": [],
            "max_lead": max_lead,
            "return_period": absence["id"] if absence_return else None,
            "frost_return": frost_return,
            **start_conditions(self._boiler_readings(config)),
        }
        if current_temp is not None:
            # Within the anticipation already: no boost at all.
            add_reading(self._preheat_in_progress, now, current_temp)
            await self._release(now, current_temp, ctx)
        self._preheat_active = True
        self._preheat_target = upcoming_setpoint
        _LOGGER.info(
            "preheat | room=%s target=%s°C until=%s lead=%smin rate=%s"
            " anticipation=%.0fmin",
            self.area_id,
            upcoming_setpoint,
            next_occupied.strftime("%H:%M"),
            round(lead),
            f"{rate}min/°C" if rate is not None else "learning",
            self.anticipation(),
        )
        await self._save_preheat()
        await self.apply_setpoint(PERIOD_PREHEAT, upcoming_setpoint, ctx)

    def _scheduled_reaches(self, target: float) -> bool:
        """True when the zone already asks for target (or warmer)."""
        return (
            self._scheduled_setpoint is not None
            and self._scheduled_setpoint >= target
        )

    async def _drop_boost(self, ctx: "EvalContext") -> None:
        """Re-push the unboosted setpoint once the boost is released."""
        if self._preheat_boost_applied and self._last_setpoint is not None:
            await self.apply_setpoint(
                self._last_period or PERIOD_PREHEAT, self._last_setpoint, ctx
            )

    def _run_sample(
        self, ip: dict, now: datetime, censored: bool, outcome: str
    ) -> dict | None:
        """The finished run's rate sample (logged), if it teaches one.

        A return from Frost protection gives none: its ~15 °C rise from
        cold walls does not represent the small rises the rate is learned
        from.
        """
        if ip.get("frost_return"):
            _LOGGER.info(
                "preheat | room=%s %s (return from Frost protection,"
                " no sample)",
                self.area_id,
                outcome,
            )
            return None
        sample = make_sample(
            ip["start_time"],
            now,
            ip["start_temp"],
            ip["target_temp"],
            censored=censored,
            conditions=run_conditions(ip),
        )
        self._log_sample(sample, outcome)
        return sample

    def _log_sample(self, sample: dict | None, outcome: str) -> None:
        """INFO log for a finished measurement (sample may be None)."""
        if sample is None:
            _LOGGER.info(
                "preheat | room=%s %s (gap too small, no sample)",
                self.area_id,
                outcome,
            )
            return
        conditions = "".join(
            f" {label}={sample[key]}°C"
            for key, label in (
                ("outdoor_temp", "outdoor"),
                ("flow_temp", "flow"),
            )
            if key in sample
        )
        _LOGGER.info(
            "preheat | room=%s %s after %smin (%s min/°C)%s",
            self.area_id,
            outcome,
            sample["duration_minutes"],
            sample["rate"],
            conditions,
        )

    def _boiler_readings(self, config: dict) -> BoilerReadings:
        """Heating conditions of the configured boiler."""
        return boiler_readings(self._hass, config.get("boiler"))

    def _resolve_room_sensor(self, config: dict) -> str | None:
        """Return the temperature sensor entity_id for this room."""
        return resolve_room_sensor(self._hass, self.area_id, config)
