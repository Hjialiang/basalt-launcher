"""端到端：用桌面测试版（无引擎）验证设置页能保存。"""
import json
import subprocess
import sys
import time
import urllib.request

import websocket

sys.stdout.reconfigure(encoding="utf-8")
BASE = "http://127.0.0.1:8811"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def get(path, timeout=30):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode())


st = get("/api/state")
print("launcher 版本:", st.get("launcher_version"))
print("engine_dir:", repr(st["settings"].get("engine_dir")))
print("watchdog:", st["settings"].get("watchdog_seconds"))

import tempfile
prof = tempfile.mkdtemp(prefix="edge-fresh-")
proc = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--no-first-run",
                         f"--user-data-dir={prof}", "--remote-debugging-port=9411",
                         "--window-size=1500,1000", "about:blank"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
ws = None
try:
    page = None
    for _ in range(40):
        try:
            targets = json.loads(urllib.request.urlopen(
                "http://127.0.0.1:9411/json", timeout=2).read().decode())
            page = next(t for t in targets if t["type"] == "page")
            break
        except Exception:      # noqa: BLE001
            time.sleep(0.5)
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=20)
    cursor = {"id": 0}

    def call(method, params=None):
        cursor["id"] += 1
        mid = cursor["id"]
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            data = json.loads(ws.recv())
            if data.get("id") == mid:
                return data

    def ev(expr):
        res = call("Runtime.evaluate", {"expression": expr, "returnByValue": True,
                                        "awaitPromise": True})
        if res.get("result", {}).get("exceptionDetails"):
            return "EXC: " + str(res["result"]["exceptionDetails"])[:160]
        return res.get("result", {}).get("result", {}).get("value")

    call("Page.enable")
    call("Runtime.enable")
    call("Page.navigate", {"url": f"{BASE}/#settings"})
    time.sleep(4)
    print("输入框 watchdog:", ev("document.querySelector('#st-watchdog').value"))
    print("自检项:", ev("[...document.querySelectorAll('#dt-items .item')].map(i => i.querySelector('.item-title').textContent + ':' + (i.querySelector('.item-action')?.textContent || '-')).join(' | ')"))

    ev("""(() => {
      const el = document.querySelector('#st-watchdog');
      el.value = '46';
      el.dispatchEvent(new Event('change', {bubbles: true}));
    })()""")
    time.sleep(1.6)
    print("toast:", ev("document.querySelector('#toast').textContent"))
    print("接口 watchdog:", get("/api/settings")["settings"].get("watchdog_seconds"))
finally:
    try:
        if ws:
            ws.close()
    except Exception:      # noqa: BLE001
        pass
    proc.terminate()
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Remove-Item -LiteralPath '" + prof + "' -Recurse -Force -ErrorAction SilentlyContinue"],
                   capture_output=True)
