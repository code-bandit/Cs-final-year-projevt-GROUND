"""N clients request the outlook with a tiny receive buffer and never read; meanwhile a normal client times /public/cells."""
import socket, sys, time, urllib.request
N = int(sys.argv[1]); held = []
def probe():
    t = time.perf_counter()
    try:
        with urllib.request.urlopen("http://127.0.0.1:5099/public/cells", timeout=15) as r: code = r.status
    except urllib.error.HTTPError as e: code = e.code
    except Exception as e: code = type(e).__name__
    return code, round((time.perf_counter() - t) * 1000)
print("baseline", probe())
for i in range(N):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048); s.connect(("127.0.0.1", 5099))
    s.sendall(b"GET /public/outlook?lang=en HTTP/1.1\r\nHost: x\r\nX-Forwarded-For: 10.200.%d.%d\r\n\r\n" % (i // 250, i % 250 + 1)); held.append(s)
time.sleep(3)
print(f"with {N} non-reading clients:", [probe() for _ in range(3)])
for s in held: s.close()
time.sleep(1); print("after release", probe())
