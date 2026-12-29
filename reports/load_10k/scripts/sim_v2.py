"""GROUND load simulation, version 2 (29 Dec 2026). LOCAL servers only, never production.

Differences from sim.py (runs 1-3), after the investigation in ../investigation:
  * Requests match the app: the outlook when the app opens (refreshAndNotify), warnings only when the Warnings tab is
    opened, never /public/cells (the outlook already carries the cells).
  * Clients behave like the app after the fix: 20 s time limit, and a read refused with 503 is tried once more after
    min(Retry-After, 10 s) x a random 0.5-1 (logged as step "<step>_retry"); sends are never repeated.
  * Users are split over --procs client processes, so the simulator is not the bottleneck (it fell 13-19 s behind).
  * --prefix /api sends traffic through a local Caddy with gzip, as on the live server (local.Caddyfile next to this
    script: `caddy run --config local.Caddyfile`). That file passes the simulator's X-Forwarded-For on unchanged;
    without it every user looks like 127.0.0.1 and the per-phone limits (30 questions, 20 alarm sign-ups, 10 reports an
    hour) refuse almost all sends with 429. The live Caddyfile must NOT do this.
  * Failed connections log the OS error (ECONNREFUSED, EADDRNOTAVAIL, ...); bytes are logged as sent on the wire.

  python -I sim_v2.py --base http://127.0.0.1:8099 --prefix /api --pid <API pid> --users 10000 --procs 4 --logs out/
"""
import argparse, asyncio, csv, errno as _errno, glob, json, multiprocessing as mp, os, random, statistics, subprocess, time
import aiohttp

LANGS = [("en", .60), ("pcm", .25), ("yo", .15)]
QUESTIONS = {
    "en": ["Will Akoka flood this week?", "Is it safe to go to Yaba tomorrow?", "What should I do before heavy rain?",
           "How hot will it be in Bariga?", "When was this outlook made?", "Will Ikeja flood?", "Which roads are flooded now?",
           "What does Yellow mean?", "Should I move my car tonight?", "Is there a heat warning?"],
    "pcm": ["Water go full Akoka this week?", "Wetin I go do before rain?", "Heat go dey Bariga?"],
    "yo": ["Ṣé omi yóò kún ní Akoka?", "Kí ni kí n ṣe kí òjò tó rọ̀?", "Ṣé ooru yóò pọ̀ ní Bariga?"],
}
HEADER = ["t_unix", "phase", "user", "client_ip", "lang", "step", "method", "path", "status", "ms", "wire_bytes", "error"]
TIMEOUT_S, MAX_RETRY_WAIT_S = 20, 10


def pick_lang(rng):
    x, acc = rng.random(), 0
    for l, p in LANGS:
        acc += p
        if x < acc:
            return l
    return "en"


def err_name(e):
    if isinstance(e, asyncio.TimeoutError):
        return "timeout"
    oe = getattr(e, "os_error", None) or e.__cause__ or e.__context__
    en = getattr(oe, "errno", None)
    return type(e).__name__ + (":" + _errno.errorcode.get(en, str(en)) if en else "")


