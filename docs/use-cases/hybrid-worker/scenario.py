# SPDX-License-Identifier: MIT
"""Hybrid-worker use-case scenario.

One person with two named calendars on a weekly timetable, and a Presence
period for them alone. See docs/use-cases/AGENT.md for the authoring guide.
"""

_HOME_WEEKDAY = [
    {"start": "00:00", "mode": "reduced"},
    {"start": "06:30", "mode": "normal"},
    {"start": "22:00", "mode": "reduced"},
]
_HOME_WEEKEND = [
    {"start": "00:00", "mode": "reduced"},
    {"start": "08:00", "mode": "normal"},
    {"start": "23:00", "mode": "reduced"},
]
_HOME = [{"start": "00:00", "state": "present"}]
_OFFICE_DAY = [
    {"start": "00:00", "state": "present"},
    {"start": "07:00", "state": "calendar", "calendar_id": "office"},
    {"start": "19:00", "state": "present"},
]
_BADMINTON_DAY = [
    {"start": "00:00", "state": "present"},
    {"start": "07:00", "state": "calendar", "calendar_id": "office"},
    {"start": "18:00", "state": "calendar", "calendar_id": "badminton"},
    {"start": "23:00", "state": "present"},
]
_SAM_DAY = [
    {"start": "00:00", "state": "present"},
    {"start": "08:00", "state": "absent"},
    {"start": "18:00", "state": "present"},
]


def _week(weekday, weekend):
    days = ("mon", "tue", "wed", "thu", "fri")
    week = {day: weekday for day in days}
    week.update({"sat": weekend, "sun": weekend})
    return week


_ROOMS = {
    "living_room": "Living Room",
    "study": "Study",
    "bedroom": "Bedroom",
}

_DAY_OFF = {
    "id": "maya-day-off",
    "kind": "present",
    "start": "2026-12-17T00:00",
    "end": "2026-12-18T00:00",
    "person_ids": ["person.maya"],
}


def _events(*events):
    calendars = {
        "calendar.maya_office": {"events": []},
        "calendar.maya_badminton": {"events": []},
    }
    for calendar, day, start, end, summary in events:
        calendars[f"calendar.maya_{calendar}"]["events"].append(
            {
                "start": f"{day}T{start}:00+00:00",
                "end": f"{day}T{end}:00+00:00",
                "summary": summary,
            }
        )
    return calendars


def _office(day):
    return [
        ("office", day, "09:00", "12:00", "Planning"),
        ("office", day, "14:00", "17:00", "Workshop"),
    ]


SCENARIO = {
    "slug": "hybrid-worker",
    "variants": [
        {
            "id": "present",
            "now": "2026-12-17T11:00:00+00:00",
            "caption": "Thursday 11:00 — a day off despite the office events.",
            "calendars": _events(*_office("2026-12-17")),
        },
        {
            "id": "office",
            "now": "2026-12-15T13:00:00+00:00",
            "caption": "Tuesday 13:00 — away all day, even between events.",
            "calendars": _events(*_office("2026-12-15")),
            "states": {"person.maya": {"state": "not_home"}},
        },
    ],
    "config": {
        "period_temperatures": {
            "frost_protection": 7,
            "reduced": 16,
            "normal": 20,
            "comfort": 22,
        },
        "default_zone": {
            "name": "Home",
            "mode": "time_program_presences",
            "time_program": _week(_HOME_WEEKDAY, _HOME_WEEKEND),
        },
        "zones": {},
        "rooms": {area: {} for area in _ROOMS},
        "persons": {
            "person.maya": {
                "mode": "scheduled",
                "schedule_type": "single",
                "room_ids": ["living_room", "study", "bedroom"],
                "schedule": {
                    "mon": _HOME,
                    "tue": _OFFICE_DAY,
                    "wed": _BADMINTON_DAY,
                    "thu": _OFFICE_DAY,
                    "fri": _HOME,
                    "sat": _HOME,
                    "sun": _HOME,
                },
                "calendars": {
                    "office": {
                        "name": "Office days",
                        "entity_id": "calendar.maya_office",
                        "event_means": "absent",
                        "gap_handling": "day_span",
                    },
                    "badminton": {
                        "name": "Badminton",
                        "entity_id": "calendar.maya_badminton",
                        "event_means": "absent",
                    },
                },
            },
            "person.sam": {
                "mode": "scheduled",
                "schedule_type": "single",
                "room_ids": ["living_room", "bedroom"],
                "schedule": _week(_SAM_DAY, _HOME),
            },
        },
        "presence_periods": [_DAY_OFF],
        "climate_entities": [f"climate.{area}_trv" for area in _ROOMS],
    },
    "rooms": {area: [f"climate.{area}_trv"] for area in _ROOMS},
    "humidity": {"living_room": 47, "study": 44, "bedroom": 53},
    "calendars": _events(*_office("2026-12-15")),
    "hass": {
        "states": {
            **{
                f"climate.{area}_trv": {
                    "state": "heat",
                    "attributes": {
                        "friendly_name": f"{name} TRV",
                        "current_temperature": 18.4,
                    },
                }
                for area, name in _ROOMS.items()
            },
            "person.maya": {
                "state": "home",
                "attributes": {"friendly_name": "Maya"},
            },
            "person.sam": {
                "state": "not_home",
                "attributes": {"friendly_name": "Sam"},
            },
            "calendar.maya_office": {
                "state": "off",
                "attributes": {"friendly_name": "Maya work"},
            },
            "calendar.maya_badminton": {
                "state": "off",
                "attributes": {"friendly_name": "Maya badminton"},
            },
        },
        "areas": {
            area: {
                "area_id": area,
                "name": name,
                "floor_id": (
                    "ground_floor" if area != "bedroom" else "first_floor"
                ),
            }
            for area, name in _ROOMS.items()
        },
        "floors": {
            "ground_floor": {
                "floor_id": "ground_floor",
                "name": "Ground Floor",
                "level": 0,
            },
            "first_floor": {
                "floor_id": "first_floor",
                "name": "First Floor",
                "level": 1,
            },
        },
    },
}
