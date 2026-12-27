# SPDX-License-Identifier: MIT
"""A person's calendars: named settings that periods refer to by id.

persons[person_id]["calendars"] maps an id to
{name, entity_id, event_means, gap_handling?, gap_threshold_minutes?}.
A timetable period {"state": "calendar"} and the person-level Calendar
mode name one with "calendar_id". A calendar nothing names is removed.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

SCHEDULE_KEYS = ("schedule", "schedule_even", "schedule_odd")
_EVENT_MEANS = ("absent", "present")
_GAP_HANDLING = ("exact", "day_span", "threshold")
_NAMESPACE = uuid.UUID("2d0f6c57-3f5e-4f0e-9d0a-9b0d8c6f4a11")


def schedule_periods(
    person_config: dict, keys: tuple[str, ...] = SCHEDULE_KEYS
) -> Iterator[dict]:
    """Yield every period of the person's weekly timetables."""
    for key in keys:
        schedule = person_config.get(key)
        if not isinstance(schedule, dict):
            continue
        for periods in schedule.values():
            if isinstance(periods, list):
                yield from (p for p in periods if isinstance(p, dict))


def calendar_settings(person_config: dict, holder: dict) -> dict:
    """Settings of the calendar `holder` (a period, or the person) names.

    Empty when it names none, or one that does not exist.
    """
    calendars = person_config.get("calendars") or {}
    return calendars.get(holder.get("calendar_id")) or {}


def normalise_calendar(raw: object) -> dict | None:
    """The calendar to store for `raw`, or None when it is invalid.

    Invalid: not a calendar entity, or an unknown event meaning. An
    unknown gap handling is dropped, and the threshold only goes with
    the "threshold" handling.
    """
    if not isinstance(raw, dict):
        return None
    entity_id = raw.get("entity_id")
    if not (isinstance(entity_id, str) and entity_id.startswith("calendar.")):
        return None
    event_means = raw.get("event_means", "absent")
    if event_means not in _EVENT_MEANS:
        return None
    name = raw.get("name")
    name = name.strip() if isinstance(name, str) else ""
    calendar = {
        "name": name or _default_name(entity_id),
        "entity_id": entity_id,
        "event_means": event_means,
    }
    gap = raw.get("gap_handling")
    if gap in _GAP_HANDLING:
        calendar["gap_handling"] = gap
    if gap == "threshold":
        try:
            minutes = int(raw.get("gap_threshold_minutes", 30))
        except (TypeError, ValueError):
            minutes = 30
        calendar["gap_threshold_minutes"] = max(0, min(480, minutes))
    return calendar


def unknown_calendar_ids(holders: Iterator[dict], calendars: dict) -> set:
    """Ids named by `holders` that are not in `calendars`."""
    return {
        str(holder["calendar_id"])
        for holder in holders
        if holder.get("calendar_id") is not None
        and holder["calendar_id"] not in calendars
    }


def prune_calendars(person_config: dict) -> None:
    """Remove the calendars nothing names, in place.

    Every timetable counts, the inactive ones too, and so does the
    Calendar mode's choice whatever the current mode. A period that is no
    longer a calendar period forgets its calendar.
    """
    used = {person_config.get("calendar_id")}
    for period in schedule_periods(person_config):
        if period.get("state") == "calendar":
            used.add(period.get("calendar_id"))
        else:
            period.pop("calendar_id", None)
    calendars = {
        calendar_id: calendar
        for calendar_id, calendar in (
            person_config.get("calendars") or {}
        ).items()
        if calendar_id in used
    }
    if calendars:
        person_config["calendars"] = calendars
    else:
        person_config.pop("calendars", None)


def migrate_calendars(person_id: str, person_config: dict) -> None:
    """Turn the per-period "calendar_config" copies into calendars.

    Copies that behave the same become one calendar. Ids are derived from
    the settings, so loading the same data again gives the same ids.
    """
    holders = [person_config, *schedule_periods(person_config)]
    for holder in holders:
        old = holder.pop("calendar_config", None)
        # A period switched to present or absent kept its old settings:
        # they are not in use, so they must not become a calendar.
        if holder is not person_config and holder.get("state") != "calendar":
            continue
        if not isinstance(old, dict) or not old.get("entity_id"):
            continue
        entity_id = str(old["entity_id"])
        gap = old.get("gap_handling", "exact")
        key = "|".join(
            (
                person_id,
                entity_id,
                str(old.get("event_means", "absent")),
                str(gap),
                str(old.get("gap_threshold_minutes", 0))
                if gap == "threshold"
                else "",
            )
        )
        calendar_id = str(uuid.uuid5(_NAMESPACE, key))
        calendars = person_config.setdefault("calendars", {})
        if calendar_id not in calendars:
            names = {calendar["name"] for calendar in calendars.values()}
            base = name = _default_name(entity_id)
            number = 2
            while name in names:
                name = f"{base} {number}"
                number += 1
            calendars[calendar_id] = {**old, "name": name}
        holder["calendar_id"] = calendar_id
    prune_calendars(person_config)


def _default_name(entity_id: str) -> str:
    """ "calendar.school_timetable" → "School timetable"."""
    return entity_id.split(".", 1)[-1].replace("_", " ").strip().capitalize()