async def session(s, w, base, phase, u, rng, cells, think):
    ip = f"{10 if phase == 'evening' else 11}.{(u >> 16) & 255}.{(u >> 8) & 255}.{(u & 255) or 1}"
    lang, home, app = pick_lang(rng), rng.choice(cells), rng.random() < .7
    out = {"user": u, "phase": phase, "lang": lang, "client": "app" if app else "web", "cell": home["cellId"], "steps": 0, "ok": 0}

    async def one(step, m, path, body):
        t0, status, nbytes, err, retry_after = time.perf_counter(), "", 0, "", None
        try:
            h = {"X-Forwarded-For": ip, "User-Agent": f"ground-sim2/{step}", "Accept-Encoding": "gzip"}
            async with s.request(m, base + path, json=body, headers=h) as r:
                data = await r.read()                        # raw: auto_decompress is off, so this is wire size
                status, nbytes = r.status, len(data)
                retry_after = r.headers.get("Retry-After")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            err = err_name(e)
        w.writerow([round(time.time(), 3), phase, u, ip, lang, step, m, path.split("?")[0], status,
                    round((time.perf_counter() - t0) * 1000, 1), nbytes, err])
        return status, retry_after

    async def go(step, m, path, body=None):
        status, ra = await one(step, m, path, body)
        if status == 503 and m == "GET":                     # the app's single delayed retry for reads
            try:
                wait = min(float(ra), MAX_RETRY_WAIT_S)
            except (TypeError, ValueError):
                wait = MAX_RETRY_WAIT_S
            await asyncio.sleep(wait * (0.5 + 0.5 * rng.random()))
            status, _ = await one(step + "_retry", m, path, body)
        out["steps"] += 1
        out["ok"] += status == 200
        return status

    pause = lambda a, b: asyncio.sleep(rng.uniform(a, b) * think)
    await go("open_outlook", "GET", f"/public/outlook?lang={lang}")
    await pause(2, 8)
    if rng.random() < .40:
        await go("warnings_tab", "GET", f"/public/warnings?lang={lang}")
        await pause(2, 6)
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
            "severity": rng.randint(1, 3), "hazard": "flood", "placeText": home["areaName"],
            "description": f"Simulated report {phase} user {u}: water at knee level near the junction."})
    if rng.random() < .5:
        await pause(10, 30)
        await go("refresh", "GET", f"/public/outlook?lang={lang}")
    return out


async def worker_main(k, procs, base, phase, users, window, think, cells, logs, t_start, seed):
    rng0 = random.Random(seed)
    starts = [rng0.uniform(0, window) for _ in range(users)]            # same schedule in every process
    mine = [(u, at) for u, at in enumerate(starts) if u % procs == k]
    f = open(os.path.join(logs, f"requests_{phase}_{k}.csv"), "w", newline="")
    w = csv.writer(f)
    sessions = []
    conn = aiohttp.TCPConnector(limit=0)
    async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=TIMEOUT_S), auto_decompress=False) as s:
        async def run(u, at):
            await asyncio.sleep(max(0, t_start + at - time.time()))
            sessions.append(await session(s, w, base, phase, u, random.Random(seed * 100000 + u), cells, think))
        await asyncio.gather(*(run(u, at) for u, at in mine))
    f.close()
    json.dump(sessions, open(os.path.join(logs, f"sessions_{phase}_{k}.json"), "w"))


def worker(*a):
    asyncio.run(worker_main(*a))


def ps(pid):
    try:
        o = subprocess.check_output(["ps", "-o", "rss=,%cpu=", "-p", str(pid)]).split()
        return round(int(o[0]) / 1024, 1), float(o[1])
    except Exception:
        return None, None


