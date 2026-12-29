/**
 * HTTP for the app (load test 29 Dec 2026, reports/load_10k): every request has a time limit, a busy server (503)
 * gets a plain message instead of "Server error 503", and a read (GET) is tried once more after the wait the server
 * asks for (Retry-After, at most 10 s, with jitter so phones don't all come back at the same moment). Sends (reports,
 * questions, alarm sign-ups) are never repeated automatically: the person decides whether to send again.
 */

export class BusyError extends Error {
  retryAfterSeconds: number;
  constructor(retryAfterSeconds: number) {
    super("The GROUND service is busy right now. Please try again in a minute.");
    this.name = "BusyError";
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export class TimeoutError extends Error {
  constructor() {
    super("The GROUND server took too long to answer. Check your connection and try again.");
    this.name = "TimeoutError";
  }
}

export interface HttpResult {
  status: number;
  ok: boolean;
  /** The parsed JSON body, or {} when there is none or it is not JSON. */
  body: unknown;
}

export interface HttpOptions {
  timeoutMs?: number;
  maxRetryWaitMs?: number;
  fetchFn?: typeof fetch;
  sleep?: (ms: number) => Promise<void>;
  random?: () => number;
}

export const DEFAULT_TIMEOUT_MS = 20_000;
export const MAX_RETRY_WAIT_MS = 10_000;

/** Seconds from a Retry-After header (seconds form; dates and junk fall back to 30). */
export function retryAfterSeconds(h: string | null): number {
  const n = h === null ? NaN : Number(h.trim());
  return Number.isFinite(n) && n >= 0 ? n : 30;
}

async function once(url: string, init: RequestInit, o: HttpOptions): Promise<HttpResult & { retryAfter: number }> {
  const f = o.fetchFn ?? fetch;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), o.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  try {
    const r = await f(url, { ...init, signal: ctrl.signal });
    const text = await r.text();                       // the body is read inside the time limit too
    let body: unknown = {};
    try { body = text ? JSON.parse(text) : {}; } catch { body = {}; }
    return { status: r.status, ok: r.ok, body, retryAfter: retryAfterSeconds(r.headers.get("Retry-After")) };
  } catch (e) {
    if (ctrl.signal.aborted) throw new TimeoutError();
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

export async function request(url: string, init: RequestInit = {}, o: HttpOptions = {}): Promise<HttpResult> {
  const read = (init.method ?? "GET").toUpperCase() === "GET";
  const sleep = o.sleep ?? ((ms: number) => new Promise<void>((done) => setTimeout(done, ms)));
  const random = o.random ?? Math.random;
  for (let attempt = 0; ; attempt++) {
    const r = await once(url, init, o);
    if (r.status !== 503) return { status: r.status, ok: r.ok, body: r.body };
    if (!read || attempt >= 1) throw new BusyError(r.retryAfter);
    const wait = Math.min(r.retryAfter * 1000, o.maxRetryWaitMs ?? MAX_RETRY_WAIT_MS);
    await sleep(wait * (0.5 + 0.5 * random()));
  }
}
