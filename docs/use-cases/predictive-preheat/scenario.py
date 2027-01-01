# SPDX-License-Identifier: MIT
"""Predictive pre-heat use-case scenario.

A scenario is the *user-authored* world: the zones / rooms / persons a user
would configure, plus the surrounding Home Assistant state (TRV temperatures,
person entities, calendar events) and a single pinned moment in time. The
generator (docs/use-cases/generate.py) feeds this to the real coordinator and
records the status it computes — no hand-written status values.

See docs/use-cases/AGENT.md for the authoring guide.
"""

# --- Zone weekly programs (period mode per time-of-day) --------------------
_WEEKDAY = [
    {"start": "00:00", "mode": "frost_protection"},
    {"start": "06:30", "mode": "normal"},
    {"start": "09:00", "mode": "reduced"},
    {"start": "17:00", "mode": "normal"},
    {"start": "22:30", "mode": "frost_protection"},
]
_WEEKEND = [
    {"start": "00:00", "mode": "frost_protection"},
    {"start": "08:00", "mode": "comfort"},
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


SCENARIO = {
    "slug": "predictive-preheat",
    # Slow rooms, still warming up at the captured moment (history graph).
    "heating_rate": 0.4,
    "variants": [
        {
            "id": "present",
            "now": "2026-06-03T05:50:00+00:00",
            "caption": (
                "Wednesday 05:50 — 40 minutes before the "
                "06:30 Normal step, so pre-heat is already warming every room "
                "toward 20.0°C."
            ),
        },
    ],
    "config": {
        "period_temperatures": {
            "frost_protection": 7,
            "reduced": 16,
            "normal": 20,
            "comfort": 22,
        },
        # Default Zone with pre-heat enabled — rooms start warming early
        # ahead of the next warmer period overnight.
        "default_zone": {
            "name": "Home",
            "mode": "time_program",
            "time_program": _week(_WEEKDAY, _WEEKEND),
            "preheat_enabled": True,
        },
        "zones": {},
        # Per-room max lead time the coordinator may use to reach target.
        # The bathroom has a longer lead (tiles hold heat).
        "rooms": {
            "bedroom": {"preheat_max_lead_minutes": 60},
            "bathroom": {"preheat_max_lead_minutes": 90},
        },
        "persons": {},
        "climate_entities": [
            "climate.bedroom_trv",
            "climate.bathroom_trv",
        ],
    },
    # Discovery result: area_id -> climate entity_ids in that area.
    "rooms": {
        "bedroom": ["climate.bedroom_trv"],
        "bathroom": ["climate.bathroom_trv"],
    },
    # Cosmetic humidity per room.
    "humidity": {
        "bedroom": 52,
        "bathroom": 60,
    },
    # Home Assistant world the panel renders from.
    "hass": {
        "states": {
            "climate.bedroom_trv": {
                "state": "heat",
                "attributes": {
                    "friendly_name": "Bedroom TRV",
                    # Below Normal target (20°C) — pre-heat is actively
                    # pushing toward it ahead of the 06:30 step.
                    "current_temperature": 17.5,
                    "temperature": 20,
                },
            },
            "climate.bathroom_trv": {
                "state": "heat",
                "attributes": {
                    "friendly_name": "Bathroom TRV",
                    # Below Normal target (20°C) — pre-heat active.
                    "current_temperature": 17.8,
                    "temperature": 20,
                },
            },
        },
        "areas": {
            "bedroom": {
                "area_id": "bedroom",
                "name": "Bedroom",
                "floor_id": "first_floor",
            },
            "bathroom": {
                "area_id": "bathroom",
                "name": "Bathroom",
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
