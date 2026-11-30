"""验证渲染落点单一事实源（docs/158）：封面主图=3D 分色、设计基准降角标、清单字段完整。

用法：python _rigcheck/render_registry_check.py [--asset 千恋万花-丛雨] [--serve-port 8207]
只读浏览器交互，截图落 reports/render_registry_*.png，JSON 结果打 stdout。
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


def http_json(url, timeout=3):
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
    ap.add_argument("--serve-port", type=int, default=8207)
    ap.add_argument("--cdp-port", type=int, default=9229)
    a = ap.parse_args()

    serve = subprocess.Popen([sys.executable, os.path.join(HERE, "viewer_serve.py"),
                              "--port", str(a.serve_port)], cwd=REPO,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="edgerr_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_http(f"http://127.0.0.1:{a.serve_port}/api/status", lambda d: d.get("assets"), 20):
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
                    p = os.path.join(HERE, "reports", "render_registry_" + name + ".png")
                    open(p, "wb").write(base64.b64decode(s["data"]))
                    return p

                await cmd("Page.enable"); await cmd("Runtime.enable")
                await cmd("Emulation.setDeviceMetricsOverride", width=1500, height=1150,
                          deviceScaleFactor=1, mobile=False)
                await cmd("Page.navigate", url=(
                    f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab=overview"))
                ok = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !!document.querySelector('.hero-visual img')"):
                        ok = True; break
                    await asyncio.sleep(0.4)
                if not ok:
                    return {"ready": False, "error": "overview 页 3D 封面未就绪"}

                hero = await ev("""(() => {
                  const main = document.querySelector('.hero-visual > img');
                  const basis = document.querySelector('.hero-basis');
                  const bi = basis && basis.querySelector('img');
                  return {
                    mainSrc: main ? decodeURI(main.getAttribute('src')) : null,
                    mainAlt: main ? main.alt : null,
                    basisShown: !!(basis && bi && bi.offsetWidth > 0),
                    basisSrc: bi ? decodeURI(bi.getAttribute('src')) : null,
                    basisLabel: basis ? basis.textContent.trim() : null,
                  };
                })()""")
                shota = await shot("hero")

                # 台账缩略图：切到台账页，卡片首图应同为 3D 分色
                await ev("document.querySelector('#rail button[data-tab=ledger]').click()")
                await asyncio.sleep(0.8)
                ledger = await ev("""(() => {
                  const imgs = [...document.querySelectorAll('.acard img.art')];
                  const one = imgs.find(i => i.getAttribute('src') && i.getAttribute('src').includes('_parts'));
                  return { total: imgs.length, coverCount: imgs.filter(i => decodeURI(i.src||'').includes('_parts')).length,
                           sample: one ? decodeURI(one.getAttribute('src')) : null,
                           hasVariantAttr: imgs.some(i => i.hasAttribute('data-variant')) };
                })()""")
                shotl = await shot("ledger")

                api = http_json(f"http://127.0.0.1:{a.serve_port}/api/status")
                asset = next((x for x in api["assets"] if x["dir"] == a.asset), None)
                roles = [r["role"] for r in (asset or {}).get("renders", [])]
                cover = next((r for r in (asset or {}).get("renders", []) if r["role"] == "cover"), None)
                errs = await ev("(window.__vlog ? window.__vlog() : [])") or []

                checks = {
                    "renders_api": len(roles) >= 6 and "design_basis" in roles and "cover" in roles,
                    "cover_is_3d": bool(hero["mainSrc"] and "_parts" in hero["mainSrc"] and "front" in hero["mainSrc"]),
                    "cover_matches_registry": bool(cover and hero["mainSrc"] and hero["mainSrc"].endswith(cover["url"])),
                    "basis_is_art": bool(hero["basisShown"] and hero["basisSrc"] and "_parts" not in hero["basisSrc"]),
                    "ledger_follows": ledger["coverCount"] >= 1 and ledger["hasVariantAttr"],
                    "no_js_errors": len(errs) == 0,
                }
                return {"hero": hero, "ledger": ledger, "roles": roles,
                        "coverRegistry": cover["url"] if cover else None,
                        "errors": errs[:5], "checks": checks,
                        "verdict": "PASS" if all(checks.values()) else "FAIL",
                        "shots": [shota, shotl]}

        r = asyncio.run(run())
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("verdict") == "PASS" else 1
    finally:
        edge.terminate()
        serve.terminate()


if __name__ == "__main__":
    sys.exit(main())
