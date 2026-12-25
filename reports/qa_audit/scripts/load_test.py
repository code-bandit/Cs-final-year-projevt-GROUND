"""GROUND load and stress test (run against a local server only, never production).

  python load_test.py --base http://127.0.0.1:5099 --pid <server pid> --out ../evidence/load_local.json

For each concurrency level, N worker threads call the endpoint repeatedly for a fixed time; records throughput,
latency percentiles, errors and the server's memory (RSS). Advisor requests carry a distinct X-Forwarded-For per
request so the per-client rate limit does not mask server capacity (the local server trusts loopback proxies).
"""
import argparse
import json
import random
import statistics
import subprocess
import threading
import time

import requests


def rss_mb(pid):
    try:
        return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)]).strip()) / 1024
    except Exception:
        return None


def run(base, path, conc, seconds, method="GET", body=None):
    lat, errs, codes = [], 0, {}
    lock = threading.Lock()
    stop = time.time() + seconds

    def worker():
        nonlocal errs
        s = requests.Session()
        while time.time() < stop:
            t0 = time.time()
            try:
                if method == "GET":
                    r = s.get(base + path, timeout=30)
                else:
                    ip = f"10.{random.randint(0,255)}.{random.randint(0,255)}.{random.randint(1,254)}"
                    r = s.post(base + path, json=body, headers={"X-Forwarded-For": ip}, timeout=30)
                c = r.status_code
            except requests.RequestException:
                c = "error"
            dt = time.time() - t0
            with lock:
                codes[c] = codes.get(c, 0) + 1
                if c == 200:
                    lat.append(dt)
                else:
                    errs += 1

    th = [threading.Thread(target=worker) for _ in range(conc)]
    [t.start() for t in th]
    [t.join() for t in th]
    lat.sort()
    q = lambda p: round(lat[min(len(lat) - 1, int(p * len(lat)))] * 1000, 1) if lat else None
    return {"path": path, "concurrency": conc, "seconds": seconds, "ok": len(lat), "errors": errs, "codes": {str(k): v for k, v in codes.items()},
            "rps": round(len(lat) / seconds, 1), "p50_ms": q(0.5), "p95_ms": q(0.95), "max_ms": q(0.999),
            "mean_ms": round(statistics.mean(lat) * 1000, 1) if lat else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = {"rss_start_mb": rss_mb(a.pid), "runs": []}
    plan = [("/public/outlook", "GET", None), ("/public/cells", "GET", None),
            ("/public/advisor", "POST", {"question": "Will Akoka flood this week?", "language": "en"})]
    for path, m, body in plan:
        for c in (1, 5, 10, 25, 50, 100, 200):
            r = run(a.base, path, c, 8, m, body)
            r["rss_mb"] = rss_mb(a.pid)
            out["runs"].append(r)
            print(json.dumps(r))
    # recovery: after the heaviest load, a single request must still succeed quickly
    t0 = time.time(); ok = requests.get(a.base + "/health", timeout=30).ok
    out["recovery"] = {"health_ok": ok, "ms": round((time.time() - t0) * 1000, 1), "rss_end_mb": rss_mb(a.pid)}
    print(json.dumps(out["recovery"]))
    json.dump(out, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
