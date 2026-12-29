"""Contract of the WebSocket commands that write the configuration.

What the panel relies on: the error code and text of a refused command,
the configuration left untouched, and the reply coming before the status
that follows from the change.
"""

import copy

import pytest

from custom_components.climate_manager.const import (
    DEFAULT_PERIOD_TEMPERATURES,
    DOMAIN,
    MODE_OFF,
)

from .test_websocket import _send, _setup_entry, _week_program

NO_ZONE = "no-such-zone"


@pytest.mark.parametrize(
    ("payload", "code", "text"),
    [
        (
            {"type": "delete_zone", "zone_id": NO_ZONE},
            "not_found",
            "Zone 'no-such-zone' not found",
        ),
        (
            {
                "type": "set_room_config",
                "room_id": "kitchen",
                "config": {"zone_id": NO_ZONE},
            },
            "invalid_format",
            "unknown zone_id 'no-such-zone'",
        ),
        (
            {
                "type": "set_zone_time_program",
                "zone_id": NO_ZONE,
                "program": {},
            },
            "invalid_format",
            "",
        ),
        (
            {
                "type": "set_person_config",
                "person_id": "person.alice",
                "config": {"calendars": {"c": {"entity_id": "sensor.x"}}},
            },
            "invalid_format",
            "Invalid calendar",
        ),
        (
            {
                "type": "set_person_config",
                "person_id": "person.alice",
                "config": {"calendar_id": "nope"},
            },
            "invalid_format",
            "Unknown calendar_id: nope",
        ),
        (
            {"type": "set_boiler_config", "entity_id": "light.x"},
            "invalid_format",
            "Boiler must be one of",
        ),
        (
            {
                "type": "set_presence_period",
                "period_id": "nope",
                "kind": "absent",
                "start": "2030-11-05T08:00",
                "end": "2030-11-12T18:30",
            },
            "not_found",
            "Presence period 'nope' not found",
        ),
        (
            {"type": "delete_presence_period", "period_id": "nope"},
            "not_found",
            "Presence period 'nope' not found",
        ),
    ],
)
async def test_refused_command(hass, hass_ws_client, payload, code, text):
    entry = await _setup_entry(hass)
    client = await hass_ws_client()
    before = copy.deepcopy(entry.runtime_data.runtime_config)

    msg = await _send(client, dict(payload, type=f"{DOMAIN}/{payload['type']}"))

    assert msg["success"] is False
    assert msg["error"]["code"] == code
    assert text in msg["error"]["message"]
    assert entry.runtime_data.runtime_config == before


@pytest.mark.parametrize(
    "payload",
    [
        {
            "type": "set_period_temperatures",
            "temperatures": dict(DEFAULT_PERIOD_TEMPERATURES, comfort=22),
        },
        {"type": "set_zone_mode", "zone_id": "default", "mode": MODE_OFF},
        {
            "type": "set_zone_time_program",
            "zone_id": "default",
            "program": _week_program("comfort"),
        },
        {"type": "set_room_config", "room_id": "kitchen", "config": {}},
    ],
)
async def test_reply_comes_before_status(hass, hass_ws_client, payload):
    await _setup_entry(hass)
    client = await hass_ws_client()
    msg = await _send(client, {"type": f"{DOMAIN}/subscribe_status"})
    assert msg["success"] is True

    msg = await _send(client, dict(payload, type=f"{DOMAIN}/{payload['type']}"))

    assert msg["type"] == "result" and msg["success"], msg
    assert (await client.receive_json())["type"] == "event"
