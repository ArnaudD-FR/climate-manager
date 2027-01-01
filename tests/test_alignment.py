"""Tests for alignment.py: the brand-neutral SensorAligner.

A fake vendor stands in for a brand: the SensorAligner must work through the
TRVVendor interface only.
"""

import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
)

from custom_components.climate_manager import vendors
from custom_components.climate_manager.alignment import (
    ALIGNMENT_STORE_KEY,
    SensorAligner,
)
from custom_components.climate_manager.vendors import (
    AlignmentTarget,
    TRVVendor,
)

TRV = "climate.fake_trv"
SENSOR = "sensor.room"
STEADY = timedelta(minutes=120)
# Time to wait after a write before a same-direction correction.
SPACING = timedelta(hours=6)
_START = datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc)


class FakeVendor(TRVVendor):
    """Aligns every room entity; remembers the offsets written."""

    label = "Fake"
    # Reports a write late, like a cloud-polled brand.
    report_lag = timedelta(minutes=30)

    def __init__(self, reported=None):
        self.reported = reported
        self.offset_entity = None
        self.writes = []

    def alignment_targets(self, hass, area_id, entity_ids, mappings):
        return [
            AlignmentTarget(self, f"dev_{e}", e, e, entity_id=e)
            for e in entity_ids
        ]

    def read_offset(self, hass, target):
        return self.reported

    def offset_entity_id(self, hass, target):
        return self.offset_entity

    async def write_offset(self, hass, target, offset):
        self.writes.append((target.key, offset))


@pytest.fixture
def fake(monkeypatch):
    vendor = FakeVendor()
    monkeypatch.setattr(vendors, "VENDORS", (vendor,))
    return vendor


def _aligner(hass, rooms=dict):
    config = {
        "alignment_enabled": True,
        "alignment_threshold": 0.5,
        "rooms": {"office": {"temperature_sensor": SENSOR}},
    }
    data = SimpleNamespace(rooms={"office": [TRV]}, runtime_config=config)
    return SensorAligner(hass, data, rooms), config


def _set(hass, trv_temp, sensor_temp):
    hass.states.async_set(TRV, "heat", {"current_temperature": trv_temp})
    hass.states.async_set(SENSOR, str(sensor_temp))


async def _steady(aligner, config, freezer):
    """Two passes 60 min apart: steady readings, settled setpoint."""
    await aligner.align_room(config, "office")
    freezer.tick(STEADY)
    await aligner.align_room(config, "office")


async def test_offset_written_logged_and_remembered(
    hass, fake, freezer, caplog
):
    caplog.set_level(logging.INFO, logger="custom_components.climate_manager")
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.2)

    await _steady(aligner, config, freezer)

    # Half the gap is written; the gap measured is remembered.
    assert fake.writes == [(f"dev_{TRV}", -0.4)]
    assert aligner.last_offset == {f"dev_{TRV}": -0.4}
    assert aligner.last_delta == {f"dev_{TRV}": -0.8}
    assert any("delta=-0.8 offset=+0.0→-0.4" in m for m in caplog.messages)
    assert f"dev_{TRV}" in aligner.last_changed
    assert any(
        m.startswith("align | room=office trv=climate.fake_trv")
        for m in caplog.messages
    )


async def test_within_threshold_nothing_written(hass, fake, freezer):
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.6)

    await _steady(aligner, config, freezer)

    assert fake.writes == []


async def test_disabled_nothing_written(hass, fake, freezer):
    aligner, config = _aligner(hass)
    config["alignment_enabled"] = False
    _set(hass, 20.0, 18.0)

    await aligner.align_all(config)
    freezer.tick(STEADY)
    await aligner.align_all(config)

    assert fake.writes == []


