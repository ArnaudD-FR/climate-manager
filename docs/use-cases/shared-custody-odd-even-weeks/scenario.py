# SPDX-License-Identifier: MIT
"""Shared-custody (odd/even weeks) use-case scenario.

A scenario is the *user-authored* world: the zones / rooms / persons a user
would configure, plus the surrounding Home Assistant state (TRV temperatures,
person entities, calendar events) and a single pinned moment in time. The
generator (docs/use-cases/generate.py) feeds this to the real coordinator and
records the status it computes — no hand-written status values.

See docs/use-cases/AGENT.md for the authoring guide.
"""

_CHILD_WD = [
    {"start": "00:00", "mode": "frost_protection"},
    {"start": "07:00", "mode": "normal"},
    {"start": "09:00", "mode": "reduced"},
    {"start": "16:00", "mode": "normal"},
    {"start": "21:00", "mode": "frost_protection"},
]
_CHILD_WE = [
    {"start": "00:00", "mode": "frost_protection"},
    {"start": "08:00", "mode": "comfort"},
    {"start": "20:30", "mode": "frost_protection"},
]


def _week(wd, we):
    return {
        "mon": wd,
        "tue": wd,
        "wed": wd,
        "thu": wd,
        "fri": wd,
        "sat": we,
        "sun": we,
    }


# --- Sofia's presence schedule (even/odd) ----------------------------------
_SCHOOL_CAL = {
    "name": "School",
    "entity_id": "calendar.school",
    "event_means": "absent",
    "gap_handling": "threshold",
    "gap_threshold_minutes": 60,
}

_CAL_DAY = [{"start": "00:00", "state": "calendar", "calendar_id": "school"}]
_ALL_ABSENT = [{"start": "00:00", "state": "absent"}]

# Odd week — child here for the working week; handover OUT at Friday noon.
_ODD_FRI = [
    {"start": "00:00", "state": "calendar", "calendar_id": "school"},
    {"start": "12:00", "state": "absent"},
]
_SCHEDULE_ODD = {
    "mon": _CAL_DAY,
    "tue": _CAL_DAY,
    "wed": _CAL_DAY,
    "thu": _CAL_DAY,
    "fri": _ODD_FRI,
    "sat": _ALL_ABSENT,
    "sun": _ALL_ABSENT,
}

# Even week — handover IN at Friday noon; the afternoon then follows the school
# calendar (the child is in this home's custody and may still be in class),
# and the weekend is a hand-set manual schedule.
_EVEN_FRI = [
    {"start": "00:00", "state": "absent"},
    {"start": "12:00", "state": "calendar", "calendar_id": "school"},
]
_WEEKEND_MANUAL = [
    {"start": "00:00", "state": "present"},
    {"start": "14:00", "state": "absent"},
    {"start": "18:00", "state": "present"},
]
_SCHEDULE_EVEN = {
    "mon": _ALL_ABSENT,
    "tue": _ALL_ABSENT,
    "wed": _ALL_ABSENT,
    "thu": _ALL_ABSENT,
    "fri": _EVEN_FRI,
    "sat": _WEEKEND_MANUAL,
    "sun": _WEEKEND_MANUAL,
}

# Two variants on the same odd custody week (Wednesday, ISO week 23) show
# the presence gate. The school calendar (Absent during events) drives
# presence: at 16:30 the last class is over and the child is home; at 10:00
# she is in class and the room sets back to Reduced.
_AWAY = {
    "person.sofia": {"state": "not_home"},
    "climate.child_bedroom_trv": {"attributes": {"current_temperature": 17.7}},
}


SCENARIO = {
    "slug": "shared-custody-odd-even-weeks",
    "variants": [
        {
            "id": "present",
            "now": "2026-06-03T16:30:00+00:00",
            "caption": (
                "Wednesday 16:30, odd week — the school day is over, so the "
                "child is home and her room follows the schedule "
                "(Normal)."
            ),
        },
        {
            "id": "away",
            "now": "2026-06-03T10:00:00+00:00",
            "caption": (
                "Wednesday 10:00, odd week — a class is in session, so the "
                "school calendar marks the child at school and her room "
                "sets back to Reduced."
            ),
            "states": _AWAY,
        },
    ],
    "config": {
        "period_temperatures": {
            "frost_protection": 7,
            "reduced": 16,
            "normal": 20,
            "comfort": 22,
        },
        # Living room on ground floor — Default Zone "Home", time_program.
        "default_zone": {
            "name": "Home",
            "mode": "time_program_presences",
            "time_program": _week(_CHILD_WD, _CHILD_WE),
        },
        "zones": {},
        "rooms": {
            "child_bedroom": {},
        },
        "persons": {
            # Scheduled / even_odd with mixed calendar + manual schedule.
            # Odd week = working week here (school-calendar weekdays, leaves Friday
            # noon). Even week = arrives Friday noon, manual weekend schedule.
            "person.sofia": {
                "mode": "scheduled",
                "schedule_type": "even_odd",
                "calendars": {"school": _SCHOOL_CAL},
                "room_ids": ["child_bedroom"],
                "schedule_odd": _SCHEDULE_ODD,
                "schedule_even": _SCHEDULE_EVEN,
            },
        },
        "climate_entities": [
            "climate.child_bedroom_trv",
        ],
    },
    # Discovery result: area_id -> climate entity_ids in that area.
    "rooms": {
        "child_bedroom": ["climate.child_bedroom_trv"],
    },
    # Cosmetic humidity per room.
    "humidity": {
        "child_bedroom": 55,
    },
    # Calendar events for the pinned day. Two class blocks; the 16:00 block
    # ends at 16:00 so at 16:30 the child is home (school-calendar events absent,
    # gap > 60 min threshold so no gap-fill back to absent).
    "calendars": {
        "calendar.school": {
            "events": [
                {
                    "start": "2026-06-03T08:00:00+00:00",
                    "end": "2026-06-03T12:00:00+00:00",
                    "summary": "Cours",
                },
                {
                    "start": "2026-06-03T13:30:00+00:00",
                    "end": "2026-06-03T16:00:00+00:00",
                    "summary": "Cours",
                },
            ],
        },
    },
    # Home Assistant world the panel renders from.
    "hass": {
        "states": {
            "climate.child_bedroom_trv": {
                "state": "heat",
                "attributes": {
                    "friendly_name": "Child's Bedroom TRV",
                    "current_temperature": 18.8,
                    "temperature": 20,
                },
            },
            "person.sofia": {
                "state": "home",
                "attributes": {"friendly_name": "Sofia"},
            },
            # School-timetable calendar — drives weekday presence.
            "calendar.school": {
                "state": "off",
                "attributes": {"friendly_name": "School calendar"},
            },
        },
        "areas": {
            "child_bedroom": {
                "area_id": "child_bedroom",
                "name": "Child's Bedroom",
                "floor_id": "first_floor",
            },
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
