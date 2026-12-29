"""Simulate 10,000 GROUND app users against a LOCAL throwaway API (never production).

  venv/bin/python -I sim.py --base http://127.0.0.1:5099 --pid <server pid> --users 10000 --logs logs/

Phase "evening": users arrive at random over --ramp seconds and run a realistic session with think time.
Phase "spike":   the same number of users open the app within --spike seconds (everyone tapping a push alert).
Each user has its own client address (X-Forwarded-For, trusted from loopback) so per-client limits apply per user.
"""
import argparse, asyncio, csv, json, os, random, statistics, subprocess, time
import aiohttp

LANGS = [("en", .60), ("pcm", .25), ("yo", .15)]
QUESTIONS = {
    "en": ["Will Akoka flood this week?", "Is it safe to go to Yaba tomorrow?", "What should I do before heavy rain?",
           "How hot will it be in Bariga?", "When was this outlook made?", "Will Ikeja flood?", "Which roads are flooded now?",
           "What does Yellow mean?", "Should I move my car tonight?", "Is there a heat warning?"],
    "pcm": ["Water go full Akoka this week?", "Wetin I go do before rain?", "Heat go dey Bariga?"],
    "yo": ["Ṣé omi yóò kún ní Akoka?", "Kí ni kí n ṣe kí òjò tó rọ̀?", "Ṣé ooru yóò pọ̀ ní Bariga?"],
}


def pick_lang(rng):
    x, acc = rng.random(), 0
    for l, p in LANGS:
        acc += p
        if x < acc:
            return l
    return "en"


class Log:
    def __init__(self, d):
        self.f = open(os.path.join(d, "requests.csv"), "w", newline="")
        self.w = csv.writer(self.f)
        self.w.writerow(["t_unix", "t_rel_s", "phase", "user", "client_ip", "lang", "step", "method", "path", "status", "ms", "bytes", "error"])
        self.rows = []
        self.t0 = time.time()

    def add(self, phase, u, ip, lang, step, method, path, status, ms, nbytes, err):
        t = time.time()
        r = (round(t, 3), round(t - self.t0, 3), phase, u, ip, lang, step, method, path, status, round(ms, 1), nbytes, err)
        self.w.writerow(r)
        self.rows.append(r)


async def call(s, log, phase, u, ip, lang, step, method, path, body=None):
    t0 = time.perf_counter()
    status, nbytes, err = "", 0, ""
    try:
        h = {"X-Forwarded-For": ip, "User-Agent": f"ground-sim/{step}"}
        async with s.request(method, BASE + path, json=body, headers=h) as r:
            data = await r.read()
            status, nbytes = r.status, len(data)
    except asyncio.TimeoutError:
        err = "timeout"
    except aiohttp.ClientError as e:
        oe = getattr(e, "os_error", None) or e.__cause__ or e.__context__
        en = getattr(oe, "errno", None)
        import errno as _errno
        err = type(e).__name__ + (":" + _errno.errorcode.get(en, str(en)) if en else (":" + str(e)[:40].replace(",", ";") if str(e) else ""))
    log.add(phase, u, ip, lang, step, method, path.split("?")[0] + ("?lang=" + lang if "lang=" in path else ""),
            status, (time.perf_counter() - t0) * 1000, nbytes, err)
    return status


