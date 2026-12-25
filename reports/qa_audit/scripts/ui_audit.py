"""GROUND frontend audit: responsive layout, basic accessibility and app flows in headless Chrome (CDP).

  python ui_audit.py --url https://<host>/app/ --name app --out ../evidence/ui      # resident web app
  python ui_audit.py --url https://<host>/ --name dashboard --out ../evidence/ui    # review dashboard (login screen)

Read-only: it only loads pages, taps tabs/menus and types in the Ask box (the advisor question counts toward the
per-client limit; one question per run). Needs Google Chrome and websocket-client.
"""
import argparse
import base64
import json
import os
import subprocess
import tempfile
import time

import requests
import websocket

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
VIEWPORTS = [("small-mobile", 320, 568, True), ("mobile", 375, 667, True), ("large-mobile", 430, 932, True),
             ("tablet", 768, 1024, True), ("laptop", 1366, 768, False), ("desktop", 1920, 1080, False)]

CHECKS = r"""
(() => {
  const vw = document.documentElement.clientWidth;
  const over = [...document.querySelectorAll('body *')].filter(e => {
    const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 0 && r.right > vw + 1 && cs.position !== 'fixed' && cs.visibility !== 'hidden';
  }).slice(0, 5).map(e => (e.tagName + ' ' + (e.innerText || e.getAttribute('aria-label') || '').slice(0, 30)).trim());
  const imgs = [...document.querySelectorAll('img')].filter(i => !i.hasAttribute('alt') && !i.closest('[aria-hidden=true]')).length;
  const btns = [...document.querySelectorAll('button,[role=button],[role=tab],a[href]')].filter(b =>
      !(b.innerText || '').trim() && !b.getAttribute('aria-label') && !b.getAttribute('title')).length;
  const inputs = [...document.querySelectorAll('input,textarea,select')].filter(i =>
      i.type !== 'hidden' && !i.getAttribute('aria-label') && !i.getAttribute('placeholder') && !(i.id && document.querySelector(`label[for="${i.id}"]`)) && !i.closest('label')).length;
  const small = [...document.querySelectorAll('button,[role=button],[role=tab]')].filter(b => {
      const r = b.getBoundingClientRect(); return r.width > 0 && (r.width < 24 || r.height < 24); }).length;
  const h = [...document.querySelectorAll('h1,h2,h3,[role=heading]')].length;
  return { scrollWidth: document.documentElement.scrollWidth, viewport: vw,
           horizontalScroll: document.documentElement.scrollWidth > vw + 1, overflowing: over,
           imgsWithoutAlt: imgs, unnamedControls: btns, unlabelledInputs: inputs, tinyTargets: small, headings: h,
           lang: document.documentElement.lang || null, title: document.title };
})()
"""


