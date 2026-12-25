"""QA D-11: check the security headers (above all the Content-Security-Policy) do not break the dashboard or the web app.

Serves web/build at / and mobile/dist at /app/ with the headers from deploy/server_setup.sh, proxies /api/* to a
local API, then loads the pages in headless Chrome (CDP) and records every CSP violation and blocked request.
Local only: the API it proxies to is a throwaway local server.

  python csp_check.py --api http://127.0.0.1:5099 --user <local user> --password-env CSP_PW --out ../evidence/csp_check.json
"""
import argparse
import http.server
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import requests
import websocket

ROOT = Path(__file__).resolve().parents[3]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def caddy_headers():
    """The header block of the Caddyfile template, so the check tests exactly what is deployed."""
    text = (ROOT / "deploy/server_setup.sh").read_text()
    block = re.search(r"\theader \{\n(.*?)\n\t\}", text, re.S).group(1)
    out = {}
    for line in block.splitlines():
        m = re.match(r'\s*([A-Za-z-]+) "(.*)"$', line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def handler(api, headers):
    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def end_headers(self):
            for k, v in headers.items():
                self.send_header(k, v)
            super().end_headers()

        def _proxy(self, method):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else None
            req = urllib.request.Request(api + self.path[len("/api"):], data=body, method=method,
                                         headers={k: v for k, v in self.headers.items() if k.lower() in ("content-type", "cookie")})
            try:
                r = urllib.request.urlopen(req)
                code, data, hdrs = r.status, r.read(), r.headers
            except urllib.error.HTTPError as e:
                code, data, hdrs = e.code, e.read(), e.headers
            self.send_response(code)
            for k in ("Content-Type", "Set-Cookie", "Retry-After"):
                for v in hdrs.get_all(k) or []:
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _static(self):
            if self.path.startswith("/app"):
                base, rel = ROOT / "mobile/dist", self.path[len("/app"):] or "/"
            else:
                base, rel = ROOT / "web/build", self.path
            rel = rel.split("?")[0]
            f = base / rel.lstrip("/")
            if not f.is_file():
                f = base / "index.html"
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(str(f)))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._proxy("GET") if self.path.startswith("/api/") else self._static()

        def do_POST(self):
            self._proxy("POST")

    return H


class Tab:
    def __init__(self, port):
        t = requests.put(f"http://127.0.0.1:{port}/json/new?about:blank").json()
        self.ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=30)
        self.n, self.events = 0, []
        for m in ("Page.enable", "Runtime.enable", "Log.enable", "Network.enable"):
            self.call(m)

    def call(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.n:
                return msg.get("result", {})
            self.events.append(msg)

    def pump(self, seconds):
        end = time.time() + seconds
        self.ws.settimeout(0.5)
        while time.time() < end:
            try:
                self.events.append(json.loads(self.ws.recv()))
            except websocket.WebSocketTimeoutException:
                pass
        self.ws.settimeout(30)

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        return r.get("result", {}).get("value")


def problems(events):
    out = []
    for e in events:
        m, p = e.get("method"), e.get("params", {})
        if m == "Log.entryAdded":
            t = p["entry"].get("text", "")
            if "Content Security Policy" in t or "Refused to" in t:
                out.append(t[:300])
        elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
            t = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
            if "Content Security Policy" in t or "Refused to" in t:
                out.append(t[:300])
        elif m == "Network.loadingFailed" and p.get("blockedReason"):
            out.append(f"blocked ({p['blockedReason']}): request {p.get('requestId')}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--password-env", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    headers = caddy_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8088), handler(a.api, headers))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:8088"
    prof = tempfile.mkdtemp()
    chrome = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={prof}",
                               "--no-first-run", "--window-size=1280,900", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    results = {"headers": headers, "pages": []}
    try:
        tab = Tab(9333)
        # 1. dashboard sign-in screen
        tab.events.clear(); tab.call("Page.navigate", url=base + "/"); tab.pump(4)
        results["pages"].append({"page": "dashboard sign-in", "problems": problems(tab.events),
                                 "rendered": tab.js("document.body.innerText.length > 20")})
        # 2. dashboard after sign-in (map with OpenStreetMap tiles, Leaflet inline styles)
        pw = os.environ[a.password_env]
        ok = tab.js(f"fetch('/api/auth/login',{{method:'POST',headers:{{'Content-Type':'application/json'}},"
                    f"body:JSON.stringify({{username:{json.dumps(a.user)},password:{json.dumps(pw)}}})}}).then(r=>r.status)")
        tab.events.clear(); tab.call("Page.reload"); tab.pump(8)
        tiles = tab.js("[...document.querySelectorAll('img.leaflet-tile')].filter(i=>i.complete&&i.naturalWidth>0).length")
        results["pages"].append({"page": "dashboard signed in", "login_status": ok, "problems": problems(tab.events),
                                 "map_tiles_loaded": tiles,
                                 "map_present": tab.js("!!document.querySelector('.leaflet-container')")})
        # 3. web app (Expo web): outlook, then the Ask tab
        tab.events.clear(); tab.call("Page.navigate", url=base + "/app/"); tab.pump(8)
        results["pages"].append({"page": "web app outlook", "problems": problems(tab.events),
                                 "rendered": tab.js("document.body.innerText.length > 50"),
                                 "text_sample": tab.js("document.body.innerText.slice(0,120)")})
        tab.events.clear()
        tab.js("[...document.querySelectorAll('[role=tab],[role=button],a,div')].find(e=>/^\\s*Ask\\s*$/.test(e.innerText||''))?.click()")
        tab.pump(3)
        results["pages"].append({"page": "web app ask", "problems": problems(tab.events)})
    finally:
        chrome.kill()
        srv.shutdown()
    results["violations_total"] = sum(len(p["problems"]) for p in results["pages"])
    Path(a.out).write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
