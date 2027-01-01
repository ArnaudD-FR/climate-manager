# SPDX-License-Identifier: MIT
"""Family holiday use-case scenario.

A scenario is the *user-authored* world: the zones / rooms / persons a user
would configure, plus the surrounding Home Assistant state (TRV temperatures,
person entities) and a single pinned moment in time. The generator
(docs/use-cases/generate.py) feeds this to the real coordinator and records
the status it computes — no hand-written status values.

See docs/use-cases/AGENT.md for the authoring guide.
"""

# --- Zone weekly programs (period mode per time-of-day) --------------------
_HOME_WD = [
    {"start": "00:00", "mode": "frost_protection"},
    {"start": "06:30", "mode": "normal"},
    {"start": "08:30", "mode": "reduced"},
    {"start": "17:30", "mode": "normal"},
    {"start": "22:30", "mode": "frost_protection"},
]
_HOME_WE = [
    {"start": "00:00", "mode": "frost_protection"},
    {"start": "08:00", "mode": "normal"},
    {"start": "22:30", "mode": "frost_protection"},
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


# One household absence: skiing from Saturday 14 to Sunday 22 February,
# back at 17:00. No person is selected, so the period covers everyone. A
# week away: its setback is Frost protection.
_HOLIDAY = {
    "id": "winter-holiday",
    "kind": "absent",
    "start": "2026-02-14T09:00",
    "end": "2026-02-22T17:00",
    "setback": "frost_protection",
}

# Two moments of the same configuration. "away": Wednesday evening of the
# holiday, every room holds Frost protection. "present": Sunday 15:30, 90
# minutes before the return, the rooms are pre-heating.
_AWAY_TRVS = {
    "climate.living_room_trv": {"attributes": {"current_temperature": 7.3}},
    "climate.bedroom_trv": {"attributes": {"current_temperature": 7.4}},
}
_RETURN_TRVS = {}

SCENARIO = {
    "slug": "family-holiday",
    # The period shown open in its editor (the "Set it up" capture).
    "edit_period": "winter-holiday",
    # A house a week at Frost protection warms up slowly (history graph).
    "heating_rate": 0.8,
    "variants": [
        {
            "id": "present",
            "now": "2026-02-22T15:30:00+00:00",
            "caption": (
                "Sunday 15:30 — the family is due back at 17:00, so the "
                "rooms are already pre-heating."
            ),
            "states": _RETURN_TRVS,
        },
        {
            "id": "away",
            "now": "2026-02-18T19:00:00+00:00",
            "caption": (
                "Wednesday 19:00, mid-holiday — the schedules would have "
                "everyone home, but the absence holds every room at Frost "
                "protection."
            ),
            "states": _AWAY_TRVS,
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
            "mode": "time_program",
            "time_program": _week(_HOME_WD, _HOME_WE),
            "preheat_enabled": True,
        },
        "zones": {},
        "rooms": {
            "living_room": {"preheat_max_lead_minutes": 120},
            "bedroom": {"preheat_max_lead_minutes": 120},
        },
        "persons": {},
        "presence_periods": [_HOLIDAY],
        "climate_entities": [
            "climate.living_room_trv",
            "climate.bedroom_trv",
        ],
    },
    # Discovery result: area_id -> climate entity_ids in that area.
    "rooms": {
        "living_room": ["climate.living_room_trv"],
        "bedroom": ["climate.bedroom_trv"],
    },
    # Cosmetic humidity per room.
    "humidity": {
        "living_room": 45,
        "bedroom": 50,
    },
    # Home Assistant world the panel renders from.
    "hass": {
        "states": {
            "climate.living_room_trv": {
                "state": "heat",
                "attributes": {
                    "friendly_name": "Living Room TRV",
                    "current_temperature": 15.6,
                    "temperature": 20,
                },
            },
            "climate.bedroom_trv": {
                "state": "heat",
                "attributes": {
                    "friendly_name": "Bedroom TRV",
                    "current_temperature": 15.4,
                    "temperature": 20,
                },
            },
        },
        "areas": {
            "living_room": {
                "area_id": "living_room",
                "name": "Living Room",
                "floor_id": "ground_floor",
            },
            "bedroom": {
                "area_id": "bedroom",
                "name": "Bedroom",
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
