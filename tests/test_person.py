# SPDX-License-Identifier: MIT
"""Tests for person.py — Person/PersonMode presence evaluation + log emission.

Scenarios:
- Person.evaluate(ctx) emits one INFO record matching
  `presence | person=%s home=%s reason=%s` on a _last_home flip (OBS-01, D-05).
- No log emitted on repeated same value (anti-spam via _last_home, D-10).
- reason field is the mode name only per D-08:
  scheduled / ha / calendar / force_present / force_absent.
- Short-name strip (D-01): person.alice → person=alice in log output.
- Second evaluate() call on the same cycle returns the cached value from
  ctx._presence_cache without re-running the mode (D-02, D-05).
"""

import logging


from custom_components.climate_manager.person import (
    Person,
    PersonModeForceAbsent,
    PersonModeForcePresent,
)


PERSON_LOGGER = "custom_components.climate_manager.person"


def test_person_evaluate_emits_info_on_home_flip(caplog):
    """Person.evaluate emits one INFO record on _last_home flip (OBS-01).
    Format: `presence | person=<name> home=<bool> reason=<source>`
    """
    person = Person(person_id="person.alice")
    # _last_home starts None — first evaluate always logs.

    # Set up a ForcePresent mode (always returns True).
    mode = PersonModeForcePresent(person)
    person._mode = mode

    import datetime
    from unittest.mock import MagicMock

    ctx = MagicMock()
    ctx._presence_cache = {}
    ctx.now = datetime.datetime.now()

    with caplog.at_level(logging.INFO, logger=PERSON_LOGGER):
        person.evaluate_sync(ctx)

    records = [r for r in caplog.records if r.name == PERSON_LOGGER]
    assert len(records) == 1, (
        f"Expected exactly one INFO record on first evaluate, "
        f"got {len(records)}: {[r.getMessage() for r in records]}"
    )
    msg = records[0].getMessage()
    assert "presence | person=" in msg
    assert "home=" in msg
    assert "reason=" in msg
    # D-01: person.alice → alice
    assert "person=alice" in msg
    assert "home=True" in msg
    # D-08: reason is mode name only
    assert "reason=force_present" in msg


def test_person_no_log_on_same_home_value(caplog):
    """Anti-spam (D-10): repeated evaluate with same _last_home value emits
    no additional INFO record.
    """
    person = Person(person_id="person.bob")
    person._last_home = True  # already logged as home=True

    mode = PersonModeForcePresent(person)
    person._mode = mode

    import datetime
    from unittest.mock import MagicMock

    ctx = MagicMock()
    ctx._presence_cache = {}
    ctx.now = datetime.datetime.now()

    with caplog.at_level(logging.INFO, logger=PERSON_LOGGER):
        person.evaluate_sync(ctx)

    records = [r for r in caplog.records if r.name == PERSON_LOGGER]
    assert len(records) == 0, (
        f"Expected no log on repeated same value, got: "
        f"{[r.getMessage() for r in records]}"
    )


def test_person_name_strip_d01(caplog):
    """D-01: person.alice logs as person=alice, not person=person.alice."""
    person = Person(person_id="person.alice")
    mode = PersonModeForceAbsent(person)
    person._mode = mode

    import datetime
    from unittest.mock import MagicMock

    ctx = MagicMock()
    ctx._presence_cache = {}
    ctx.now = datetime.datetime.now()

    with caplog.at_level(logging.INFO, logger=PERSON_LOGGER):
        person.evaluate_sync(ctx)

    records = [r for r in caplog.records if r.name == PERSON_LOGGER]
    assert records, "Expected at least one INFO record"
    msg = records[0].getMessage()
    assert "person=alice" in msg, (
        f"Expected D-01 short name 'person=alice', got: {msg!r}"
    )
    assert "person=person.alice" not in msg


def test_person_reason_is_mode_name_only(caplog):
    """D-08: reason field is the mode name only — no extra detail.
    Accepted values: scheduled / ha / calendar / force_present / force_absent.
    """
    for mode_cls, expected_reason in [
        (PersonModeForcePresent, "force_present"),
        (PersonModeForceAbsent, "force_absent"),
    ]:
        person = Person(person_id="person.charlie")
        person._mode = mode_cls(person)

        import datetime
        from unittest.mock import MagicMock

        ctx = MagicMock()
        ctx._presence_cache = {}
        ctx.now = datetime.datetime.now()

        caplog.clear()
        with caplog.at_level(logging.INFO, logger=PERSON_LOGGER):
            person.evaluate_sync(ctx)

        records = [r for r in caplog.records if r.name == PERSON_LOGGER]
        if records:
            msg = records[0].getMessage()
            assert f"reason={expected_reason}" in msg, (
                f"Expected 'reason={expected_reason}' in {msg!r}"
            )