async def test_waits_for_steady_readings(hass, fake, freezer):
    """No write before both readings were observed over the window."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)

    await aligner.align_room(config, "office")
    freezer.tick(STEADY - timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes == []

    freezer.tick(timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes == [(f"dev_{TRV}", -0.5)]


async def test_no_alignment_while_preheating(hass, fake, freezer):
    """A pre-heat run (boost held at one setpoint, then released) is
    skipped as a whole.

    Readings are not recorded meanwhile: the window starts after it.
    """
    room = SimpleNamespace(preheat_boosting=True)
    aligner, config = _aligner(hass, lambda: {"office": room})
    _set(hass, 21.9, 20.5)

    await _steady(aligner, config, freezer)
    assert fake.writes == []

    room.preheat_boosting = False
    await aligner.align_room(config, "office")
    assert fake.writes == []
    freezer.tick(STEADY)
    await aligner.align_room(config, "office")
    assert fake.writes == [(f"dev_{TRV}", -0.7)]


@pytest.mark.parametrize(
    ("trv_temps", "sensor_temps"),
    [
        # TRV warming next to the radiator (0.8 °C/h).
        ((20.0, 20.6, 21.2), (19.6, 19.6, 19.6)),
        # Room sensor warming in the sun.
        ((19.0, 19.0, 19.0), (19.6, 20.2, 20.8)),
    ],
)
async def test_moving_reading_nothing_written(
    hass, fake, freezer, trv_temps, sensor_temps
):
    aligner, config = _aligner(hass)
    for trv_temp, sensor_temp in zip(trv_temps, sensor_temps, strict=True):
        _set(hass, trv_temp, sensor_temp)
        await aligner.align_room(config, "office")
        freezer.tick(STEADY / 2)

    assert fake.writes == []


async def _ramp(aligner, config, freezer, hass, trv_temps, sensor_temps):
    """One reading per hour, aligned after the last one (window covered)."""
    for i, (trv_temp, sensor_temp) in enumerate(
        zip(trv_temps, sensor_temps, strict=True)
    ):
        _set(hass, trv_temp, sensor_temp)
        await aligner.align_room(config, "office")
        if i < len(trv_temps) - 1:
            freezer.tick(STEADY / 2)


async def test_readings_moving_together_slowly_measured(hass, fake, freezer):
    """Both readings rising 0.25 °C/h, the gap steady at -1.0: neither is
    level, but they move together slowly, the gap is measured."""
    aligner, config = _aligner(hass)

    await _ramp(
        aligner,
        config,
        freezer,
        hass,
        (20.0, 20.25, 20.5),
        (19.0, 19.25, 19.5),
    )

    assert fake.writes == [(f"dev_{TRV}", -0.5)]


async def test_readings_moving_together_fast_not_measured(hass, fake, freezer):
    """Both readings rising 0.6 °C/h: next to its radiator the TRV leads
    the room (two bedrooms, 2026-11), the gap is biased, nothing written."""
    aligner, config = _aligner(hass)

    await _ramp(
        aligner,
        config,
        freezer,
        hass,
        (20.0, 20.6, 21.2),
        (19.0, 19.6, 20.2),
    )

    assert fake.writes == []


async def test_regulation_cycles_averaged(hass, fake, freezer):
    """A TRV regulating at its setpoint swings with its valve cycles
    (20.0 ↔ 21.0 every 15 min): the mean gap is corrected."""
    aligner, config = _aligner(hass)
    for minute in range(0, 181, 15):
        _set(hass, 20.0 if minute % 30 == 0 else 21.0, 19.6)
        await aligner.align_room(config, "office")
        if minute < 180:
            freezer.tick(timedelta(minutes=15))

    assert fake.writes == [(f"dev_{TRV}", -0.4)]


@pytest.mark.freeze_time(_START)
async def test_extra_readings_do_not_weigh_more(hass, fake, freezer):
    """Event-driven passes add readings: the mean is time-weighted.

    10 min at 21.0 in each hour, seen by 10 passes, against 50 min at
    20.0 seen by one: mean 20.17, gap -0.57 (counted per reading, the
    mean would be 20.8).
    """
    aligner, config = _aligner(hass)
    # First seen at 30: the window is first covered at 150.
    freezer.move_to(_START + timedelta(minutes=30))
    _set(hass, 20.0, 19.6)
    await aligner.align_room(config, "office")
    for burst in (50, 110):
        freezer.move_to(_START + timedelta(minutes=burst))
        _set(hass, 21.0, 19.6)
        for _ in range(10):
            await aligner.align_room(config, "office")
            freezer.tick(timedelta(minutes=1))
        _set(hass, 20.0, 19.6)
        await aligner.align_room(config, "office")
    freezer.move_to(_START + timedelta(minutes=150))
    await aligner.align_room(config, "office")

    assert fake.writes == [(f"dev_{TRV}", -0.3)]


def _set_regulating(hass, trv_temp, sensor_temp, setpoint):
    hass.states.async_set(
        TRV,
        "heat",
        {"current_temperature": trv_temp, "temperature": setpoint},
    )
    hass.states.async_set(SENSOR, str(sensor_temp))


async def test_waits_after_setpoint_change(hass, fake, freezer):
    """The window lies under the current setpoint."""
    aligner, config = _aligner(hass)
    _set_regulating(hass, 18.2, 17.2, 18.5)
    await aligner.align_room(config, "office")
    freezer.tick(timedelta(minutes=30))
    _set_regulating(hass, 18.2, 17.2, 18.0)
    await aligner.align_room(config, "office")

    # Readings flat for 149 min, setpoint changed 119 min ago.
    freezer.tick(timedelta(minutes=119))
    await aligner.align_room(config, "office")
    assert fake.writes == []

    freezer.tick(timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes == [(f"dev_{TRV}", -0.5)]


@pytest.mark.parametrize(
    ("trv_temp", "sensor_temp", "setpoint"),
    [
        # Regulating around its setpoint.
        (20.3, 19.7, 20.0),
        # Salon, 2026-11-22 to 25: reading up to the margin above its
        # setpoint, the room 0.4 °C below it.
        (20.3, 19.6, 20.0),
        # Reading low while regulating: the room ends up above its
        # setpoint, within _IDLE_MARGIN.
        (20.0, 21.0, 20.0),
    ],
)
async def test_measured_while_the_trv_regulates(
    hass, fake, freezer, trv_temp, sensor_temp, setpoint
):
    """Every steady gap is corrected while the reading stays within
    _REGULATING_MARGIN above the setpoint, not only the one seen at it."""
    aligner, config = _aligner(hass)
    _set_regulating(hass, trv_temp, sensor_temp, setpoint)

    await _steady(aligner, config, freezer)

    assert fake.writes == [
        (f"dev_{TRV}", round((sensor_temp - trv_temp) / 2, 1))
    ]


@pytest.mark.parametrize(
    ("trv_temp", "sensor_temp", "setpoint"),
    [
        # Parents' room, 2026-11-19: valve cycling, mean reading 1.5 °C
        # above the setpoint, the room at it. Each window lowered the
        # offset, down to the clamp.
        (21.5, 20.0, 20.0),
        # Dining room, 2026-11-23: mean reading 0.6 °C above the setpoint.
        (20.6, 20.0, 20.0),
        # Valve closed on a radiator still warming its TRV (a bedroom,
        # 2026-10-23: 21.1 against 19.0 for an hour).
        (21.1, 19.0, 20.0),
        # Room far below its setpoint, but the TRV reads above it and
        # keeps the valve shut.
        (20.5, 18.5, 20.0),
    ],
)
async def test_cycling_trv_not_measured(
    hass, fake, freezer, trv_temp, sensor_temp, setpoint
):
    """A mean reading more than _REGULATING_MARGIN above the setpoint
    follows the valve cycles, not the offset: nothing is written."""
    aligner, config = _aligner(hass)
    _set_regulating(hass, trv_temp, sensor_temp, setpoint)

    await _steady(aligner, config, freezer)

    assert fake.writes == []


@pytest.mark.parametrize(
    ("state", "trv_temp", "sensor_temp", "setpoint"),
    [
        # Night on a cold radiator: aligned there, the salon TRV read
        # 21.3 °C for a 19.8 °C room once heating (2026-10-25).
        ("heat", 18.2, 19.9, 18.0),
        ("heat", 19.9, 21.1, 20.0),
        ("off", 17.0, 19.0, None),
    ],
)
async def test_shut_valve_not_measured(
    hass, fake, freezer, state, trv_temp, sensor_temp, setpoint
):
    """TRV off, or the room more than _IDLE_MARGIN above its setpoint:
    the reading regulates nothing, nothing is written."""
    aligner, config = _aligner(hass)
    hass.states.async_set(
        TRV,
        state,
        {"current_temperature": trv_temp, "temperature": setpoint},
    )
    hass.states.async_set(SENSOR, str(sensor_temp))

    await _steady(aligner, config, freezer)

    assert fake.writes == []


CLOUD = "climate.fake_room"


def _report(hass, action):
    """The room's cloud entity reports its valve action now."""
    hass.states.async_set(CLOUD, "heat", {"hvac_action": action})


