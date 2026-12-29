# GROUND: 10,000-user simulation (28 Dec 2026)

Run against a **local throwaway API only**: a Release build of the current `main` (`89592a4`), Development settings, a fresh SQLite database with the demo prediction run and the real 22 Dec outlook (55 cells). The advisor ran in its offline `intent` mode, with no LLM calls. Push sending was off. **Production was not touched.** Machine: MacBook, 16 GB, on AC power.

## What each simulated user does

Each user has their own client address (`X-Forwarded-For`), so the per-client rate limits apply per user. Languages: 60% English, 25% Pidgin, 15% Yoruba. Each user picks a home cell at random. Devices: 70% Android app, 30% web app.

1. Opens the app. Outlook, map cells and warnings load at the same time.
2. Reads for 2–8 s.
3. 35% ask the chatbot. 40% of those ask a follow-up.
4. 20% turn on alerts: an Expo token on the app, the VAPID key on the web.
5. 5% send a flood report.
6. 50% refresh the outlook 10–30 s later.

Two phases:
- **Evening:** 10,000 users arrive at random over 5 minutes.
- **Spike:** 10,000 users open the app within 10 seconds, as if everyone tapped a push alert. Think times are cut to 30%.

## Results

### Evening: 10,000 users over 5 minutes, **0 errors**

| | |
|---|---|
| Requests | 42,399, all 200 |
| Sessions fully successful | 10,000 / 10,000 |
| Throughput | 123 req/s average, 192 req/s peak |
| Users active at once | up to 606 |
| Server memory / CPU | peak 181 MB, 109% of one core |
| Data served | 2.97 GB (the outlook is 194 KB per load) |

| Step | Requests | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|
| Open: outlook | 10,000 | 3.2 | 7.2 | 13.5 |
| Open: cells | 10,000 | 3.1 | 7.2 | 13.0 |
| Open: warnings | 10,000 | 3.1 | 7.8 | 13.5 |
| Ask chatbot | 3,470 | 21.1 | 32.3 | 38.3 |
| Follow-up question | 1,342 | 21.1 | 31.7 | 37.3 |
| Turn on alerts (app) | 1,457 | 4.0 | 8.5 | 154.0 |
| VAPID key (web) | 617 | 1.3 | 3.6 | 5.6 |
| Flood report | 497 | 4.8 | 8.5 | 155.0 |
| Refresh outlook | 5,016 | 3.0 | 5.8 | 10.0 |

### Spike: 10,000 users in 10 seconds, run three times

| Run | 200 | 503 (overload guard) | 500 | Could not connect | Client timeout (30 s) | Sessions fully OK | Server |
|---|---|---|---|---|---|---|---|
| 1 (after evening) | 11,825 | 5,683 | 0 | 24,999 | 0 | 1,136 | **Crashed after about 6 s: "Out of memory."** |
| 2 (fresh process) | 12,631 | 11,889 | 6 | 7,952 | 10,035 | 1,159 | Survived. Peak 373 MB, 46 threads |
| 3 (fresh process) | 18,079 | 18,479 | 261 | 5,688 | 0 | 1,820 | Survived. Peak 378 MB. 760 SQLite errors logged |

Each spike run made 42,507 requests in about 60 s, with a peak of 2,900–5,200 requests in a single second.

## Findings

1. **Normal use at this scale is fine.** 10,000 users in 5 minutes produced no errors, and the slowest 1% of requests took under 40 ms, except for occasional ~155 ms database writes.
2. **The overload guard works.** In the spike, once 32 requests were running and 200 were waiting, the rest got 503 within milliseconds. Memory stayed under 400 MB, against 685 MB before fix D-09.
3. **Crash (run 1, not seen in runs 2 and 3).** The API process exited with the .NET runtime's "Out of memory." message during the spike. Memory was about 317 MB at the last reading, on a 16 GB machine with no heap cap set, and macOS did not kill it. The cause is not confirmed. That run's monitor sampled only every 7–10 s, because the simulator itself was overloaded, so it missed the moment of the crash. The two repeat runs had an independent 4-per-second sampler and peaked at 378 MB and 46 threads. **To follow up:** run the API under `dotnet-dump`/`DOTNET_DbgEnableMiniDump=1` and repeat the spike until it crashes again.
4. **SQLite "unable to open database file" under the spike (runs 2 and 3).** This produced 6 and 261 HTTP 500s, mostly on the chatbot and alert sign-up endpoints, which read the database. It is not a per-process file limit: a separate probe held 11,000 idle connections (11,478 open files) and the server kept answering. The cause is not confirmed.
5. **No data was lost or duplicated.** After run 1, every report and alert sign-up that got a 200 was in the database: 503 reports and 1,595 subscriptions, matching the 200 counts exactly. `PRAGMA integrity_check` returned `ok`.
6. **Spike limits that come from the test, not the API:**
   - "Could not connect" errors are mostly this Mac's listen queue (`kern.ipc.somaxconn` = 128).
   - The single-process Python simulator fell up to 19 s behind during the spike. Spike timeouts and the multi-second times are therefore partly the client's own delay, so don't read them as server latency.
   - The live server is different again: Linux, behind Caddy, with 1 CPU and 887 MB. This test does not show how it would cope.

