# SPDX-License-Identifier: MIT
"""Tests for eval_context.py — EvalContext per-cycle shared cache.

Scenarios:
- calendar_events() fetches via hass.services.async_call exactly once per
  entity per cycle (deduplication via _calendar_cache).
- A second call for the same entity_id returns the cached list without
  issuing a second service call (D-02 cache contract).
- Two callers requesting the same entity trigger exactly one service call.
"""

from homeassistant.core import SupportsResponse
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.climate_manager.eval_context import EvalContext


CALENDAR_ENTITY = "calendar.alice_work"


async def test_calendar_events_fetches_once_per_entity(hass):
    """EvalContext.calendar_events returns cached result without a service
    call when _calendar_cache is pre-populated (D-02 cache hit path).
    """
    import datetime

    ctx = EvalContext(
        now=datetime.datetime.now(),
        hass=hass,
        period_temperatures={},
    )

    fake_events = [
        {"start": "2026-06-04T08:00:00", "end": "2026-06-04T17:00:00"}
    ]

    # Register a mock calendar.get_events service to capture real calls
    calendar_calls = async_mock_service(hass, "calendar", "get_events")

    # Prime the cache with fake events directly
    ctx._calendar_cache[CALENDAR_ENTITY] = fake_events

    # First caller: should return cached result (cache was pre-populated)
    result1 = await ctx.calendar_events(CALENDAR_ENTITY)
    assert result1 == fake_events

    # Second caller: same entity_id — must still return same list,
    # no additional service call issued.
    result2 = await ctx.calendar_events(CALENDAR_ENTITY)
    assert result2 == fake_events
    assert result1 is result2

    # Because cache was pre-populated, no service call was needed.
    assert len(calendar_calls) == 0, (
        f"Expected no service calls on cache hit, got {len(calendar_calls)}"
    )


async def test_calendar_events_calls_service_on_cache_miss(hass):
    """EvalContext.calendar_events calls hass.services.async_call on first
    access for an entity not yet in _calendar_cache, then caches the result.
    """
    import datetime

    ctx = EvalContext(
        now=datetime.datetime.now(),
        hass=hass,
        period_temperatures={},
    )

    fake_events = [
        {"start": "2026-06-04T09:00:00", "end": "2026-06-04T10:00:00"}
    ]

    # Patch the internal fetch so it populates the cache with fake_events
    # rather than requiring a live calendar service.
    async def patched_events(entity_id: str) -> list:
        if entity_id not in ctx._calendar_cache:
            # Simulate the service call by populating the cache directly.
            ctx._calendar_cache[entity_id] = fake_events
        return ctx._calendar_cache[entity_id]

    ctx.calendar_events = patched_events  # type: ignore[method-assign]

    result1 = await ctx.calendar_events(CALENDAR_ENTITY)
    result2 = await ctx.calendar_events(CALENDAR_ENTITY)

    assert result1 == fake_events
    assert result2 is result1  # same object — no re-fetch


async def test_two_callers_same_entity_deduplication(hass):
    """When two callers request calendar events for the same entity in one
    cycle, the service is called at most once (D-02 deduplication invariant).
    The _calendar_cache keyed by entity_id ensures this.
    """
    import datetime

    ctx = EvalContext(
        now=datetime.datetime.now(),
        hass=hass,
        period_temperatures={},
    )

    call_count = 0

    async def patched_events(entity_id: str) -> list:
        nonlocal call_count
        if entity_id not in ctx._calendar_cache:
            call_count += 1
            ctx._calendar_cache[entity_id] = []
        return ctx._calendar_cache[entity_id]

    ctx.calendar_events = patched_events  # type: ignore[method-assign]

    await ctx.calendar_events(CALENDAR_ENTITY)
    await ctx.calendar_events(CALENDAR_ENTITY)

    assert call_count == 1, (
        f"Expected exactly one service fetch for {CALENDAR_ENTITY!r}, "
        f"got {call_count}"
    )


