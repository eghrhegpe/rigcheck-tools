"""验证变体页重做（C 白模面板 / A 四版同看 / B 全版矩阵）。

用法：python _rigcheck/variant_redesign_check.py [--asset 千恋万花-丛雨] [--serve-port 8205]
只读浏览器交互，截图落 reports/variant_redesign_*.png，JSON 结果打 stdout。
"""
import os, sys, time, json, base64, argparse, tempfile, subprocess, urllib.request
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

try:
    import asyncio, websockets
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", default="千恋万花-丛雨")
    ap.add_argument("--serve-port", type=int, default=8205)
    ap.add_argument("--cdp-port", type=int, default=9226)
    a = ap.parse_args()

    serve = subprocess.Popen([sys.executable, os.path.join(HERE, "viewer_serve.py"),
                              "--port", str(a.serve_port)], cwd=REPO,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="edgevr_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_http(f"http://127.0.0.1:{a.serve_port}/api/status", lambda d: d.get("assets"), 15):
            sys.exit("临时 serve 未就绪")
        if not wait_http(f"http://127.0.0.1:{a.cdp_port}/json",
                         lambda ts: any(t.get("type") == "page" for t in ts), 20):
            sys.exit("CDP 未就绪")
        page = next(t for t in http_json(f"http://127.0.0.1:{a.cdp_port}/json") if t.get("type") == "page")

        async def run():
            async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
                _id = 0
                async def cmd(method, **params):
                    nonlocal _id; _id += 1; mid = _id
                    await ws.send(json.dumps({"id": mid, "method": method, "params": params}))
                    while True:
                        msg = json.loads(await ws.recv())
                        if msg.get("id") == mid:
                            if "error" in msg: raise RuntimeError(msg["error"])
                            return msg.get("result", {})

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True,
                                  awaitPromise=True)
                    return r.get("result", {}).get("value")

                async def shot(name):
                    s = await cmd("Page.captureScreenshot", format="png")
                    p = os.path.join(HERE, "reports", "variant_redesign_" + name + ".png")
                    open(p, "wb").write(base64.b64decode(s["data"]))
                    return p

                errs = []
                await cmd("Page.enable"); await cmd("Runtime.enable")
                # headless Edge 偶尔忽略 --window-size 以 500×320 起，截图退化成小图；
                # CDP 显式锁视口，保证三张截图尺寸稳定（布局/断言与证据一致）。
                await cmd("Emulation.setDeviceMetricsOverride", width=1500, height=1150,
                          deviceScaleFactor=1, mobile=False)
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=variant"))
                ok = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !!document.querySelector('#variantGrid .vcard')"):
                        ok = True; break
                    await asyncio.sleep(0.4)
                if not ok:
                    # R28-F12：只报「未就绪」分不清 app.js 没加载（连接被拒）与渲染没跑出来。
                    diag = await ev("""(() => ({
                      viewerReady: !!window.__viewerReady, hasV: !!window.__V,
                      readyState: document.readyState,
                      scriptCount: document.scripts.length,
                      vcard: document.querySelectorAll('#variantGrid .vcard').length
                    }))()""")
                    return {"ready": False, "error": "variant 页未就绪", "diag": diag}
                errs = await ev("(window.__vlog ? window.__vlog() : [])") or []

                # B：全版矩阵（无需勾选）
                b = await ev("""(() => {
                  const mx = document.querySelector('table.mx');
                  return {
                    checkboxCount: document.querySelectorAll('#variantGrid .vchk').length,
                    matrixExists: !!mx,
                    cols: mx ? mx.querySelectorAll('thead th').length : 0,
                    rows: mx ? mx.querySelectorAll('tbody tr').length : 0,
                    cells: mx ? mx.querySelectorAll('td.mx-cell').length : 0,
                    colored: mx ? mx.querySelectorAll('td.mx-cell.ok,td.mx-cell.warn,td.mx-cell.bad').length : 0,
                    advice: !!document.body.innerText.includes('下一步建议')
                  };
                })()""")
                await ev("document.getElementById('variantDiff').scrollIntoView({block:'start'})")
                await asyncio.sleep(0.3)
                shot_b = await shot("matrix")

                # C：单版白模面板（点第一张卡；161 前已取消独立 3D 按钮，点卡即进 3D tab）
                await ev("document.querySelector('#variantGrid .vcard')?.click()")
                okc = False; t0 = time.time()
                while time.time() - t0 < 25:
                    if await ev("!document.getElementById('v3dHost').hidden && "
                                "!!document.getElementById('vPanel') && "
                                "document.getElementById('viewport').parentElement.id === 'v3dHost'"):
                        okc = True; break
                    await asyncio.sleep(0.4)
                c = await ev("""(() => ({
                  hostHidden: document.getElementById('v3dHost').hidden,
                  panelExists: !!document.getElementById('vPanel'),
                  panelParent: document.getElementById('vPanel')?.parentElement.id,
                  viewportParent: document.getElementById('viewport').parentElement.id,
                  vToggles: document.querySelectorAll('#vtoggles input').length,
                  vModes: document.querySelectorAll('#vModes .vmode').length,
                  vModeOn: document.querySelector('#vModes .vmode.on')?.dataset.mode || null,
                  defectPanelParent: document.getElementById('panel').parentElement.id,
                  summary: document.getElementById('v3dSummary').innerText.slice(0,80)
                }))()""")
                await ev("document.getElementById('v3dHost').scrollIntoView({block:'start'})")
                await asyncio.sleep(0.3)
                shot_c = await shot("single_panel")

                # A：四版同看
                await ev("document.getElementById('quadBtn').click()")
                oka = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("document.getElementById('viewport').classList.contains('quad-on')"):
                        oka = True; break
                    await asyncio.sleep(0.5)
                aa = await ev("""(() => ({
                  quadOn: document.getElementById('viewport').classList.contains('quad-on'),
                  labels: document.querySelectorAll('#quadLabels .qlabel').length,
                  labelText: document.getElementById('quadLabels').innerText.slice(0,120),
                  btn: document.getElementById('quadBtn').textContent,
                  summary: document.getElementById('v3dSummary').innerText.slice(0,60)
                }))()""")
                await ev("document.getElementById('v3dHost').scrollIntoView({block:'start'})")
                await asyncio.sleep(0.3)
                shota = await shot("quad")
                # 退出
                await ev("document.getElementById('quadBtn').click()")
                await asyncio.sleep(0.4)
                off = await ev("!document.getElementById('viewport').classList.contains('quad-on')")

                errs2 = await ev("(window.__vlog ? window.__vlog() : [])") or []
                return {"ready": True, "B_matrix": b, "B_shot": shot_b,
                        "C_ok": okc, "C_panel": c, "C_shot": shot_c,
                        "A_ok": oka, "A_state": aa, "A_shot": shota, "A_exit": off,
                        "errors": (errs2[len(errs):] if isinstance(errs2, list) else [])}

        result = asyncio.run(run())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        good = (result.get("B_matrix", {}).get("matrixExists") and
                not result.get("B_matrix", {}).get("checkboxCount") and
                result.get("C_ok") and result.get("C_panel", {}).get("vToggles") == 2 and
                result.get("C_panel", {}).get("vModes") == 5 and
                result.get("C_panel", {}).get("defectPanelParent") in ("pane-defect", "dViewStage") and
                result.get("A_ok") and result.get("A_state", {}).get("labels", 0) >= 2 and
                result.get("A_exit"))
        print("VERDICT:", "PASS" if good else "FAIL")
        return 0 if good else 1
    finally:
        edge.terminate(); serve.terminate()
        import shutil; shutil.rmtree(udd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