## Files

The raw `requests*.csv`, `sessions*.csv` and `*.log` files (about 69 MB) are kept on the laptop that ran the tests and are not in git (`.gitignore`). The summaries, the memory and descriptor samplers and the scripts are committed.

| File | Contents |
|---|---|
| `*/requests.csv` | One row per request: time, phase, user, client address, language, step, method, path, status, ms, bytes, error |
| `*/sessions.csv` | One row per user: language, client type, home cell, steps, successful steps (runs 2 and 3; run 1 crashed before writing it) |
| `*/resources.csv` | Simulator's 1-second samples: server RSS, CPU, active sessions, client lag |
| `run2_spike/server_sampler.csv`, `run3_spike/server_sampler.csv` | Independent 4-per-second samples: RSS, CPU, threads, connections |
| `*/server.log` | API console log, including the crash and the SQLite errors |
| `*/summary.json` | Per-step counts and percentiles (runs 2 and 3) |
| `scripts/sim.py`, `scripts/sampler.sh` | The simulator and sampler. They refuse any target other than localhost. |

---

# Investigation and fixes (29 Dec 2026)

Evidence for the root cause is in `investigation/`. Results after the fixes are in `after_fix/`. Decision: D-044 in `docs/decisions.md`.

## Root cause of the crash

1. **The request limit didn't limit connections.** The limit allowed 32 requests at once plus 200 waiting, then 503. Kestrel itself had no connection cap, and it kept idle connections open for 130 s.
2. **The spike sent about 30,000 requests in 10 s.** The server handles about 350 per second. Every waiting request held its own connection.
3. **The process hit its file-descriptor ceiling after about 12 s.** On macOS, .NET lowers its own soft limit to 10,240 (`OPEN_MAX`), even though the shell allows 1,048,576 (`investigation/rlimit.fsx`). The process levelled off at 12,544 descriptors (`investigation/fd_probe.json`).
4. **At the ceiling the server breaks, then dies.** It can't accept connections, and SQLite can't open its file ("unable to open database file", the 500s). After about 15 s of active traffic, the runtime aborted with **"Out of memory."** while using only about 340 MB (`investigation/run4_evening_then_spike/`).
   - Reproduced on purpose by `investigation/ceiling_plus_traffic.py`: 12,400 idle connections plus 16 active clients crashed the old build within 5 s.
5. **Ruled out:**
   - Memory: peak under 400 MB.
   - CPU: about 2 cores.
   - Blocking calls in request paths: none found.
   - Slow readers: 300 clients that never read didn't delay other requests (`investigation/slow_readers.py`).
   - External services: the advisor ran offline and push sending was off.

**Corrections to runs 1–3:**
- The multi-second latencies were queueing, plus the single-process simulator falling up to 13–19 s behind.
- Most connection failures came after the crash (ECONNREFUSED), or from this Mac running out of local ports (EADDRNOTAVAIL).
- `sim.py` also asked for `/public/cells`, which the app never requests, so the test was heavier than real use.

## Fixes

1. **Connection cap and shorter idle time** (`Program.cs`). Kestrel turns away connections past `Server:MaxConnections` (default 4,000) and closes idle ones after `Server:KeepAliveSeconds` (default 20). Caddy's upstream keepalive is set to 15 s in `deploy/server_setup.sh`, so Caddy never reuses a connection the API has just closed.
2. **Overload is visible:**
   - A 503 now carries `Retry-After: 30` and a JSON reason (`Public:RetryAfterSeconds`).
   - Refusals are logged: the first at once, then a count every minute (`Domain/BusyLog.cs`).
   - The app (`mobile/src/http.ts`) gives every request a 20 s limit, says "The GROUND service is busy right now" instead of "Server error 503", and retries a read once after min(Retry-After, 10 s) with jitter. It never repeats a send automatically.
