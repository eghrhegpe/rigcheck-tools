"""验证「分件预期」收敛为变体页第五 tab（docs/161）：阶段轴无独立分件入口、
逐件读数在变体页内可读、3D 视口借还不污染、旧 ?tab=part 深链兼容。

用法：python _rigcheck/parts_tab_check.py [--asset 千恋万花-朝武芳乃] [--serve-port 9000]
只读浏览器交互，不改交付件；截图落 _rigcheck/reports/parts_tab_*.png，结果 JSON 打 stdout。
"""
import os, sys, time, json, base64, argparse, tempfile, subprocess
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

try:
    import asyncio, websockets
except ImportError:
    sys.exit("需要 websockets：pip install websockets")

HERE = os.path.dirname(os.path.abspath(__file__))
EDGE = os.environ.get("EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
if not os.path.isfile(EDGE):
    sys.exit(f"找不到 Edge：{EDGE}")


def http_json(url, timeout=2):
    import urllib.request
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
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9231)
    a = ap.parse_args()

    udd = tempfile.mkdtemp(prefix="edgeparts_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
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
                    return {"ready": False, "error": "viewer/variant 未就绪"}

                shell = await ev("""(() => ({
                  railPartBtn: !!document.querySelector('#rail button[data-tab="part"]'),
                  railTabs: [...document.querySelectorAll('#rail button[data-tab]')].map(b => b.dataset.tab),
                  fifthTab: document.getElementById('vTabParts')?.textContent.trim() || null,
                  fiveTabs: document.querySelectorAll('#pane-variant .vtabs .vt').length,
                  partPaneGone: !document.getElementById('pane-part'),
                  partBodyInVariant: !!document.querySelector('#pane-variant #partBody')
                }))()""")

                # 点第五 tab → 逐件体检渲染
                await ev("document.getElementById('vTabParts').click()")
                ok2 = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!document.querySelector('#partBody table.pt')"):
                        ok2 = True; break
                    await asyncio.sleep(0.4)
                parts = await ev("""(() => {
                  const s = window.__V && window.__V.snapshot ? window.__V.snapshot() : {};
                  return {
                    tab: s.tab, vtab: s.vtab, url: location.search,
                    viewPartsHidden: document.getElementById('vViewParts').hidden,
                    viewStageHidden: document.getElementById('vViewStage').hidden,
                    chipCount: document.querySelectorAll('#partPick .chipbtn').length,
                    rowCount: document.querySelectorAll('#partBody table.pt tr').length,
                    pngCount: document.querySelectorAll('#partBody img').length,
                    viewportParent: document.getElementById('viewport').parentElement.id,
                    v3dHostHidden: document.getElementById('v3dHost').hidden,
                    selectedTab: document.getElementById('vTabParts').getAttribute('aria-selected')
                  };
                })()""")
                png_parts = os.path.join(HERE, "reports", "parts_tab_parts.png")
                shot = await cmd("Page.captureScreenshot", format="png")
                open(png_parts, "wb").write(base64.b64decode(shot["data"]))

                # 切 3D：借走视口，分件 panel 必须隐藏
                await ev("document.getElementById('vTab3D').click()")
                ok3 = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("document.getElementById('viewport').parentElement.id === 'v3dHost'"):
                        ok3 = True; break
                    await asyncio.sleep(0.4)
                stage = await ev("""(() => ({
                  viewPartsHidden: document.getElementById('vViewParts').hidden,
                  viewportParent: document.getElementById('viewport').parentElement.id,
                  v3dHostHidden: document.getElementById('v3dHost').hidden
                }))()""")

                # 切回分件：视口归还形变页，不留隐藏 tab 里的活渲染器
                await ev("document.getElementById('vTabParts').click()")
                await asyncio.sleep(0.8)
                back = await ev("""(() => ({
                  viewPartsHidden: document.getElementById('vViewParts').hidden,
                  viewportParent: document.getElementById('viewport').parentElement.id,
                  v3dHostHidden: document.getElementById('v3dHost').hidden,
                  paneVariantDisplay: document.getElementById('pane-variant').style.display
                }))()""")

                # 旧深链 ?tab=part 兼容
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=part"))
                ok4 = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !!document.querySelector('#partBody table.pt')"):
                        ok4 = True; break
                    await asyncio.sleep(0.4)
                legacy = await ev("""(() => {
                  const s = window.__V && window.__V.snapshot ? window.__V.snapshot() : {};
                  return { ready: !!window.__viewerReady, hasV: !!window.__V,
                           tab: s.tab ?? null, vtab: s.vtab ?? null,
                           viewPartsHidden: document.getElementById('vViewParts').hidden,
                           railActive: document.querySelector('#rail button.active')?.dataset.tab || null,
                           partBodyHead: (document.getElementById('partBody')?.textContent || '').slice(0, 160),
                           vlog: (window.__vlog || []).slice(-6) };
                })()""")
                png_legacy = os.path.join(HERE, "reports", "parts_tab_legacy.png")
                shot = await cmd("Page.captureScreenshot", format="png")
                open(png_legacy, "wb").write(base64.b64decode(shot["data"]))
                return {"ready": True, "shell": shell, "partsReady": ok2, "parts": parts,
                        "stageReady": ok3, "stage": stage, "back": back,
                        "legacyReady": ok4, "legacy": legacy,
                        "shotParts": png_parts, "shotLegacy": png_legacy}

        result = asyncio.run(run())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        s, p, st, bk, lg = (result.get(k, {}) for k in ("shell", "parts", "stage", "back", "legacy"))
        good = (result.get("ready") and result.get("partsReady") and result.get("stageReady")
                and result.get("legacyReady")
                and not s.get("railPartBtn") and s.get("fiveTabs") == 5
                and s.get("fifthTab") == "分件预期" and s.get("partPaneGone")
                and s.get("partBodyInVariant")
                and p.get("tab") == "variant" and p.get("vtab") == "parts"
                and not p.get("viewPartsHidden") and p.get("rowCount", 0) > 1
                and st.get("viewPartsHidden") and st.get("viewportParent") == "v3dHost"
                and bk.get("viewportParent") in ("pane-defect", "dViewStage") and not bk.get("viewPartsHidden")
                and lg.get("tab") == "variant" and lg.get("vtab") == "parts"
                and not lg.get("viewPartsHidden"))
        print("VERDICT:", "PASS" if good else "FAIL")
        return 0 if good else 1
    finally:
        edge.terminate()
        import shutil; shutil.rmtree(udd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