def test_person_presence_cache_dedup(caplog):
    """Person.evaluate returns cached value from ctx._presence_cache on second
    call without re-running the mode (D-02 / D-05 invariant).
    """
    person = Person(person_id="person.dana")
    mode = PersonModeForcePresent(person)
    person._mode = mode

    import datetime
    from unittest.mock import MagicMock

    ctx = MagicMock()
    ctx._presence_cache = {}
    ctx.now = datetime.datetime.now()

    # First call: populates the cache.
    result1 = person.evaluate_sync(ctx)
    assert result1 is True
    assert "person.dana" in ctx._presence_cache

    # Patch mode.is_present to a sentinel that should NOT be called on cache hit.
    call_count = 0

    def counting_is_present(c):
        nonlocal call_count
        call_count += 1
        return True

    mode.is_present = counting_is_present  # type: ignore[method-assign]

    # Second call: must return cached value without calling is_present.
    result2 = person.evaluate_sync(ctx)
    assert result2 is True
    assert call_count == 0, (
        f"Expected mode.is_present NOT to be called on cache hit, "
        f"called {call_count} times"
    )


# ---------------------------------------------------------------------------
# Dated presence / absence periods
# ---------------------------------------------------------------------------


def _period_ctx(periods, now):
    from unittest.mock import MagicMock

    ctx = MagicMock()
    ctx._presence_cache = {}
    ctx.now = now
    ctx.presence_periods = periods
    return ctx


def test_absence_period_overrides_force_present(caplog):
    """A period covering the person wins over the mode, logged with the
    period kind as reason."""
    import datetime

    person = Person(person_id="person.alice")
    person._mode = PersonModeForcePresent(person)
    trip = {
        "id": "trip",
        "kind": "absent",
        "start": "2026-11-05T08:00",
        "end": "2026-11-12T18:30",
    }
    ctx = _period_ctx([trip], datetime.datetime(2026, 11, 8, 12, 0))

    with caplog.at_level(logging.INFO, logger=PERSON_LOGGER):
        assert person.evaluate_sync(ctx) is False

    messages = [r.getMessage() for r in caplog.records]
    assert any("home=False reason=absent_period" in m for m in messages)


def test_presence_period_of_another_person_is_ignored():
    import datetime

    person = Person(person_id="person.alice")
    person._mode = PersonModeForceAbsent(person)
    stay = {
        "id": "stay",
        "kind": "present",
        "start": "2026-11-05T08:00",
        "end": "2026-11-12T18:30",
        "person_ids": ["person.bob"],
    }
    ctx = _period_ctx([stay], datetime.datetime(2026, 11, 8, 12, 0))
    assert person.evaluate_sync(ctx) is False

    bob = Person(person_id="person.bob")
    bob._mode = PersonModeForceAbsent(bob)
    ctx = _period_ctx([stay], datetime.datetime(2026, 11, 8, 12, 0))
    assert bob.evaluate_sync(ctx) is True


def test_mode_takes_over_at_the_return():
    import datetime

    person = Person(person_id="person.alice")
    person._mode = PersonModeForcePresent(person)
    trip = {
        "id": "trip",
        "kind": "absent",
        "start": "2026-11-05T08:00",
        "end": "2026-11-12T18:30",
    }
    ctx = _period_ctx([trip], datetime.datetime(2026, 11, 12, 18, 30))
    assert person.evaluate_sync(ctx) is True


# ---------------------------------------------------------------------------
# User mode change and schedule shapes (coverage review 2026-11-14)
# ---------------------------------------------------------------------------


def test_change_mode_logs_and_logs_the_next_presence(caplog):
    """A mode set from the panel: logged as a user change, and the next
    evaluation logs the presence even when it did not flip."""
    import datetime

    person = Person(person_id="person.alice", person_config={"mode": "ha"})
    person._last_home = True

    with caplog.at_level(logging.INFO, logger=PERSON_LOGGER):
        person.change_mode("force_present")
        assert person.evaluate_sync(
            _period_ctx([], datetime.datetime(2026, 11, 8, 12, 0))
        )

    messages = [r.getMessage() for r in caplog.records]
    assert "presence | person=alice mode=ha→force_present reason=user" in (
        messages
    )
    assert "presence | person=alice home=True reason=force_present" in (
        messages
    )


def test_change_mode_to_an_unknown_mode_is_ignored(caplog):
    person = Person(person_id="person.alice", person_config={"mode": "ha"})
    mode = person._mode
    person._last_home = True

    with caplog.at_level(logging.WARNING, logger=PERSON_LOGGER):
        person.change_mode("teleported")

    assert person._mode is mode
    assert person._last_home is True
    assert "ignoring change_mode" in caplog.text


def test_scheduled_mode_skips_odd_shapes_and_slots_without_calendar():
    """The calendar pre-fetch walks every week: a malformed one (here the
    inactive week), a malformed day, or a calendar slot without its
    entity fetch nothing, and today's presence still resolves."""
    import datetime
    from unittest.mock import AsyncMock

    config = {
        "mode": "scheduled",
        "schedule_type": "even_odd",
        "schedule_even": "not a week",
        "schedule_odd": {
            "sun": [{"start": "00:00", "state": "present"}],
            "mon": "not a day",
            "tue": [{"start": "00:00", "state": "calendar"}],
        },
    }
    person = Person(person_id="person.alice", person_config=config)
    # Sunday of ISO week 45: the odd week.
    ctx = _period_ctx([], datetime.datetime(2026, 11, 8, 12, 0))
    ctx.calendar_events = AsyncMock(return_value=[])

    assert person.evaluate_sync(ctx) is True
    ctx.calendar_events.assert_not_called()
