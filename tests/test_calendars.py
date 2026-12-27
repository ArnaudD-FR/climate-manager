# SPDX-License-Identifier: MIT
"""Named calendars: migration from per-period settings."""

import copy

from custom_components.climate_manager.calendars import (
    calendar_settings,
    migrate_calendars,
)
from custom_components.climate_manager.const import STORAGE_KEY
from custom_components.climate_manager.storage import ClimateManagerStore

SCHOOL = {"entity_id": "calendar.school_times", "event_means": "absent"}


def _period(config: dict | None) -> dict:
    period = {"start": "00:00", "state": "calendar"}
    if config is not None:
        period["calendar_config"] = dict(config)
    return period


def _legacy_person() -> dict:
    return {
        "mode": "scheduled",
        "calendar_config": dict(SCHOOL),
        "schedule": {"mon": [_period(SCHOOL)], "tue": [_period(None)]},
        "schedule_even": {"mon": [_period(dict(SCHOOL, gap_handling="exact"))]},
        "schedule_odd": {
            "mon": [_period(dict(SCHOOL, gap_handling="day_span"))]
        },
    }


def test_identical_settings_become_one_calendar():
    person = _legacy_person()
    migrate_calendars("person.lucie", person)

    first = person["schedule"]["mon"][0]["calendar_id"]
    assert person["calendar_id"] == first
    assert person["schedule_even"]["mon"][0]["calendar_id"] == first
    other = person["schedule_odd"]["mon"][0]["calendar_id"]
    assert other != first
    assert person["calendars"] == {
        first: dict(SCHOOL, name="School times"),
        other: dict(SCHOOL, name="School times 2", gap_handling="day_span"),
    }
    # A period that had no settings stays unconfigured.
    assert person["schedule"]["tue"][0] == {
        "start": "00:00",
        "state": "calendar",
    }
    assert "calendar_config" not in str(person)
    assert calendar_settings(person, person["schedule"]["tue"][0]) == {}


def test_migration_is_repeatable():
    person = _legacy_person()
    migrate_calendars("person.lucie", person)
    once = copy.deepcopy(person)
    migrate_calendars("person.lucie", person)
    again = _legacy_person()
    migrate_calendars("person.lucie", again)

    assert person == once
    assert again == once


async def test_load_migrates_stored_persons(hass, hass_storage):
    hass_storage[STORAGE_KEY] = {
        "version": 2,
        "key": STORAGE_KEY,
        "data": {"persons": {"person.lucie": _legacy_person()}},
    }

    config = await ClimateManagerStore(hass).async_load()

    person = config["persons"]["person.lucie"]
    assert len(person["calendars"]) == 2
    assert "calendar_config" not in person


def test_settings_left_on_a_present_period_are_dropped():
    stale = {
        "start": "00:00",
        "state": "present",
        "calendar_config": dict(SCHOOL, gap_handling="day_span"),
    }
    person = {"schedule": {"mon": [stale], "tue": [_period(SCHOOL)]}}

    migrate_calendars("person.lucie", person)

    assert [c["name"] for c in person["calendars"].values()] == ["School times"]
    assert person["schedule"]["mon"][0] == {
        "start": "00:00",
        "state": "present",
    }
