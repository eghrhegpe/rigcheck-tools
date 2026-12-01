"""验证「选版线索图表」在真浏览器里渲染的是落盘读数，不是前端现算。

    python _rigcheck\variant_selection_check.py [--asset ...] [--gen ...] [--serve-port ...]

只读 CDP 交互；截图落 reports/variant_selection_check.png，结果 JSON 打 stdout。
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

try:
    import asyncio
    import websockets
except ImportError:
    sys.exit("需要 websockets：pip install websockets")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
EDGE = os.environ.get("EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
if not os.path.isfile(EDGE):
    sys.exit(f"找不到 Edge：{EDGE}")


def http_json(url, timeout=2):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_http(url, pred, limit):
    t0 = time.time()
    while time.time() - t0 < limit:
        try:
            if pred(http_json(url)):
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default="千恋万花-朝武芳乃")
    ap.add_argument("--gen", default="居家服·tripo3d-p2")
    ap.add_argument("--outfit", default="居家服")
    ap.add_argument("--serve-port", type=int, default=8212)
    ap.add_argument("--cdp-port", type=int, default=9233)
    a = ap.parse_args(argv)

    serve = subprocess.Popen([sys.executable, os.path.join(HERE, "viewer_serve.py"),
                              "--port", str(a.serve_port)], cwd=REPO,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="edgesel_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_http(f"http://127.0.0.1:{a.serve_port}/api/status", lambda d: d.get("assets"), 15):
            return {"pass": False, "error": "临时 serve 未就绪"}
        if not wait_http(f"http://127.0.0.1:{a.cdp_port}/json",
                         lambda ts: any(t.get("type") == "page" for t in ts), 20):
            return {"pass": False, "error": "CDP 未就绪"}
        page = next(t for t in http_json(f"http://127.0.0.1:{a.cdp_port}/json") if t.get("type") == "page")

        async def run():
            async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
                _id = 0

                async def cmd(method, **params):
                    nonlocal _id
                    _id += 1
                    mid = _id
                    await ws.send(json.dumps({"id": mid, "method": method, "params": params}))
                    while True:
                        msg = json.loads(await ws.recv())
                        if msg.get("id") == mid:
                            if "error" in msg:
                                raise RuntimeError(msg["error"])
                            return msg.get("result", {})

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True)
                    if r.get("exceptionDetails"):
                        raise RuntimeError(str(r["exceptionDetails"])[:1200])
                    return r.get("result", {}).get("value")

                await cmd("Page.enable")
                await cmd("Runtime.enable")
                # 走根路径（viewer_serve 302 到 index.html 并保留 query，docs/150）。
                # 首次导航偶发 readiness 竞态（status 缓存未热），重试最多 3 次——
                # 每轮都重新 navigate，而不是在旧执行上下文里干等。
                url = (f"http://127.0.0.1:{a.serve_port}/"
                       f"?asset={quote(a.asset)}&tab=variant&vtab=data"
                       f"&outfit={quote(a.outfit)}&gen={quote(a.gen)}")
                ok = False
                for _ in range(3):
                    await cmd("Page.navigate", url=url)
                    await asyncio.sleep(1.0)
                    t0 = time.time()
                    while time.time() - t0 < 10:
                        if await ev("!!(window.__viewerReady && window.__V) && "
                                    "!!document.querySelector('[data-testid=\"vw-variant-selection-row\"]')"):
                            ok = True
                            break
                        await asyncio.sleep(0.4)
                    if ok:
                        break
                if not ok:
                    dbg = {"pass": False, "error": "选版图表行未出现",
                           "href": await ev("location.href"),
                           "ready": await ev("!!window.__viewerReady"),
                           "rows": await ev("document.querySelectorAll('[data-testid=\"vw-variant-selection-row\"]').length"),
                           "vlog": await ev("typeof window.__vlog === 'function' ? JSON.stringify(window.__vlog()) : ''")}
                    s = await cmd("Page.captureScreenshot", format="png")
                    p = os.path.join(HERE, "reports", "variant_selection_fail.png")
                    with open(p, "wb") as f:
                        f.write(base64.b64decode(s["data"]))
                    dbg["screenshot"] = p
                    return dbg
                got = await ev("""(() => {
                  const rows = [...document.querySelectorAll('[data-testid="vw-variant-selection-row"]')];
                  return {
                    title: document.querySelector('#variantSelectionTitle')?.innerText || '',
                    baseline: document.querySelector('.sel-baseline')?.innerText || '',
                    caveat: document.querySelector('.sel-foot')?.innerText || '',
                    rows: rows.length,
                    names: rows.slice(0, 4).map(r => r.dataset.name),
                    firstRank: rows[0]?.innerText.split('\\n')[0] || '',
                    bars: rows.slice(0, 4).map(r => r.querySelector('.sel-bar')?.style.width || ''),
                    errors: (typeof window.__vlog === 'function' ? window.__vlog() : []).filter(x => x.ok === false)
                  };
                })()""")
                await ev("document.getElementById('variantSelection').scrollIntoView({block:'start'})")
                await asyncio.sleep(0.3)
                shot = await cmd("Page.captureScreenshot", format="png")
                p = os.path.join(HERE, "reports", "variant_selection_check.png")
                with open(p, "wb") as f:
                    f.write(base64.b64decode(shot["data"]))
                got["screenshot"] = p
                got["pass"] = bool(got["rows"] >= 4 and "候选基准版" in got["baseline"]
                                   and "v4" in got["names"][0] and not got["errors"])
                return got

        result = asyncio.run(run())
    finally:
        edge.terminate()
        serve.terminate()
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result.get("pass") else 1


if __name__ == "__main__":
    sys.exit(main())
