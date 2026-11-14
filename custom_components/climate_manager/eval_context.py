# SPDX-License-Identifier: MIT
"""Climate Manager evaluation context — per-cycle shared cache.

EvalContext is created once at the start of every async_evaluate call and
passed down to all domain objects (Zone, Person, Room, TRV). It provides:

- A lazy, deduplicated calendar event cache: calendar_events(entity_id)
  fetches via hass.services.async_call at most once per entity per cycle.
  Subsequent calls for the same entity return the cached list.
- A presence cache: _presence_cache[person_id] stores the result of
  Person.evaluate() so a person shared across multiple zones is evaluated
  exactly once per cycle (D-02).
- Warning-once semantics for calendar fetch failures: per-entity WARNING
  fires once; repeated failures within a cycle are suppressed (T-16-04).
- A failed fetch keeps the events last read the same day (the coordinator
  passes its own _calendar_last_read): a calendar unavailable for a while
  is not a day without events.

Security — T-16-03: entity_id must start with "calendar." before being
used as a hass.services.async_call target (ASVS V5 input validation,
inherited from coordinator._prefetch_calendars).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError, ServiceNotFound
from homeassistant.util import dt as dt_util

from .schedule import _parse_calendar_dt

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


@dataclass
class EvalContext:
    """Per-evaluation-cycle shared cache.

    Required positional fields (must be provided at construction):
        now:                 The evaluation timestamp (dt_util.now() result).
        hass:                The HomeAssistant core object.
        period_temperatures: Mapping from period name to target temperature.

    Optional fields:
        presence_periods:    The dated presence / absence periods
                             (runtime_config["presence_periods"]); they
                             override the presence of the persons they cover.

    Internal cache fields (populated lazily during the cycle):
        _calendar_cache:  entity_id → list of event dicts (filled on demand).
        _presence_cache:  person_id → is_home bool (filled by Person.evaluate).
        _warn_issued:     Set of entity_ids for which a WARNING was already
                          emitted; the coordinator passes its own set so the
                          suppression lasts across cycles until recovery.
        _calendar_last_read: entity_id → (day start, events) of its last
                          successful fetch; the coordinator passes its own
                          dict so it lasts across cycles.
    """

    now: datetime
    hass: "HomeAssistant"
    period_temperatures: dict[str, float]
    presence_periods: list = field(default_factory=list)
    _calendar_cache: dict[str, list] = field(default_factory=dict)
    _presence_cache: dict[str, bool] = field(default_factory=dict)
    _warn_issued: set[str] = field(default_factory=set)
    _calendar_last_read: dict[str, tuple[datetime, list]] = field(
        default_factory=dict
    )

    async def calendar_events(self, entity_id: str) -> list:
        """Return calendar events for entity_id, fetching at most once.

        D-02: If entity_id is already in _calendar_cache, return the cached
        list immediately without issuing a second service call.

        T-16-03: entity_id must start with "calendar." — any other value is
        rejected immediately with an empty list and a WARNING (ASVS V5).

        T-16-04: On any error, returns [] and logs a WARNING once per
        entity per cycle (suppressed on further failures via _warn_issued set).

        Args:
            entity_id: The calendar entity to fetch events for.

        Returns:
            List of event dicts overlapping today's 24-hour window (the
            platform may return more), or [] on error.
        """
        # D-02: return cached result if already fetched this cycle
        if entity_id in self._calendar_cache:
            return self._calendar_cache[entity_id]

        # T-16-03 / ASVS V5: validate entity_id domain before service call
        if not entity_id.startswith("calendar."):
            if entity_id not in self._warn_issued:
                _LOGGER.warning(
                    "calendar_events: entity_id %r does not start with"
                    " 'calendar.' — skipping fetch",
                    entity_id,
                )
                self._warn_issued.add(entity_id)
            self._calendar_cache[entity_id] = []
            return []

        # Compute the 24-hour window starting from start-of-local-day
        start = dt_util.start_of_local_day(self.now)
        end = start + timedelta(hours=24)

        try:
            result = await self.hass.services.async_call(
                "calendar",
                "get_events",
                service_data={
                    "start_date_time": start,
                    "end_date_time": end,
                },
                target={"entity_id": entity_id},
                blocking=True,
                return_response=True,
            )
            # Service response is keyed by entity_id; an unavailable
            # entity is left out of it: no answer, not "no event".
            response = (result or {}).get(entity_id)
            if response is None:
                raise HomeAssistantError("no response (unavailable)")
            events: list = response.get("events", [])
            # Some platforms return every upcoming event whatever the
            # window (pronote: two weeks of lessons). A day_span then ran
            # to the last of them: the children stayed away every evening
            # after school (2026-11-09 to 13).
            events = [e for e in events if _overlaps(e, start, end)]
            self._calendar_cache[entity_id] = events
            self._calendar_last_read[entity_id] = (start, events)
            # D-04: clear warn flag so WARNING re-fires after recovery
            self._warn_issued.discard(entity_id)
        except Exception as err:  # noqa: BLE001
            # Not only HomeAssistantError: a calendar platform's own bug
            # (pronote raised a TypeError, 2026-10-28 01:12–01:26) must not
            # abort the whole evaluation pass.
            # The events last read today still hold: pronote unavailable
            # for 15 min (2026-11-09 12:21) brought the children home, and
            # their rooms to Normal, for that time.
            last = self._calendar_last_read.get(entity_id)
            kept = last is not None and last[0] == start
            self._calendar_cache[entity_id] = last[1] if kept else []
            if (
                isinstance(err, ServiceNotFound)
                and self.hass.state is not CoreState.running
            ):
                # During HA startup the calendar integration may not be set
                # up yet (it loads with the first calendar platform): not a
                # failure worth a warning, the next cycle will fetch.
                _LOGGER.debug(
                    "Calendar entity %s: calendar.get_events not ready yet",
                    entity_id,
                )
                return self._calendar_cache[entity_id]
            # T-16-04: log WARNING once per entity; suppress repeats.
            # Without a read today, the empty list means "no event", so
            # presence follows event_means (absent → present, present →
            # absent).
            if entity_id not in self._warn_issued:
                _LOGGER.warning(
                    "Calendar entity %s unavailable (%s) — %s (further"
                    " failures will be suppressed until recovery)",
                    entity_id,
                    err,
                    "keeps the events read earlier today"
                    if kept
                    else "treated as having no events",
                )
                self._warn_issued.add(entity_id)

        return self._calendar_cache[entity_id]


def _overlaps(event: dict, start: datetime, end: datetime) -> bool:
    """True when the event overlaps [start, end). An event the parser
    cannot read is kept: _parse_events skips it with a warning."""
    try:
        ev_start = _parse_calendar_dt(
            event.get("start", ""), dt_util.start_of_local_day
        )
        ev_end = _parse_calendar_dt(
            event.get("end", ""), dt_util.start_of_local_day
        )
    except ValueError:
        return True
    return ev_start < end and ev_end > start
