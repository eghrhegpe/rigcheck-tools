"""验证「变体页就地 3D」：点白模变体的 🧊 3D 不跳页、自动勾 S1 图层、切回形变页归还 DOM。

用法：python _rigcheck/v3d_check.py [--asset 千恋万花-朝武芳乃] [--out reports/v3d_check.png]
只读浏览器交互，不改交付件；结果以 JSON 打到 stdout。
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
    ap.add_argument("--asset", default="千恋万花-朝武芳乃")
    ap.add_argument("--out", default=os.path.join(HERE, "reports", "v3d_check.png"))
    ap.add_argument("--serve-port", type=int, default=8201)
    ap.add_argument("--cdp-port", type=int, default=9224)
    a = ap.parse_args()

    serve = subprocess.Popen([sys.executable, os.path.join(HERE, "viewer_serve.py"),
                              "--port", str(a.serve_port)], cwd=REPO,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="edgev3d_")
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
            sys.exit("headless Edge 的 CDP 未就绪")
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
                            if "error" in msg:
                                raise RuntimeError(msg["error"])
                            return msg.get("result", {})

                async def ev(expr):
                    r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True,
                                  awaitPromise=True)
                    return r.get("result", {}).get("value")

                await cmd("Page.enable"); await cmd("Runtime.enable")
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=variant"))
                ok = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !!document.querySelector('#variantGrid .vcard')"):
                        ok = True; break
                    await asyncio.sleep(0.4)
                if not ok:
                    return {"ready": False, "error": "viewer/variant 未就绪"}

                before = await ev("""(() => ({
                  tab: new URLSearchParams(location.search).get('tab'),
                  hostHidden: document.getElementById('v3dHost').hidden,
                  canvasParent: document.getElementById('c').parentElement.id,
                  cardCount: document.querySelectorAll('#variantGrid .vcard').length
                }))()""")

                # 点第一张有 3D 按钮的变体卡
                await ev("document.querySelector('#variantGrid .vcard').click()")
                ok2 = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!document.getElementById('v3dHost').hidden && "
                                "document.getElementById('viewport').parentElement.id === 'v3dHost'"):
                        ok2 = True; break
                    await asyncio.sleep(0.4)

                after = await ev("""(() => ({
                  tab: new URLSearchParams(location.search).get('tab'),
                  snapshotTab: window.__V && window.__V.snapshot && window.__V.snapshot().tab,
                  hostHidden: document.getElementById('v3dHost').hidden,
                  canvasParent: document.getElementById('c').parentElement.id,
                  viewportParent: document.getElementById('viewport').parentElement.id,
                  panelParent: document.getElementById('panel').parentElement.id,
                  tComp: document.getElementById('tComp').checked,
                  tSus: document.getElementById('tSus').checked,
                  tDef: document.getElementById('tDef').checked,
                  tSusDisabled: document.getElementById('tSus').disabled,
                  hasGL: !!document.getElementById('c').getContext('webgl2'),
                  scrollTop: document.getElementById('pane-variant').scrollTop,
                  hostTop: Math.round(document.getElementById('v3dHost').getBoundingClientRect().top)
                }))()""")

                # 借出状态的变体页截图（就地 3D 长什么样）
                variant_png = a.out.replace(".png", "_variant.png")
                shot_variant = await cmd("Page.captureScreenshot", format="png")
                open(variant_png, "wb").write(base64.b64decode(shot_variant["data"]))

                # 切回形变页：DOM 归还 + 图层回到 S2–S3
                rail_probe = await ev("""(() => {
                  const b = document.querySelector('#rail button[data-tab="defect"]');
                  return { exists: !!b, disabled: b?.disabled || false, tip: b?.dataset.tip || null };
                })()""")
                await ev("document.querySelector('#rail button[data-tab=\"defect\"]').click()")
                await asyncio.sleep(1.2)
                back = await ev("""(() => ({
                  tab: new URLSearchParams(location.search).get('tab'),
                  hostHidden: document.getElementById('v3dHost').hidden,
                  viewportParent: document.getElementById('viewport').parentElement.id,
                  panelParent: document.getElementById('panel').parentElement.id,
                  tComp: document.getElementById('tComp').checked,
                  tSus: document.getElementById('tSus').checked,
                  tDef: document.getElementById('tDef').checked,
                  tSeam: document.getElementById('tSeam').checked
                }))()""")

                shot = await cmd("Page.captureScreenshot", format="png")
                open(a.out, "wb").write(base64.b64decode(shot["data"]))
                return {"ready": True, "borrowed": ok2, "railProbe": rail_probe, "before": before,
                        "afterClick": after, "afterBackToDefect": back,
                        "shotVariant": variant_png, "shotBack": a.out}

        result = asyncio.run(run())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        good = (result.get("borrowed") and
                result.get("afterClick", {}).get("tab") == "variant" and
                result.get("afterClick", {}).get("tComp") and
                result.get("afterBackToDefect", {}).get("viewportParent") in ("pane-defect", "dViewStage") and
                result.get("afterBackToDefect", {}).get("tDef"))
        print("VERDICT:", "PASS" if good else "FAIL")
        return 0 if good else 1
    finally:
        edge.terminate(); serve.terminate()
        import shutil; shutil.rmtree(udd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
