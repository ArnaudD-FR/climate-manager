// SPDX-License-Identifier: MIT
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  NEW_CALENDAR,
  assignCalendar,
  calendarsToRestore,
  calendarSummary,
  newCalendarId,
  presencePeriod,
} from "./calendars.js";
import type { Calendar, DailyProgram } from "./types.js";

const school: Calendar = {
  name: "School",
  entity_id: "calendar.school",
  event_means: "absent",
};

test("only a calendar period names a calendar", () => {
  assert.deepEqual(presencePeriod("08:00", "calendar", "a"), {
    start: "08:00",
    state: "calendar",
    calendar_id: "a",
  });
  assert.deepEqual(presencePeriod("08:00", "present", "a"), {
    start: "08:00",
    state: "present",
  });
});

test("the placeholder gets the new id, other periods are kept", () => {
  const periods = [
    presencePeriod("00:00", "calendar", "a"),
    presencePeriod("08:00", "calendar", NEW_CALENDAR),
  ];
  assert.deepEqual(assignCalendar(periods, "b"), [
    periods[0],
    presencePeriod("08:00", "calendar", "b"),
  ]);
});

test("a removed calendar still seen is restored", () => {
  const program = {
    mon: [
      presencePeriod("00:00", "calendar", "gone"),
      presencePeriod("08:00", "calendar", "kept"),
      presencePeriod("12:00", "calendar", "unknown"),
    ],
  } as unknown as DailyProgram;
  assert.deepEqual(
    calendarsToRestore(
      program,
      { kept: school },
      { gone: school, kept: school },
    ),
    { gone: school },
  );
});

test("ids differ", () => {
  assert.notEqual(newCalendarId(), newCalendarId());
});

test("the summary tells apart calendars on one entity", () => {
  assert.equal(
    calendarSummary(school),
    "absent during events · Return home between events",
  );
  assert.equal(
    calendarSummary({
      ...school,
      event_means: "present",
      gap_handling: "threshold",
      gap_threshold_minutes: 45,
    }),
    "present during events · " + "Return home in long gaps only (over 45 min)",
  );
});