def summarise(logs, meta):
    out = {"meta": meta, "phases": {}}
    for ph in meta["phases"]:
        R = []
        for p in sorted(glob.glob(os.path.join(logs, f"requests_{ph}_*.csv"))):
            R += list(csv.reader(open(p)))
        R.sort(key=lambda r: float(r[0]))
        with open(os.path.join(logs, f"requests_{ph}.csv"), "w", newline="") as f:
            cw = csv.writer(f); cw.writerow(HEADER); cw.writerows(R)
        S = []
        for p in sorted(glob.glob(os.path.join(logs, f"sessions_{ph}_*.json"))):
            S += json.load(open(p))
        def stats(X):
            lat = sorted(float(x[9]) for x in X if x[8] == "200")
            q = lambda p: lat[min(len(lat) - 1, int(p * len(lat)))] if lat else None
            codes = {}
            for x in X:
                k = x[8] or x[11]
                codes[k] = codes.get(k, 0) + 1
            return {"requests": len(X), "codes": codes, "p50_ms": q(.5), "p95_ms": q(.95), "p99_ms": q(.99),
                    "max_ms": lat[-1] if lat else None, "mean_ms": round(statistics.mean(lat), 1) if lat else None}
        by = {}
        for r in R:
            by.setdefault(r[5], []).append(r)
        t = [float(r[0]) for r in R]
        secs = {}
        for x in t:
            secs[int(x)] = secs.get(int(x), 0) + 1
        dur = max(t) - min(t) if t else 0
        out["phases"][ph] = {"users": len(S), "sessions_all_ok": sum(s["ok"] == s["steps"] for s in S), "requests": len(R),
                             "duration_s": round(dur, 1), "avg_rps": round(len(R) / dur, 1) if dur else None,
                             "peak_rps_1s": max(secs.values()) if secs else 0,
                             "wire_mb": round(sum(int(r[10] or 0) for r in R) / 1e6, 1),
                             "overall": stats(R), "by_step": {k: stats(v) for k, v in sorted(by.items())}}
        with open(os.path.join(logs, f"sessions_{ph}.csv"), "w", newline="") as f:
            if S:
                dw = csv.DictWriter(f, fieldnames=list(S[0].keys())); dw.writeheader(); dw.writerows(S)
        for p in glob.glob(os.path.join(logs, f"requests_{ph}_*.csv")) + glob.glob(os.path.join(logs, f"sessions_{ph}_*.json")):
            os.remove(p)
    json.dump(out, open(os.path.join(logs, "summary.json"), "w"), indent=1, ensure_ascii=False)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True); ap.add_argument("--prefix", default="")
    ap.add_argument("--pid", type=int, required=True); ap.add_argument("--users", type=int, default=10000)
    ap.add_argument("--ramp", type=float, default=300); ap.add_argument("--spike", type=float, default=10)
    ap.add_argument("--procs", type=int, default=4); ap.add_argument("--phases", default="evening,spike")
    ap.add_argument("--logs", required=True)
    a = ap.parse_args()
    assert a.base.startswith(("http://127.0.0.1", "http://localhost")), "local servers only"
    base = a.base.rstrip("/") + a.prefix
    os.makedirs(a.logs, exist_ok=True)
    import urllib.request
    cells = json.load(urllib.request.urlopen(base + "/public/outlook?lang=en"))["cells"]
    cells = [{"cellId": c["cellId"], "areaName": c.get("area"), "lat": c["lat"], "lon": c["lon"]} for c in cells]
    phases = a.phases.split(",")
    meta = {"base": base, "users_per_phase": a.users, "procs": a.procs, "phases": phases, "cells": len(cells),
            "started": time.strftime("%Y-%m-%d %H:%M:%S %z"), "rss_start_mb": ps(a.pid)[0]}
    mon = open(os.path.join(a.logs, "server_1s.csv"), "w", newline="")
    mw = csv.writer(mon); mw.writerow(["t_unix", "phase", "server_rss_mb", "server_cpu_pct"])
    for i, ph in enumerate(phases):
        if i:
            time.sleep(20)
        window, think, seed = (a.ramp, 1.0, 1) if ph == "evening" else (a.spike, 0.3, 2)
        print(f"[{time.strftime('%H:%M:%S')}] phase {ph}: {a.users} users over {window:.0f}s in {a.procs} processes", flush=True)
        t_start = time.time() + 2
        ws = [mp.Process(target=worker, args=(k, a.procs, base, ph, a.users, window, think, cells, a.logs, t_start, seed))
              for k in range(a.procs)]
        [p.start() for p in ws]
        while any(p.is_alive() for p in ws):
            rss, cpu = ps(a.pid)
            mw.writerow([round(time.time(), 1), ph, rss, cpu]); mon.flush()
            time.sleep(1)
        print(f"[{time.strftime('%H:%M:%S')}] phase {ph} done", flush=True)
    mon.close()
    import urllib.error
    t = time.perf_counter()
    try:
        meta["health_after"] = {"status": urllib.request.urlopen(a.base.rstrip("/") + a.prefix + "/health", timeout=10).status,
                                "ms": round((time.perf_counter() - t) * 1000, 1)}
    except Exception as e:
        meta["health_after"] = {"error": repr(e)}
    meta["rss_end_mb"] = ps(a.pid)[0]
    meta["server_alive"] = subprocess.run(["kill", "-0", str(a.pid)]).returncode == 0
    meta["finished"] = time.strftime("%Y-%m-%d %H:%M:%S %z")
    out = summarise(a.logs, meta)
    for ph, v in out["phases"].items():
        o = v["overall"]
        print(ph, json.dumps({"users": v["users"], "all_ok": v["sessions_all_ok"], "requests": v["requests"], "peak_rps": v["peak_rps_1s"],
                              "codes": o["codes"], "p50": o["p50_ms"], "p95": o["p95_ms"], "p99": o["p99_ms"]}))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
