// The app's HTTP helper (load test 29 Dec 2026): time limit, plain busy message, one delayed retry for reads only.
import test from "node:test";
import assert from "node:assert/strict";
import { BusyError, request, retryAfterSeconds, TimeoutError } from "../src/http.ts";

const res = (status, body = {}, headers = {}) => new Response(body === null ? "" : JSON.stringify(body), { status, headers });
const scripted = (...answers) => {
  const calls = [];
  const fetchFn = async (url, init) => { calls.push({ url, init }); const a = answers.shift(); return typeof a === "function" ? a(init) : a; };
  return { fetchFn, calls };
};
const noWait = { sleep: async () => {}, random: () => 1 };

test("a normal answer is passed through with its parsed body", async () => {
  const { fetchFn } = scripted(res(200, { days: [1, 2] }));
  const r = await request("http://x/public/outlook", {}, { fetchFn, ...noWait });
  assert.equal(r.status, 200);
  assert.deepEqual(r.body, { days: [1, 2] });
});

test("an empty or non-JSON body becomes {} (as before)", async () => {
  const { fetchFn } = scripted(new Response("not json", { status: 500 }));
  const r = await request("http://x/a", {}, { fetchFn, ...noWait });
  assert.equal(r.ok, false);
  assert.deepEqual(r.body, {});
});

test("a busy read waits as asked (capped at 10 s) and is tried once more", async () => {
  const waits = [];
  const { fetchFn, calls } = scripted(res(503, { error: "busy" }, { "Retry-After": "30" }), res(200, { ok: 1 }));
  const r = await request("http://x/public/outlook", {}, { fetchFn, sleep: async (ms) => { waits.push(ms); }, random: () => 1 });
  assert.equal(r.status, 200);
  assert.equal(calls.length, 2);
  assert.deepEqual(waits, [10_000]);
});

test("the wait has jitter so phones do not all come back together", async () => {
  const waits = [];
  const { fetchFn } = scripted(res(503, {}, { "Retry-After": "4" }), res(200));
  await request("http://x/a", {}, { fetchFn, sleep: async (ms) => { waits.push(ms); }, random: () => 0 });
  assert.deepEqual(waits, [2_000]);                         // half of the 4 s asked for
});

test("still busy after the retry: a plain busy message, not 'Server error 503'", async () => {
  const { fetchFn, calls } = scripted(res(503, {}, { "Retry-After": "30" }), res(503, {}, { "Retry-After": "30" }));
  await assert.rejects(request("http://x/a", {}, { fetchFn, ...noWait }), (e) =>
    e instanceof BusyError && /busy/.test(e.message) && e.retryAfterSeconds === 30);
  assert.equal(calls.length, 2);
});

test("a send is never repeated automatically", async () => {
  const { fetchFn, calls } = scripted(res(503, {}, { "Retry-After": "30" }));
  await assert.rejects(request("http://x/public/reports", { method: "POST", body: "{}" }, { fetchFn, ...noWait }), BusyError);
  assert.equal(calls.length, 1);
});

test("a server that never answers hits the time limit", async () => {
  const { fetchFn } = scripted((init) => new Promise((_, fail) =>
    init.signal.addEventListener("abort", () => fail(new DOMException("aborted", "AbortError")))));
  await assert.rejects(request("http://x/a", {}, { fetchFn, timeoutMs: 50, ...noWait }), TimeoutError);
});

test("other network errors are passed on unchanged", async () => {
  const { fetchFn } = scripted(() => Promise.reject(new TypeError("Network request failed")));
  await assert.rejects(request("http://x/a", {}, { fetchFn, ...noWait }), (e) => e instanceof TypeError);
});

test("Retry-After in seconds; anything else falls back to 30", () => {
  assert.equal(retryAfterSeconds("12"), 12);
  assert.equal(retryAfterSeconds(null), 30);
  assert.equal(retryAfterSeconds("Wed, 21 Oct 2026 07:28:00 GMT"), 30);
});
