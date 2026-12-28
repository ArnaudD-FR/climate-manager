import { test } from "node:test";
import assert from "node:assert/strict";
import {
  historyHours,
  onHistoryHours,
  setHistoryHours,
} from "./history-range.ts";

test("a new range reaches every card, until it unsubscribes", () => {
  const first: number[] = [];
  const second: number[] = [];
  const stop = onHistoryHours((hours) => first.push(hours));
  onHistoryHours((hours) => second.push(hours));

  setHistoryHours(72);
  stop();
  setHistoryHours(6);

  assert.deepEqual(first, [72]);
  assert.deepEqual(second, [72, 6]);
  assert.equal(historyHours(), 6);
});