async def session(s, log, phase, u, rng, cells, think):
    ip = f"10.{(u >> 16) & 255}.{(u >> 8) & 255}.{u & 255 or 1}" if phase == "evening" else f"11.{(u >> 16) & 255}.{(u >> 8) & 255}.{u & 255 or 1}"
    lang = pick_lang(rng)
    home = rng.choice(cells)
    app = rng.random() < .7  # 70% Android app, 30% web app
    out = {"user": u, "phase": phase, "lang": lang, "client": "app" if app else "web", "cell": home["cellId"], "steps": 0, "ok": 0}

    async def go(step, m, p, b=None):
        st = await call(s, log, phase, u, ip, lang, step, m, p, b)
        out["steps"] += 1
        out["ok"] += st == 200
        return st

    pause = lambda a, b: asyncio.sleep(rng.uniform(a, b) * think)
    # open the app: the three loads the outlook screen makes
    await asyncio.gather(go("open_outlook", "GET", f"/public/outlook?lang={lang}"), go("open_cells", "GET", "/public/cells"),
                         go("open_warnings", "GET", f"/public/warnings?lang={lang}"))
    await pause(2, 8)
    if rng.random() < .35:
        await go("ask", "POST", "/public/advisor", {"question": rng.choice(QUESTIONS[lang]), "language": lang, "cellId": home["cellId"]})
        if rng.random() < .4:
            await pause(3, 10)
            await go("ask_followup", "POST", "/public/advisor", {"question": rng.choice(QUESTIONS[lang]), "language": lang, "cellId": home["cellId"]})
    if rng.random() < .20:
        if app:
            tok = "ExponentPushToken[sim%s%06d%04d]" % (phase[0], u, rng.randrange(10000))
            await go("alerts_on", "POST", "/public/push/subscribe", {"token": tok, "cellId": home["cellId"], "language": lang})
        else:
            await go("alerts_vapid", "GET", "/public/push/vapid")
    if rng.random() < .05:
        await pause(5, 20)
        await go("report", "POST", "/public/reports", {
            "lat": home["lat"] + rng.uniform(-.002, .002), "lon": home["lon"] + rng.uniform(-.002, .002),
            "severity": rng.randint(1, 3), "hazard": "flood",
            "placeText": home["areaName"], "description": f"Simulated report {phase} user {u}: water at knee level near the junction."})
    if rng.random() < .5:
        await pause(10, 30)
        await go("refresh", "GET", f"/public/outlook?lang={lang}")
    return out


def proc_stats(pid):
    try:
        o = subprocess.check_output(["ps", "-o", "rss=,%cpu=", "-p", str(pid)]).split()
        return int(o[0]) / 1024, float(o[1])
    except Exception:
        return None, None


async def monitor(pid, d, stop, inflight):
    with open(os.path.join(d, "resources.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_unix", "server_rss_mb", "server_cpu_pct", "active_sessions", "client_loop_lag_ms"])
        while not stop.is_set():
            t = time.perf_counter()
            await asyncio.sleep(1)
            lag = (time.perf_counter() - t - 1) * 1000
            rss, cpu = proc_stats(pid)
            w.writerow([round(time.time(), 1), rss and round(rss, 1), cpu, inflight[0], round(lag, 1)])
            f.flush()


async def run_phase(name, n, window, think, cells, log, sessions, inflight, seed):
    rng0 = random.Random(seed)
    starts = sorted(rng0.uniform(0, window) for _ in range(n))
    conn = aiohttp.TCPConnector(limit=0, ttl_dns_cache=300)
    to = aiohttp.ClientTimeout(total=30)
    t0 = time.perf_counter()
    async with aiohttp.ClientSession(connector=conn, timeout=to) as s:
        async def one(u, at):
            await asyncio.sleep(max(0, at - (time.perf_counter() - t0)))
            inflight[0] += 1
            try:
                sessions.append(await session(s, log, name, u, random.Random(seed * 100000 + u), cells, think))
            finally:
                inflight[0] -= 1
        await asyncio.gather(*(one(u, at) for u, at in enumerate(starts)))
    return time.perf_counter() - t0