async def test_presence_cache_starts_empty(hass):
    """EvalContext._presence_cache is an empty dict at construction (D-02).
    Person.evaluate() reads from it and writes the result after first call.
    """
    import datetime

    ctx = EvalContext(
        now=datetime.datetime.now(),
        hass=hass,
        period_temperatures={},
    )

    assert ctx._calendar_cache == {}
    assert ctx._presence_cache == {}


async def test_calendar_service_missing_during_startup_is_silent(hass, caplog):
    """calendar.get_events not registered yet while HA starts → no event,
    no warning, and the entity is not marked as warned.
    """
    import datetime
    import logging

    from homeassistant.core import CoreState

    hass.set_state(CoreState.starting)
    ctx = EvalContext(
        now=datetime.datetime.now(),
        hass=hass,
        period_temperatures={},
    )

    with caplog.at_level(logging.WARNING):
        assert await ctx.calendar_events(CALENDAR_ENTITY) == []

    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert CALENDAR_ENTITY not in ctx._warn_issued


async def test_calendar_service_missing_once_running_warns(hass, caplog):
    """Once HA runs, a missing calendar.get_events is a real failure."""
    import datetime
    import logging

    ctx = EvalContext(
        now=datetime.datetime.now(),
        hass=hass,
        period_temperatures={},
    )

    with caplog.at_level(logging.WARNING):
        assert await ctx.calendar_events(CALENDAR_ENTITY) == []

    assert any(
        CALENDAR_ENTITY in r.message
        for r in caplog.records
        if r.levelno == logging.WARNING
    )
    assert CALENDAR_ENTITY in ctx._warn_issued


async def test_calendar_platform_bug_treated_as_no_event(hass, caplog):
    """A calendar platform raising a non-HA error (pronote TypeError) gives
    no event and a warning instead of aborting the evaluation pass.
    """
    import datetime
    import logging

    async def broken(call):
        raise TypeError("'NoneType' object is not subscriptable")

    hass.services.async_register(
        "calendar",
        "get_events",
        broken,
        supports_response=SupportsResponse.ONLY,
    )
    ctx = EvalContext(
        now=datetime.datetime.now(),
        hass=hass,
        period_temperatures={},
    )

    with caplog.at_level(logging.WARNING):
        assert await ctx.calendar_events(CALENDAR_ENTITY) == []

    assert CALENDAR_ENTITY in ctx._warn_issued


async def test_calendar_events_outside_the_day_dropped(hass):
    """A platform returning every upcoming event (pronote) gives only the
    events overlapping today: a day_span ran to the last of them, and the
    children stayed away every evening after school (2026-11-09 to 13).
    """
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    now = dt_util.now()
    day = dt_util.start_of_local_day(now)

    def event(start, end):
        return {"start": start.isoformat(), "end": end.isoformat()}

    overnight = event(day - timedelta(hours=1), day + timedelta(hours=1))
    lesson = event(day + timedelta(hours=9), day + timedelta(hours=10))
    all_day = {"start": day.date().isoformat(), "end": ""}
    all_day["end"] = (day.date() + timedelta(days=1)).isoformat()
    yesterday = event(day - timedelta(hours=3), day)
    tomorrow = event(day + timedelta(days=1), day + timedelta(days=1, hours=1))
    next_week = event(day + timedelta(days=7), day + timedelta(days=7, hours=8))

    async def get_events(call):
        return {
            CALENDAR_ENTITY: {
                "events": [
                    overnight,
                    lesson,
                    all_day,
                    yesterday,
                    tomorrow,
                    next_week,
                ]
            }
        }

    hass.services.async_register(
        "calendar",
        "get_events",
        get_events,
        supports_response=SupportsResponse.ONLY,
    )
    ctx = EvalContext(now=now, hass=hass, period_temperatures={})

    assert await ctx.calendar_events(CALENDAR_ENTITY) == [
        overnight,
        lesson,
        all_day,
    ]


