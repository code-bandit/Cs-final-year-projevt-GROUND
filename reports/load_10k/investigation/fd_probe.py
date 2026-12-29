"""Hold N idle TCP connections to the local API and, at each step, check /health (no DB), /public/cells (DB)
and the server's numeric fd count. Records the client-side errno of any failed connect."""
import errno, json, resource, socket, subprocess, sys, time, urllib.request

pid = int(sys.argv[1]); out = sys.argv[2]
resource.setrlimit(resource.RLIMIT_NOFILE, (30000, 30000))
socks, fails, rows = [], {}, []


def fds():
    o = subprocess.run(["lsof", "-p", str(pid), "-a", "-d", "0-99999"], capture_output=True, text=True).stdout
    return max(0, len(o.splitlines()) - 1)


def probe(path):
    t = time.perf_counter()
    try:
        with urllib.request.urlopen("http://127.0.0.1:5099" + path, timeout=10) as r:
            return r.status, round((time.perf_counter() - t) * 1000)
    except urllib.error.HTTPError as e:
        return e.code, round((time.perf_counter() - t) * 1000)
    except Exception as e:
        return type(e).__name__ + ":" + str(getattr(e, "reason", e))[:60], round((time.perf_counter() - t) * 1000)


for target in [2000, 5000, 8000, 9500, 10000, 10200, 10400, 10800, 12000, 14000, 16000]:
    while len(socks) < target:
        try:
            s = socket.socket(); s.settimeout(2); s.connect(("127.0.0.1", 5099)); socks.append(s)
        except OSError as e:
            k = errno.errorcode.get(e.errno, str(e)) if e.errno else type(e).__name__
            fails[k] = fails.get(k, 0) + 1
            if sum(fails.values()) > 3000:
                break
    time.sleep(1.5)
    r = {"held": len(socks), "connect_fail": dict(fails), "server_fds": fds(), "health": probe("/health"), "cells": probe("/public/cells")}
    alive = subprocess.run(["kill", "-0", str(pid)]).returncode == 0
    r["server_alive"] = alive
    rows.append(r); print(json.dumps(r), flush=True)
    if not alive or sum(fails.values()) > 3000:
        break
for s in socks:
    s.close()
time.sleep(3)
rows.append({"after_release": True, "health": probe("/health"), "cells": probe("/public/cells"), "server_fds": fds()})
print(json.dumps(rows[-1]))
json.dump(rows, open(out, "w"), indent=1)