def _room_with_cloud():
    return SimpleNamespace(preheat_boosting=False, valve_entity_ids=[CLOUD])


async def test_heating_valve_in_a_warm_room_measured(hass, fake, freezer):
    """Parents' room, 2026-11-28 13:40: offset at -5.0, the TRV reading
    20.15 at its 20 °C setpoint, the room at 22.86, the valve heating at
    25-30 %. Not a shut valve: the offset is too low, raised."""
    room = _room_with_cloud()
    aligner, config = _aligner(hass, lambda: {"office": room})
    _set_regulating(hass, 20.15, 22.86, 20.0)
    _report(hass, "heating")
    await aligner.align_room(config, "office")
    freezer.tick(STEADY)
    _report(hass, "heating")
    await aligner.align_room(config, "office")

    assert fake.writes == [(f"dev_{TRV}", round((22.86 - 20.15) / 2, 1))]


@pytest.mark.parametrize(
    ("first", "late"),
    [
        # Idle all along, heating reported for the last 30 min only.
        ("idle", timedelta(minutes=90)),
        # No report at all (cloud down, or a brand without one).
        (None, None),
    ],
)
async def test_warm_room_without_heating_window_not_measured(
    hass, fake, freezer, first, late
):
    """The same readings with the valve heating over less than half of the
    window, or never reported: a shut valve, nothing written."""
    room = _room_with_cloud()
    aligner, config = _aligner(hass, lambda: {"office": room})
    _set_regulating(hass, 20.15, 22.86, 20.0)
    if first is not None:
        _report(hass, first)
    await aligner.align_room(config, "office")
    if late is not None:
        freezer.tick(late)
        _report(hass, "heating")
        await aligner.align_room(config, "office")
        freezer.tick(STEADY - late)
        _report(hass, "heating")
    else:
        freezer.tick(STEADY)
    await aligner.align_room(config, "office")

    assert fake.writes == []