3. **Less database work per request:**
   - The cached outlook checks for a new issue every 5 s instead of on every request. An import in this process is seen at once.
   - `/public/cells` is cached for 60 s.
   - `/public/warnings` is cached for 15 s. Expiry is still checked on every request, and operator or reviewer changes clear the cache.
   - The advisor reuses the cached outlook instead of rebuilding it for each question.
   - `OutlookService.Latest` reads only the two newest issues, not all of them.
4. **Test harness** (`scripts/sim_v2.py`, `scripts/local.Caddyfile`):
   - It sends only the requests the app makes, and behaves like the new app (time limit, one retry for reads).
   - Users are spread over 4 client processes.
   - It goes through a local Caddy with gzip, which shrinks the outlook from 194 KB to 8.9 KB.
   - It logs the OS error for each failure and the bytes actually sent.

Tests: .NET 118 passed (114 before, plus 4 new in `LoadFixTests.cs`); app 15 passed (6 before, plus 9 in `tests/http.test.mjs`); type check and lint clean.

## Results after the fixes (same Mac, same data)

| Test | Before | After |
|---|---|---|
| Crash reproducer: 12,400 idle connections plus traffic for 60 s | crashed within 5 s | **survived: 104,438 requests, all 200.** Peak 4,310 descriptors, 182 MB |
| Original scenario (`sim.py`, direct, evening then spike) | crashed in the spike (runs 1 and 4) | **survived.** Peak 4,328 descriptors, 250 MB; health 200 afterwards; no 500s and no SQLite errors |
| — evening | 42,399 / 42,399 OK, p99 31 ms | 42,399 / 42,399 OK, p99 9 ms |
| — spike | 11,825 OK, then crash | 30,980 OK, 1,869 × 503, 8,943 refused at the connection cap (ECONNRESET), 715 local port shortage |
| Realistic (`sim_v2.py`, through Caddy, 4 processes): evening | — | 26,600 / 26,600 OK; all 10,000 sessions OK; p50 4 ms, p95 15 ms, p99 286 ms |
| — spike: 10,000 users in 10 s | — | **25,027 OK (89.5%), 2,934 × 503, no connection failures, timeouts or 500s.** 8,772 / 10,000 sessions fully OK. 805 of 839 outlook retries succeeded. p50 1.8 s, p95 8.0 s. API: 1,144 descriptors, 167 MB. Caddy: 7,041 descriptors, 475 MB |

**What this does not show:** the live server is Linux with 1 CPU and 887 MB, which this Mac doesn't reproduce. In the realistic spike, Caddy used 475 MB holding 10,000 phone connections, which would be over half the live VM's memory. Testing on a VM of the same size is the next step before outside users arrive in large numbers.

## The same tests on .NET 10 (D-045, `after_fix/net10/`)

| Test | .NET 8 (above) | .NET 10 |
|---|---|---|
| Crash reproducer, 60 s | survived: 104,438 OK, 4,310 descriptors, 182 MB | survived: 103,871 OK, 4,328 descriptors, 192 MB |
| Heavy spike (`sim.py`, direct to the API, fresh server) | 30,980 OK; 1,869 × 503; 8,943 reset at the cap; 715 EADDRNOTAVAIL; 0 timeouts | 27,477 OK; 2,147 × 503; 3,233 reset at the cap; 3,558 EADDRNOTAVAIL; **6,092 client timeouts (30 s)**. No crash, no 500s, 4,334 descriptors, 223 MB |
| Realistic spike (`sim_v2.py`, through Caddy) | 25,027 / 27,961 OK (89.5%), 2,934 × 503, p95 8.0 s (run after the evening phase) | 26,316 / 26,329 OK, 13 × 503, 9,999 / 10,000 sessions OK, p95 93 ms (spike only, after the heavy spike) |

- **Heavy spike:** with the connection cap full, .NET 10 left more connections waiting until the client gave up, where .NET 8 reset them at once. There was one run of each, and the cause isn't known. This profile asks for about 30,000 requests in 10 s, roughly 1.5–3× what the real app would send.
- **Realistic spikes:** they ran in different orders (after the evening phase on .NET 8, spike only on .NET 10). Their difference doesn't show that either version is faster.
- **The first .NET 10 heavy spike** ran straight after the crash reproducer, while this Mac's ports were still tied up by about 12,000 closed connections. It is kept in `heavy_spike_direct_after_probe/` but is not used above.
