// Risk communication logic of the app (D-043). Run: npm test (Node's own test runner, no extra packages).
import test from "node:test";
import assert from "node:assert/strict";
import { alarmCategory, alarming, alertsFor, relativeDay, riskOf, summarise } from "../src/outlook.ts";

const L = (o) => ({ cellId: "c", hazard: "flood", date: "2026-12-26", level: "watch", previous: null, probability: 0.03,
  confidence: "final", leadDays: 1, operatorWarning: false, risk: "none", ...o });

test("a level without a category is unavailable, never none", () => {
  assert.equal(riskOf(L({ risk: undefined })), "unavailable");
  assert.equal(riskOf(undefined), "unavailable");
});

test("negligible and low never alarm; moderate and above do", () => {
  assert.equal(alarming(L({ risk: "none", level: "yellow" })), false);
  assert.equal(alarming(L({ risk: "low" })), false);
  assert.equal(alarming(L({ risk: "moderate" })), true);
  assert.equal(alarming(L({ risk: "very_high" })), true);
  assert.equal(alarming(L({ risk: "unavailable" })), false);
});

test("an operator's warning always alarms, at least as High", () => {
  assert.equal(alarmCategory(L({ risk: "none", level: "yellow", operatorWarning: true })), "high");
  assert.equal(alarmCategory(L({ risk: "low", level: "red", operatorWarning: true })), "very_high");
});

test("alerts: night before, raised, lowered, no repeats; old level names are not alarms", () => {
  const rows = (o) => [{ day: {}, flood: L(o) }];
  assert.deepEqual(alertsFor(rows({ risk: "none", level: "yellow" }), {}), []);
  const t = alertsFor(rows({ risk: "high" }), {});
  assert.equal(t[0].kind, "tomorrow"); assert.equal(t[0].level, "high");
  assert.deepEqual(alertsFor(rows({ risk: "high" }), { "final|flood|2026-12-26": "high" }), []);
  const up = alertsFor(rows({ risk: "moderate", leadDays: 4, confidence: "low" }), {});
  assert.equal(up[0].kind, "raised");
  const down = alertsFor(rows({ risk: "low", leadDays: 4, confidence: "low" }), { "flood|2026-12-26": "moderate" });
  assert.equal(down[0].kind, "lowered");
  assert.deepEqual(alertsFor(rows({ risk: "low", leadDays: 4, confidence: "low" }), { "flood|2026-12-26": "yellow" }), []);
});

test("summary: calm only when both are known and below Moderate", () => {
  assert.equal(summarise("none", "low").kind, "calm");
  assert.deepEqual(summarise("low", "moderate"), { kind: "one", elevated: ["heat"], missing: [] });
  assert.equal(summarise("high", "very_high").kind, "both");
  assert.deepEqual(summarise("none", "unavailable"), { kind: "partial", elevated: [], missing: ["heat"] });
  assert.equal(summarise("unavailable", "unavailable").kind, "unavailable");
  assert.equal(summarise("moderate", "unavailable").kind, "one");
});

test("today and tomorrow are counted in Lagos time", () => {
  const morning = new Date("2026-12-25T07:12:00Z");                  // 08:12 in Lagos
  assert.equal(relativeDay("2026-12-25", morning), "today");
  assert.equal(relativeDay("2026-12-26", morning), "tomorrow");
  assert.equal(relativeDay("2026-12-27", morning), null);
  assert.equal(relativeDay("2026-12-26", new Date("2026-12-25T23:30:00Z")), "today");   // 00:30 on the 26th in Lagos
});
