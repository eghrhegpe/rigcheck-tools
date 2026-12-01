"""验证变体页 3D 诊断模式（162）：五种单选着色、动态图例/指导栏、点件联动分件预期。

用法：python _rigcheck/vmode_check.py [--asset 千恋万花-丛雨] [--serve-port 9000]
只读浏览器交互，截图落 _rigcheck/reports/vmode_*.png，结果 JSON 打 stdout。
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
    ap.add_argument("--asset", default="千恋万花-丛雨")
    ap.add_argument("--serve-port", type=int, default=9000)
    ap.add_argument("--cdp-port", type=int, default=9237)
    a = ap.parse_args()

    udd = tempfile.mkdtemp(prefix="edgevmode_")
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
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=variant&vtab=3d"))
                ok = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !document.getElementById('v3dHost').hidden "
                                "&& !!document.getElementById('vGuide').textContent.trim()"):
                        ok = True; break
                    await asyncio.sleep(0.4)
                if not ok:
                    return {"ready": False, "error": "variant/3d 未就绪"}

                shell = await ev("""(() => ({
                  modeBtns: document.querySelectorAll('#vModes .vmode').length,
                  defaultOn: document.querySelector('#vModes .vmode.on')?.dataset.mode || null,
                  oldCompGone: !document.getElementById('vComp'),
                  oldSusGone: !document.getElementById('vSus'),
                  sumLink: !!document.getElementById('vSumSus'),
                  legend: document.getElementById('vlegend').textContent.trim(),
                  guide: document.getElementById('vGuide').textContent.trim()
                }))()""")

                async def mode_state(mode):
                    await ev(f"document.querySelector('#vModes .vmode[data-mode={mode}]').click()")
                    await asyncio.sleep(0.5)
                    return await ev("""(() => {
                      const s = window.__V.snapshot();
                      return { vmode: s.vmode, url: location.search,
                               on: document.querySelector('#vModes .vmode.on')?.dataset.mode,
                               legend: document.getElementById('vlegend').textContent.trim(),
                               guide: document.getElementById('vGuide').textContent.trim() };
                    })()""")

                m_flags = await mode_state('flags')
                m_band = await mode_state('band')
                m_clay = await mode_state('clay')
                m_sus = await mode_state('sus')
                png_flags = os.path.join(HERE, "reports", "vmode_flags.png")
                await ev("document.querySelector('#vModes .vmode[data-mode=flags]').click()")
                await asyncio.sleep(0.4)
                shot = await cmd("Page.captureScreenshot", format="png")
                open(png_flags, "wb").write(base64.b64decode(shot["data"]))

                # 点 3D 模型：在 canvas 中心派发 pointerdown/up，射线拾取件
                await ev("""(() => {
                  const c = document.getElementById('c'), r = c.getBoundingClientRect();
                  const x = r.left + r.width / 2, y = r.top + r.height / 2;
                  c.dispatchEvent(new PointerEvent('pointerdown', {clientX:x, clientY:y, bubbles:true}));
                  c.dispatchEvent(new PointerEvent('pointerup', {clientX:x, clientY:y, bubbles:true}));
                })()""")
                await asyncio.sleep(0.5)
                picked = await ev("""(() => ({
                  guide: document.getElementById('vGuide').textContent.trim(),
                  hasGo: !!document.getElementById('vGoPartsPart')
                }))()""")

                # 点「去分件预期看这件」→ 跳第五 tab 并高亮对应行
                if picked.get("hasGo"):
                    await ev("document.getElementById('vGoPartsPart').click()")
                    await asyncio.sleep(0.9)
                linked = await ev("""(() => {
                  const s = window.__V.snapshot();
                  return { tab: s.tab, vtab: s.vtab,
                           highlighted: document.querySelectorAll('#partBody table.pt tbody tr[style*="background"]').length,
                           rows: document.querySelectorAll('#partBody table.pt tbody tr').length };
                })()""")
                png_link = os.path.join(HERE, "reports", "vmode_link.png")
                shot = await cmd("Page.captureScreenshot", format="png")
                open(png_link, "wb").write(base64.b64decode(shot["data"]))

                # 深链 ?vmode=flags 直接落判据分色
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}"
                    "&tab=variant&vtab=3d&vmode=flags"))
                ok2 = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && "
                                "document.querySelector('#vModes .vmode.on')?.dataset.mode === 'flags'"):
                        ok2 = True; break
                    await asyncio.sleep(0.4)
                deep = await ev("""(() => ({ vmode: window.__V.snapshot().vmode,
                  legend: document.getElementById('vlegend').textContent.trim() }))()""")
                return {"ready": True, "shell": shell, "flags": m_flags, "band": m_band,
                        "clay": m_clay, "sus": m_sus, "picked": picked, "linked": linked,
                        "deepReady": ok2, "deep": deep,
                        "shotFlags": png_flags, "shotLink": png_link}

        result = asyncio.run(run())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        s = result.get("shell", {})
        good = (result.get("ready") and result.get("deepReady")
                and s.get("modeBtns") == 5 and s.get("defaultOn") == "sus"
                and s.get("oldCompGone") and s.get("oldSusGone") and s.get("sumLink")
                and result.get("flags", {}).get("vmode") == "flags"
                and "碎裂" in result.get("flags", {}).get("legend", "")
                and "vmode=flags" in result.get("flags", {}).get("url", "")
                and result.get("band", {}).get("vmode") == "band"
                and "腿/臀" in result.get("band", {}).get("legend", "")
                and result.get("clay", {}).get("vmode") == "clay"
                and result.get("sus", {}).get("vmode") == "sus"
                and "可疑" in result.get("sus", {}).get("guide", "")
                and result.get("picked", {}).get("hasGo")
                and result.get("linked", {}).get("vtab") == "parts"
                and result.get("linked", {}).get("highlighted", 0) >= 1
                and result.get("deep", {}).get("vmode") == "flags")
        print("VERDICT:", "PASS" if good else "FAIL")
        return 0 if good else 1
    finally:
        edge.terminate()
        import shutil; shutil.rmtree(udd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