def summarise(log, sessions, d, meta):
    rows = log.rows
    out = {"meta": meta, "phases": {}}
    for ph in sorted({r[2] for r in rows}):
        R = [r for r in rows if r[2] == ph]
        dur = max(r[1] for r in R) - min(r[1] for r in R)
        by = {}
        for r in R:
            by.setdefault(r[6], []).append(r)
        def stats(X):
            lat = sorted(x[10] for x in X if x[9] == 200)
            q = lambda p: lat[min(len(lat) - 1, int(p * len(lat)))] if lat else None
            codes = {}
            for x in X:
                k = str(x[9] or x[12])
                codes[k] = codes.get(k, 0) + 1
            return {"requests": len(X), "ok": len(lat), "codes": codes, "p50_ms": q(.5), "p95_ms": q(.95), "p99_ms": q(.99),
                    "max_ms": lat[-1] if lat else None, "mean_ms": round(statistics.mean(lat), 1) if lat else None}
        S = [s for s in sessions if s["phase"] == ph]
        secs = {}
        for r in R:
            secs[int(r[1])] = secs.get(int(r[1]), 0) + 1
        out["phases"][ph] = {"users": len(S), "duration_s": round(dur, 1), "requests": len(R), "avg_rps": round(len(R) / dur, 1),
                             "peak_rps_1s": max(secs.values()), "sessions_all_ok": sum(s["ok"] == s["steps"] for s in S),
                             "overall": stats(R), "by_step": {k: stats(v) for k, v in sorted(by.items())},
                             "bytes_served_mb": round(sum(r[11] for r in R) / 1e6, 1)}
    with open(os.path.join(d, "sessions.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sessions[0].keys()))
        w.writeheader(); w.writerows(sessions)
    json.dump(out, open(os.path.join(d, "summary.json"), "w"), indent=1, ensure_ascii=False)
    return out


async def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True); ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--users", type=int, default=10000); ap.add_argument("--ramp", type=float, default=300)
    ap.add_argument("--spike", type=float, default=10); ap.add_argument("--logs", required=True)
    ap.add_argument("--phases", default="evening,spike")
    a = ap.parse_args()
    BASE = a.base.rstrip("/")
    assert BASE.startswith("http://127.0.0.1") or BASE.startswith("http://localhost"), "local servers only"
    os.makedirs(a.logs, exist_ok=True)
    async with aiohttp.ClientSession() as s:
        async with s.get(BASE + "/public/cells") as r:
            cells = await r.json()
    log, sessions, inflight, stop = Log(a.logs), [], [0], asyncio.Event()
    mon = asyncio.create_task(monitor(a.pid, a.logs, stop, inflight))
    meta = {"base": BASE, "users_per_phase": a.users, "started": time.strftime("%Y-%m-%d %H:%M:%S %z"), "cells": len(cells),
            "rss_start_mb": proc_stats(a.pid)[0]}
    for i, ph in enumerate(a.phases.split(",")):
        if i:
            await asyncio.sleep(20)  # let the server settle between phases
        print(f"[{time.strftime('%H:%M:%S')}] phase {ph}: {a.users} users", flush=True)
        if ph == "evening":
            el = await run_phase("evening", a.users, a.ramp, 1.0, cells, log, sessions, inflight, 1)
        else:
            el = await run_phase("spike", a.users, a.spike, 0.3, cells, log, sessions, inflight, 2)
        print(f"[{time.strftime('%H:%M:%S')}] phase {ph} done in {el:.0f}s", flush=True)
        log.f.flush()
    t = time.perf_counter()
    async with aiohttp.ClientSession() as s:
        async with s.get(BASE + "/health") as r:
            meta["recovery"] = {"health_status": r.status, "ms": round((time.perf_counter() - t) * 1000, 1)}
    meta["rss_end_mb"] = proc_stats(a.pid)[0]
    meta["finished"] = time.strftime("%Y-%m-%d %H:%M:%S %z")
    stop.set(); await mon
    log.f.close()
    out = summarise(log, sessions, a.logs, meta)
    print(json.dumps({k: {x: v[x] for x in ("users", "requests", "avg_rps", "peak_rps_1s", "sessions_all_ok")} | {"codes": v["overall"]["codes"],
          "p50": v["overall"]["p50_ms"], "p95": v["overall"]["p95_ms"], "p99": v["overall"]["p99_ms"]} for k, v in out["phases"].items()}, indent=1))
    print(json.dumps(meta))


if __name__ == "__main__":
    asyncio.run(main())
