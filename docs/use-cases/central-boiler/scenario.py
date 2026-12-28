# SPDX-License-Identifier: MIT
"""Central-boiler use-case scenario.

One boiler for the whole house, driven by the rooms' demand.
 See docs/use-cases/AGENT.md for the authoring guide.
"""

_WEEKDAY = [
    {"start": "00:00", "mode": "reduced"},
    {"start": "06:30", "mode": "normal"},
    {"start": "09:00", "mode": "reduced"},
    {"start": "17:00", "mode": "normal"},
    {"start": "22:00", "mode": "reduced"},
]
_WEEKEND = [
    {"start": "00:00", "mode": "reduced"},
    {"start": "08:00", "mode": "normal"},
    {"start": "22:00", "mode": "reduced"},
]


def _week(weekday, weekend):
    days = ("mon", "tue", "wed", "thu", "fri")
    week = {day: weekday for day in days}
    week.update({"sat": weekend, "sun": weekend})
    return week


_ROOMS = {
    "bedroom": "Bedroom",
    "bathroom": "Bathroom",
}


def _trvs(temperatures):
    return {
        f"climate.{area}_trv": {
            "state": "heat",
            "attributes": {
                "friendly_name": f"{_ROOMS[area]} TRV",
                "current_temperature": temperature,
            },
        }
        for area, temperature in temperatures.items()
    }


def _boiler(state):
    return {"state": state, "attributes": {"friendly_name": "Boiler"}}


SCENARIO = {
    "slug": "central-boiler",
    "variants": [
        {
            "id": "present",
            "now": "2026-12-15T07:00:00+00:00",
            "caption": "Tuesday 07:00 — the morning program calls for heat.",
        },
        {
            "id": "cold-room",
            "now": "2026-12-15T13:00:00+00:00",
            "caption": "Tuesday 13:00 — one room fell below its setpoint.",
            "states": {
                **_trvs(
                    {
                        "bedroom": 16.8,
                        "bathroom": 15.2,
                    }
                ),
            },
        },
        {
            "id": "idle",
            "now": "2026-12-15T14:00:00+00:00",
            "caption": "Tuesday 14:00 — nothing asks for heat.",
            "states": {
                **_trvs(
                    {
                        "bedroom": 16.7,
                        "bathroom": 16.2,
                    }
                ),
                "switch.boiler": _boiler("off"),
            },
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
            "time_program": _week(_WEEKDAY, _WEEKEND),
        },
        "zones": {},
        "rooms": {
            "bedroom": {},
            "bathroom": {},
        },
        "persons": {},
        "boiler": {"entity_id": "switch.boiler"},
        "boiler_candidates": ["switch.boiler"],
        "climate_entities": [f"climate.{area}_trv" for area in _ROOMS],
    },
    "rooms": {area: [f"climate.{area}_trv"] for area in _ROOMS},
    "humidity": {
        "bedroom": 52,
        "bathroom": 61,
    },
    "hass": {
        "states": {
            **_trvs(
                {
                    "bedroom": 17.9,
                    "bathroom": 17.5,
                }
            ),
            "switch.boiler": _boiler("on"),
        },
        "areas": {
            area: {
                "area_id": area,
                "name": name,
                "floor_id": ("first_floor"),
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