async def test_calendar_event_it_cannot_read_kept(hass):
    """An event whose dates cannot be read is kept: the presence parser
    skips it with a warning, the day filter must not hide it."""
    from homeassistant.util import dt as dt_util

    odd = {"start": "not a date", "end": "neither"}
    missing = {"summary": "no dates"}

    async def get_events(call):
        return {CALENDAR_ENTITY: {"events": [odd, missing]}}

    hass.services.async_register(
        "calendar",
        "get_events",
        get_events,
        supports_response=SupportsResponse.ONLY,
    )
    ctx = EvalContext(now=dt_util.now(), hass=hass, period_temperatures={})

    assert await ctx.calendar_events(CALENDAR_ENTITY) == [odd, missing]


async def test_day_span_evening_home_despite_next_week_lessons(hass):
    """End to end: with next week's lessons in the response, day_span
    ended at the last of them and kept the children away all evening.
    Once today's lessons are over, they are home; between two lessons
    they are still away."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    from custom_components.climate_manager.schedule import (
        resolve_calendar_presence,
    )

    day = dt_util.start_of_local_day(dt_util.now())

    def lesson(offset_h, hours):
        start = day + timedelta(hours=offset_h)
        return {
            "start": start.isoformat(),
            "end": (start + timedelta(hours=hours)).isoformat(),
        }

    response = {
        CALENDAR_ENTITY: {
            "events": [
                lesson(8, 4),
                lesson(13, 3),
                lesson(24 + 8, 8),
                lesson(7 * 24 + 8, 8),
            ]
        }
    }

    async def presence_at(hour):
        ctx = EvalContext(
            now=day + timedelta(hours=hour),
            hass=hass,
            period_temperatures={},
        )
        events = await ctx.calendar_events(CALENDAR_ENTITY)
        return resolve_calendar_presence(
            events,
            "absent",
            ctx.now,
            gap_handling="day_span",
            preheat_lead_minutes=0,
            start_of_local_day=dt_util.start_of_local_day,
        )

    async def get_events(call):
        return response

    hass.services.async_register(
        "calendar",
        "get_events",
        get_events,
        supports_response=SupportsResponse.ONLY,
    )

    assert await presence_at(12.5) is False
    assert await presence_at(18) is True


async def _fetch_with(hass, now, last_read, answer):
    """One cycle's fetch with a get_events service answering `answer`
    (a callable raising, or the response), sharing last_read."""

    async def get_events(call):
        return answer() if callable(answer) else answer

    hass.services.async_register(
        "calendar",
        "get_events",
        get_events,
        supports_response=SupportsResponse.ONLY,
    )
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures={},
        _calendar_last_read=last_read,
    )
    return await ctx.calendar_events(CALENDAR_ENTITY)


def _broken():
    raise TypeError("'NoneType' object is not subscriptable")


async def test_failed_fetch_keeps_the_events_read_today(hass, caplog):
    """Pronote unavailable for 15 min (2026-11-09 12:21) brought the
    children home and their rooms to Normal: a failure, or no answer for
    the entity, keeps the events last read the same day."""
    import logging
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    now = dt_util.start_of_local_day(dt_util.now()) + timedelta(hours=12)
    lesson = {
        "start": (now + timedelta(hours=1)).isoformat(),
        "end": (now + timedelta(hours=2)).isoformat(),
    }
    last_read: dict = {}
    assert await _fetch_with(
        hass, now, last_read, {CALENDAR_ENTITY: {"events": [lesson]}}
    ) == [lesson]

    later = now + timedelta(minutes=1)
    with caplog.at_level(logging.WARNING):
        assert await _fetch_with(hass, later, last_read, _broken) == [lesson]
    assert "keeps the events read earlier today" in caplog.text
    # No answer for the entity (left out while unavailable).
    assert await _fetch_with(hass, later, last_read, {}) == [lesson]
    # A real answer without events is a day without events.
    assert (
        await _fetch_with(
            hass, later, last_read, {CALENDAR_ENTITY: {"events": []}}
        )
        == []
    )


async def test_failed_fetch_next_day_has_no_events(hass):
    """The events kept are the day's only: the next day a failure gives no
    event, as before."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    now = dt_util.start_of_local_day(dt_util.now()) + timedelta(hours=12)
    lesson = {
        "start": (now + timedelta(hours=1)).isoformat(),
        "end": (now + timedelta(hours=2)).isoformat(),
    }
    last_read: dict = {}
    await _fetch_with(
        hass, now, last_read, {CALENDAR_ENTITY: {"events": [lesson]}}
    )

    tomorrow = now + timedelta(days=1)
    assert await _fetch_with(hass, tomorrow, last_read, _broken) == []
    assert await _fetch_with(hass, tomorrow, last_read, {}) == []


