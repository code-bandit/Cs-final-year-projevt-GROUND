"""Hold the server at its fd ceiling with idle sockets, then send steady real requests for 60 s on a few
keep-alive connections opened BEFORE the ceiling, so the client itself never needs new sockets."""
import http.client, resource, socket, subprocess, sys, threading, time, collections
pid = int(sys.argv[1]); resource.setrlimit(resource.RLIMIT_NOFILE, (30000, 30000))
workers = [http.client.HTTPConnection("127.0.0.1", 5099, timeout=10) for _ in range(16)]
for w in workers: w.connect()
idle = []
for _ in range(12400):
    try: s = socket.socket(); s.settimeout(1); s.connect(("127.0.0.1", 5099)); idle.append(s)
    except OSError: break
print("idle sockets held", len(idle), flush=True)
codes = collections.Counter(); stop = time.time() + 60
paths = ["/public/outlook?lang=en", "/public/cells", "/public/warnings?lang=en"]
def run(c, i):
    n = 0
    while time.time() < stop:
        try:
            c.request("GET", paths[n % 3], headers={"X-Forwarded-For": f"10.77.0.{i+1}"}); r = c.getresponse(); r.read(); codes[r.status] += 1
        except Exception as e:
            codes[type(e).__name__] += 1; time.sleep(0.2)
            try: c.close(); c.connect()
            except Exception: pass
        n += 1
th = [threading.Thread(target=run, args=(c, i)) for i, c in enumerate(workers)]; [t.start() for t in th]
for k in range(12):
    time.sleep(5); alive = subprocess.run(["kill", "-0", str(pid)]).returncode == 0
    print(f"+{(k+1)*5}s alive={alive} {dict(codes)}", flush=True)
    if not alive: break
[t.join() for t in th]