@pytest.mark.parametrize(
    ("trv_temp", "sensor_temp", "setpoint"),
    [
        # Salon, 2026-11-08: aligned there, the offset went to the clamp.
        (19.5, 17.4, 20.0),
        (18.0, 16.5, 20.0),
    ],
)
async def test_wide_open_valve_not_measured(
    hass, fake, freezer, trv_temp, sensor_temp, setpoint
):
    """The room more than _SATURATED_MARGIN below its setpoint, the TRV
    reading below it too: the valve stays wide open, nothing is written."""
    aligner, config = _aligner(hass)
    _set_regulating(hass, trv_temp, sensor_temp, setpoint)

    await _steady(aligner, config, freezer)

    assert fake.writes == []


async def test_aligned_after_preheat_release(hass, fake, freezer):
    """Only the boost is left out: once released (the setpoint drops back
    to the target), a settled window is aligned even if the run goes on
    (hold until the occupied time, or measuring)."""
    room = SimpleNamespace(preheat_boosting=True)
    aligner, config = _aligner(hass, lambda: {"office": room})
    _set_regulating(hass, 22.0, 19.5, 23.0)
    await _steady(aligner, config, freezer)
    assert fake.writes == []

    room.preheat_boosting = False
    _set_regulating(hass, 20.3, 19.7, 20.0)
    await aligner.align_room(config, "office")
    freezer.tick(STEADY - timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes == []
    freezer.tick(timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes == [(f"dev_{TRV}", -0.3)]


async def test_waits_for_trv_to_settle_after_write(hass, fake, freezer):
    """A write starts the TRV readings over: no windup on a stale gap."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)
    await _steady(aligner, config, freezer)

    # Same stale reading 6 min later: not corrected again.
    freezer.tick(timedelta(minutes=6))
    await aligner.align_room(config, "office")
    assert fake.writes == [(f"dev_{TRV}", -0.5)]

    # Settled on a still too high reading: once the room had time to
    # follow, accumulates on -0.5, half the gap.
    _set(hass, 19.6, 19.0)
    freezer.tick(SPACING - STEADY)
    await _steady(aligner, config, freezer)
    assert fake.writes[-1] == (f"dev_{TRV}", -0.8)


async def test_same_direction_waits_for_the_room(hass, fake, freezer):
    """Parents' room, 2026-11-21: five +0.3 writes 2 h apart, the gap
    never shrinking. After a write, the same gap is corrected again only
    once the room had _WRITE_SPACING to follow."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 21.0)
    await _steady(aligner, config, freezer)
    assert fake.writes == [(f"dev_{TRV}", 0.5)]

    # The TRV is back at its reading, the room has not moved yet.
    await _steady(aligner, config, freezer)
    assert len(fake.writes) == 1

    # Written at 120 min, now at 240: wait until 6 h after the write.
    freezer.tick(SPACING - STEADY - timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert len(fake.writes) == 1
    freezer.tick(timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes[-1] == (f"dev_{TRV}", 1.0)


async def test_overshoot_from_a_parallel_window_waits(hass, fake, freezer):
    """Within _WRITE_SPACING an overshoot is corrected from a level window
    only: a window merely parallel may be a room still relaxing."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)
    await _steady(aligner, config, freezer)
    assert fake.writes == [(f"dev_{TRV}", -0.5)]

    await _ramp(
        aligner,
        config,
        freezer,
        hass,
        (19.0, 19.25, 19.5),
        (20.0, 20.25, 20.5),
    )

    assert len(fake.writes) == 1


async def test_starts_from_reported_offset_then_clamps(hass, fake, freezer):
    # 4.6 + 2.0 / 2 = 5.6: clamped.
    fake.reported = 4.6
    aligner, config = _aligner(hass)
    _set(hass, 18.0, 20.0)

    await _steady(aligner, config, freezer)

    assert fake.writes == [(f"dev_{TRV}", 5.0)]


async def test_half_gap_converges_within_threshold(hass, fake, freezer):
    """Each write corrects half the gap; the next settled window corrects
    the rest, until the gap is within the threshold."""
    aligner, config = _aligner(hass)
    _set(hass, 21.0, 19.0)
    await _steady(aligner, config, freezer)
    assert fake.writes == [(f"dev_{TRV}", -1.0)]

    # The TRV now reads 1.0 lower: half the gap left.
    _set(hass, 20.0, 19.0)
    freezer.tick(SPACING - STEADY)
    await _steady(aligner, config, freezer)
    assert fake.writes[-1] == (f"dev_{TRV}", -1.5)

    # 0.5 left: within the threshold, not written.
    _set(hass, 19.5, 19.0)
    freezer.tick(SPACING - STEADY)
    await _steady(aligner, config, freezer)
    assert len(fake.writes) == 2


async def test_swing_moves_the_offset_half_as_much(hass, fake, freezer):
    """A gap that swings back and forth (parents' room, 2026-11-09 to 13)
    moves the offset by half of it each way."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)
    await _steady(aligner, config, freezer)
    _set(hass, 19.0, 20.0)
    await _steady(aligner, config, freezer)

    assert fake.writes == [(f"dev_{TRV}", -0.5), (f"dev_{TRV}", 0.0)]


async def test_gap_just_above_threshold_written(hass, fake, freezer):
    """A gap just above the threshold still moves the offset: half of
    0.6 is 0.3."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 20.6)
    await _steady(aligner, config, freezer)

    assert fake.writes == [(f"dev_{TRV}", 0.3)]


async def test_unchanged_offset_not_written(hass, fake, freezer):
    """At the clamp the offset cannot move: no API call."""
    fake.reported = -5.0
    aligner, config = _aligner(hass)
    _set(hass, 21.0, 20.0)

    await _steady(aligner, config, freezer)

    assert fake.writes == []


async def test_watched_entities_are_temperature_sources(hass, fake):
    aligner, config = _aligner(hass)

    assert aligner.watched_entities(config) == {TRV: "office"}


async def test_no_vendor_no_target(hass, monkeypatch):
    monkeypatch.setattr(vendors, "VENDORS", ())
    aligner, config = _aligner(hass)

    assert aligner.targets("office", config) == []


async def test_failed_write_waits_min_interval(hass, fake, freezer, caplog):
    """A failed write is retried after 30 min, not before (API quota: a
    persistent failure every 5 min was 288 calls a day per valve)."""
    attempts = []

    async def failing_write(hass, target, offset):
        attempts.append(offset)
        raise ValueError("rejected")

    fake.write_offset = failing_write
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)

    await _steady(aligner, config, freezer)
    freezer.tick(60)
    await aligner.align_room(config, "office")
    assert attempts == [-0.5]
    assert aligner.last_offset == {}
    assert "ValueError('rejected')" in caplog.text

    freezer.tick(timedelta(minutes=28))
    await aligner.align_room(config, "office")
    assert attempts == [-0.5]

    freezer.tick(timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert attempts == [-0.5, -0.5]


async def test_write_persisted(hass, fake, freezer, hass_storage):
    """What was written survives a restart: offset, time and delta."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)
    await _steady(aligner, config, freezer)

    freezer.tick(2)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    written = hass_storage[ALIGNMENT_STORE_KEY]["data"]["targets"]
    assert written == {
        f"dev_{TRV}": {
            "offset": -0.5,
            "changed": aligner.last_changed[f"dev_{TRV}"],
            "delta": -1.0,
        }
    }


def _persisted(hass_storage, offset, changed, delta):
    hass_storage[ALIGNMENT_STORE_KEY] = {
        "version": 1,
        "key": ALIGNMENT_STORE_KEY,
        "data": {
            "targets": {
                f"dev_{TRV}": {
                    "offset": offset,
                    "changed": changed.isoformat(timespec="seconds"),
                    "delta": delta,
                }
            }
        },
    }


@pytest.mark.freeze_time(_START)
async def test_persisted_write_is_the_base(hass, fake, freezer, hass_storage):
    """Restarted 4 min after a write, Tado X still reporting the old offset
    (it reports a write at its next poll): the offset written is the base,
    and the correction accumulates on it."""
    fake.reported = -0.2
    _persisted(hass_storage, -0.8, _START - timedelta(minutes=4), -0.6)
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)

    await aligner.align_room(config, "office")
    target = aligner.targets("office", config)[0]
    assert aligner.current_offset(target) == -0.8

    # Reported at the next poll; the room had time to follow.
    fake.reported = -0.8
    freezer.tick(SPACING)
    await _steady(aligner, config, freezer)
    assert fake.writes == [(f"dev_{TRV}", -1.3)]


@pytest.mark.freeze_time(_START)
async def test_offset_changed_elsewhere_followed(
    hass, fake, freezer, hass_storage, caplog
):
    """The valve reports another offset well after the last write (changed
    in the vendor app, or a write that never landed): it becomes the base,
    and the TRV readings start over with it."""
    caplog.set_level(logging.INFO, logger="custom_components.climate_manager")
    fake.reported = -2.0
    _persisted(hass_storage, -0.8, _START - timedelta(hours=8), -0.6)
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)

    await aligner.align_room(config, "office")
    assert aligner.last_offset == {f"dev_{TRV}": -2.0}
    assert any("following the valve" in m for m in caplog.messages)

    await _steady(aligner, config, freezer)
    assert fake.writes == [(f"dev_{TRV}", -2.5)]


@pytest.mark.parametrize("entity", [TRV, SENSOR])
async def test_outage_starts_the_window_over(hass, fake, freezer, entity):
    """Guest room, 2026-11-26: TRV unavailable 11:14 to 15:34, back with
    its stale 19.0 (21.0 a minute later), offset written at 15:34:55.
    The reading before an outage must not hold across it: nothing is
    written on the return, a whole window is measured after it."""
    aligner, config = _aligner(hass)
    _set(hass, 20.0, 19.0)
    await aligner.align_room(config, "office")
    freezer.tick(timedelta(minutes=30))
    if entity == TRV:
        hass.states.async_set(TRV, "unavailable", {})
    else:
        hass.states.async_set(SENSOR, "unavailable")
    await aligner.align_room(config, "office")
    freezer.tick(timedelta(hours=4))
    _set(hass, 20.0, 19.0)
    await aligner.align_room(config, "office")
    assert fake.writes == []

    freezer.tick(STEADY - timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes == []
    freezer.tick(timedelta(minutes=1))
    await aligner.align_room(config, "office")
    assert fake.writes == [(f"dev_{TRV}", -0.5)]


async def test_unavailable_trv_not_aligned(hass, fake, freezer):
    """A TRV gone unavailable keeps its last attributes; its reading is
    stale, so no offset is written from it."""
    freezer.move_to(_START)
    aligner, config = _aligner(hass)
    hass.states.async_set(TRV, "unavailable", {"current_temperature": 20.0})
    hass.states.async_set(SENSOR, "19.0")

    await _steady(aligner, config, freezer)

    assert fake.writes == []