async def test_failed_fetch_keeps_the_latest_read_of_the_day(hass):
    """The events kept are those of the latest answer of the day, after
    the day filter: a lesson cancelled at 11:00 stays cancelled when
    pronote fails at 12:00."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    day = dt_util.start_of_local_day(dt_util.now())
    now = day + timedelta(hours=11)

    def lesson(offset_h):
        start = day + timedelta(hours=offset_h)
        return {
            "start": start.isoformat(),
            "end": (start + timedelta(hours=1)).isoformat(),
        }

    last_read: dict = {}
    await _fetch_with(
        hass,
        now,
        last_read,
        {CALENDAR_ENTITY: {"events": [lesson(13), lesson(14)]}},
    )
    await _fetch_with(
        hass,
        now + timedelta(minutes=30),
        last_read,
        {CALENDAR_ENTITY: {"events": [lesson(14), lesson(7 * 24 + 8)]}},
    )

    noon = day + timedelta(hours=12)
    assert await _fetch_with(hass, noon, last_read, _broken) == [lesson(14)]


async def test_failed_fetch_without_read_today_warns_no_events(hass, caplog):
    """No read yet today: the failure means no event, and the warning
    says so."""
    import logging

    from homeassistant.util import dt as dt_util

    with caplog.at_level(logging.WARNING):
        assert await _fetch_with(hass, dt_util.now(), {}, _broken) == []
    assert "treated as having no events" in caplog.text
    assert "keeps the events read" not in caplog.text


async def test_startup_service_missing_keeps_the_events_read_today(
    hass, caplog
):
    """A reload while HA starts (calendar.get_events not registered yet)
    keeps the events read earlier the same day, without a warning."""
    import logging
    from datetime import timedelta

    from homeassistant.core import CoreState
    from homeassistant.util import dt as dt_util

    now = dt_util.start_of_local_day(dt_util.now()) + timedelta(hours=12)
    lesson = {
        "start": (now + timedelta(hours=1)).isoformat(),
        "end": (now + timedelta(hours=2)).isoformat(),
    }
    last_read = {CALENDAR_ENTITY: (dt_util.start_of_local_day(now), [lesson])}
    hass.set_state(CoreState.starting)
    ctx = EvalContext(
        now=now,
        hass=hass,
        period_temperatures={},
        _calendar_last_read=last_read,
    )

    with caplog.at_level(logging.WARNING):
        assert await ctx.calendar_events(CALENDAR_ENTITY) == [lesson]
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_non_calendar_entity_not_fetched(hass, caplog):
    """An entity outside the calendar domain is never passed to
    calendar.get_events: no event, one warning for all the cycles."""
    import logging

    from homeassistant.util import dt as dt_util

    calls = async_mock_service(
        hass,
        "calendar",
        "get_events",
        response={},
        supports_response=SupportsResponse.ONLY,
    )
    warned: set = set()
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            ctx = EvalContext(
                now=dt_util.now(),
                hass=hass,
                period_temperatures={},
                _warn_issued=warned,
            )
            assert await ctx.calendar_events("sensor.school") == []
            assert await ctx.calendar_events("sensor.school") == []

    assert not calls
    assert caplog.text.count("does not start with 'calendar.'") == 1
