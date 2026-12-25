// QA D-17: dashboard unit tests (react-scripts test, no extra packages).
import { api, ApiError } from "./api";

type Call = { url: string; init?: RequestInit };
let calls: Call[] = [];
const reply = (status: number, body?: unknown) =>
  jest.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return {
      ok: status >= 200 && status < 300, status, statusText: `status ${status}`,
      json: async () => { if (body === undefined) throw new Error("no body"); return body; },
    } as Response;
  });

beforeEach(() => { calls = []; });

test("login posts JSON to /api/auth/login with same-origin cookies", async () => {
  global.fetch = reply(200, { username: "op", role: "operator" }) as unknown as typeof fetch;
  const u = await api.login("op", "secret");
  expect(u.role).toBe("operator");
  expect(calls[0].url).toBe("/api/auth/login");
  expect(calls[0].init?.method).toBe("POST");
  expect(calls[0].init?.credentials).toBe("same-origin");
  expect(JSON.parse(String(calls[0].init?.body))).toEqual({ username: "op", password: "secret" });
});

test("server errors become ApiError with the status and the server's message", async () => {
  global.fetch = reply(409, { error: "this report has already been reviewed" }) as unknown as typeof fetch;
  await expect(api.reviewReport("x", "accept", "ok")).rejects.toMatchObject({ status: 409, message: "this report has already been reviewed" });
  global.fetch = reply(429) as unknown as typeof fetch;
  const e = await api.login("op", "bad").catch((x) => x);
  expect(e).toBeInstanceOf(ApiError);
  expect(e.status).toBe(429);
});

test("204 No Content (sign-out) resolves without reading a body", async () => {
  global.fetch = reply(204) as unknown as typeof fetch;
  await expect(api.logout()).resolves.toBeUndefined();
  expect(calls[0].url).toBe("/api/auth/logout");
});

test("query strings for predictions and warnings", async () => {
  global.fetch = reply(200, { meta: {}, data: [] }) as unknown as typeof fetch;
  await api.predictions("heat");
  await api.warnings();
  await api.warnings("draft");
  expect(calls.map((c) => c.url)).toEqual(["/api/predictions?hazard=heat", "/api/warnings", "/api/warnings?status=draft"]);
});