class Tab:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=60)
        self.i = 0

    def cmd(self, method, **params):
        self.i += 1
        self.ws.send(json.dumps({"id": self.i, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == self.i:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m.get("result", {})

    def eval(self, js):
        r = self.cmd("Runtime.evaluate", expression=js, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")

    def shot(self, path):
        open(path, "wb").write(base64.b64decode(self.cmd("Page.captureScreenshot", format="png")["data"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ask", default="")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    prof = tempfile.mkdtemp()
    p = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={prof}", "--disable-gpu",
                          "--no-first-run", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = requests.get("http://127.0.0.1:9333/json", timeout=2).json()
                break
            except Exception:
                time.sleep(0.2)
        t = Tab(next(x for x in tabs if x["type"] == "page")["webSocketDebuggerUrl"])
        t.cmd("Page.enable"); t.cmd("Runtime.enable"); t.cmd("Log.enable")
        errors = []
        results = {}
        for name, w, h, mobile in VIEWPORTS:
            t.cmd("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
            t.cmd("Page.navigate", url=a.url)
            time.sleep(4)
            r = t.eval(CHECKS)
            results[name] = r
            t.shot(f"{a.out}/{a.name}_{name}.png")
            print(name, json.dumps(r))
        if a.name == "app":
            t.cmd("Emulation.setDeviceMetricsOverride", width=375, height=667, deviceScaleFactor=1, mobile=True)
            t.cmd("Page.navigate", url=a.url); time.sleep(4)
            flows = {}
            # language menu
            flows["lang_button"] = t.eval("(() => { const b=[...document.querySelectorAll('[aria-label]')].find(e=>/Change language/.test(e.getAttribute('aria-label'))); if(!b) return 'missing'; b.click(); return 'clicked'; })()")
            time.sleep(1); t.shot(f"{a.out}/app_lang_menu.png")
            flows["lang_menu_items"] = t.eval("[...document.querySelectorAll('[role=menuitem]')].map(e=>e.innerText.trim())")
            flows["pick_pidgin"] = t.eval("(() => { const m=[...document.querySelectorAll('[role=menuitem]')].find(e=>/Pidgin/.test(e.innerText)); if(!m) return 'missing'; m.click(); return 'clicked'; })()")
            time.sleep(3)
            flows["notice_after_pidgin"] = t.eval("(document.body.innerText.match(/nobody check am|Na GROUND research model/)||['not found'])[0]")
            t.shot(f"{a.out}/app_pidgin.png")
            # tabs
            for tab in ["Warnings", "Report", "Ask", "About", "Outlook"]:
                ok = t.eval(f"(() => {{ const b=[...document.querySelectorAll('[role=tab]')].find(e=>e.innerText.includes('{tab}')); if(!b) return 'missing'; b.click(); return 'ok'; }})()")
                time.sleep(2)
                flows[f"tab_{tab}"] = ok
                flows[f"tab_{tab}_overflow"] = t.eval("document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
                t.shot(f"{a.out}/app_tab_{tab.lower()}.png")
            # choose area flow
            flows["choose_area"] = t.eval("(() => { const b=[...document.querySelectorAll('[role=button]')].find(e=>/Choose|Yan|chuz/i.test(e.innerText)); if(!b) return 'missing'; b.click(); return 'clicked'; })()")
            time.sleep(2); t.shot(f"{a.out}/app_choose_area.png")
            if a.ask:
                t.eval("(() => { const b=[...document.querySelectorAll('[role=tab]')].find(e=>e.innerText.includes('Ask')); b && b.click(); })()")
                time.sleep(2)
                flows["ask_suggestions"] = t.eval("[...document.querySelectorAll('[role=button]')].map(e=>e.innerText.trim()).filter(x=>x.endsWith('?')).length")
                flows["ask_click"] = t.eval(f"(() => {{ const b=[...document.querySelectorAll('[role=button]')].find(e=>e.innerText.trim()=={json.dumps(a.ask)}); if(!b) return 'missing'; b.click(); return 'clicked'; }})()")
                time.sleep(6)
                flows["ask_answer"] = t.eval("(document.body.innerText.match(/(Which area[^\\n]*|Flood outlook for[^\\n]*|Can't reach[^\\n]*)/)||['none'])[0]")
                t.shot(f"{a.out}/app_ask.png")
            # offline handling: block network and reload the outlook
            t.cmd("Network.enable"); t.cmd("Network.emulateNetworkConditions", offline=True, latency=0, downloadThroughput=0, uploadThroughput=0)
            t.eval("(() => { const b=[...document.querySelectorAll('[role=tab]')].find(e=>e.innerText.includes('Warnings')); b && b.click(); })()")
            time.sleep(3)
            flows["offline_message"] = t.eval("(document.body.innerText.match(/Can't reach[^\\n]*/)||['no message'])[0]")
            t.shot(f"{a.out}/app_offline.png")
            t.cmd("Network.emulateNetworkConditions", offline=False, latency=0, downloadThroughput=-1, uploadThroughput=-1)
            results["flows"] = flows
            print(json.dumps(flows, ensure_ascii=False, indent=1))
        json.dump(results, open(f"{a.out}/{a.name}.json", "w"), indent=1, ensure_ascii=False)
    finally:
        p.terminate()


if __name__ == "__main__":
    main()
