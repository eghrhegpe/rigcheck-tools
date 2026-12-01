"""临时：深链加载诊断（只读）。"""
import os, sys, time, json, tempfile, subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()
import asyncio, websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
CDP = 9233
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8127/"


def http_json(u, timeout=2):
    import urllib.request
    with urllib.request.urlopen(u, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    udd = tempfile.mkdtemp(prefix="edge_dbg_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu", f"--remote-debugging-port={CDP}",
                             f"--user-data-dir={udd}", "--no-first-run", "--window-size=1400,1000", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        t0 = time.time()
        while time.time() - t0 < 20:
            try:
                ts = http_json(f"http://127.0.0.1:{CDP}/json")
                page = next((t for t in ts if t.get("type") == "page"), None)
                if page:
                    break
            except Exception:
                pass
            time.sleep(0.3)
        else:
            sys.exit("CDP 未就绪")

        async def run():
            async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
                _id = 0

                async def cmd(method, **params):
                    nonlocal _id
                    _id += 1
                    mid = _id
                    await ws.send(json.dumps({"id": mid, "method": method, "params": params}))
                    while True:
                        m = json.loads(await ws.recv())
                        if m.get("id") == mid:
                            return m.get("result", {})

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
                    return r.get("result", {})

                await cmd("Page.enable"); await cmd("Runtime.enable")
                logs = []
                await cmd("Log.enable")
                await cmd("Page.navigate", url=URL)
                await asyncio.sleep(9)
                out = await ev("""JSON.stringify({
                  ready: !!window.__viewerReady,
                  title: document.title,
                  vlog: (window.__vlog || []).filter(e => !e.ok),
                  stats: (document.getElementById('stats') || {}).textContent,
                  warn: (document.getElementById('dWarn') || {}).textContent,
                  metrics: document.querySelectorAll('#dSummary [data-testid=vw-defect-metric]').length,
                  tab: window.__viewerState ? window.__viewerState.tab : null
                })""")
                print(out.get("value") or out)

        asyncio.get_event_loop().run_until_complete(run())
    finally:
        edge.terminate()


main()
