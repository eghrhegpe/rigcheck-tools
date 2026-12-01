"""验证 167 三项「补进现有 tab」的运行时行为：预算汇总 / 跨关节跨度预警 / 边界边色阶。

用法：python _rigcheck/tab_insights_check.py [--asset 千恋万花-丛雨]
只读浏览器交互，截图落 _rigcheck/reports/tab_insights.png，结果 JSON 打 stdout。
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


def http_json(url, timeout=3):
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
    ap.add_argument("--serve-port", type=int, default=8221)
    ap.add_argument("--cdp-port", type=int, default=9261)
    a = ap.parse_args()

    srv = subprocess.Popen([sys.executable, "run.py", "serve", "--port", str(a.serve_port)],
                           cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="edgeinsights_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={a.cdp_port}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    checks = []
    try:
        base = f"http://127.0.0.1:{a.serve_port}"
        if not wait_http(base + "/api/status", lambda d: d.get("assets"), 20):
            sys.exit("服务未就绪")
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

                def check(name, ok, detail=""):
                    checks.append({"name": name, "ok": bool(ok), "detail": detail})
                    print(("  ✅ " if ok else "  × ") + name + (f" — {detail}" if detail else ""))

                await cmd("Page.enable"); await cmd("Runtime.enable")
                await cmd("Emulation.setDeviceMetricsOverride", width=1500, height=1150,
                          deviceScaleFactor=1, mobile=False)
                await cmd("Page.navigate", url=base + "/?asset=" + quote(a.asset) + "&tab=variant")
                ok = False; t0 = time.time()
                while time.time() - t0 < 30:
                    if await ev("!!window.__viewerReady && !document.getElementById('vBudget').hidden"):
                        ok = True; break
                    await asyncio.sleep(0.4)
                budget = await ev("""(() => {
                  const e=document.getElementById('vBudget');
                  return { hidden:e.hidden, txt:e.textContent.replace(/\\s+/g,' ').trim(),
                           nums:[...e.querySelectorAll('.vb-grid b')].map(x=>x.textContent.trim()) };
                })()""")
                check("A 预算汇总条渲染出四项读数", ok and len(budget["nums"]) == 4
                      and "入场预算" in budget["txt"],
                      f"nums={budget['nums']}")

                st = http_json(base + "/api/status")
                aa = next((x for x in st["assets"] if x["dir"] == a.asset), None)
                tri_txt = f"{aa['tri']:,}" if aa and aa.get("tri") else None
                check("B 预算三角面与 status.json 一致", bool(tri_txt) and tri_txt in budget["txt"],
                      f"expect={tri_txt}")

                # 切到分件预期 tab
                await ev("document.querySelector('[data-testid=vw-variant-tab-parts]').click()")
                await asyncio.sleep(1.2)
                part = await ev("""(() => {
                  const t=document.querySelector('#partBody table.pt');
                  if(!t) return {err:'no table'};
                  const h=[...t.querySelectorAll('th')].map(x=>x.textContent.trim());
                  const trs=[...t.querySelectorAll('tbody tr')];
                  const spans=trs.map(r=>r.children[7]?.textContent.trim()||'');
                  const bnds=trs.map(r=>r.children[3]?.getAttribute('style')||'');
                  return { heads:h, n:trs.length, spans, bnds,
                           body:document.getElementById('partBody').textContent.replace(/\\s+/g,' ') };
                })()""")
                check("C 分件表有跨度列且标出长壳", "跨度" in part.get("heads", [])
                      and any("⚠" in s for s in part.get("spans", [])),
                      f"heads={part.get('heads')}, flagged={sum('⚠' in s for s in part.get('spans', []))}")
                check("D 边界边列有色阶且给出开壳预警",
                      any("color" in s for s in part.get("bnds", []))
                      and "边界边/顶点" in part.get("body", ""),
                      f"colored={sum('color' in s for s in part.get('bnds', []))}")

                # 3D tab 的高度带模式指导栏
                await ev("document.querySelector('[data-testid=vw-variant-tab-3d]').click()")
                await asyncio.sleep(1.0)
                await ev("document.querySelector('[data-testid=vw-vmode-band]').click()")
                await asyncio.sleep(0.3)
                guide = await ev("document.getElementById('vGuide').textContent.replace(/\\s+/g,' ').trim()")
                check("E 高度带指导栏按跨度给处置", "跨 ≥3 身高带" in guide and "heat" in guide,
                      guide[:100])

                shot = await cmd("Page.captureScreenshot", format="png")
                with open(os.path.join(HERE, "reports", "tab_insights.png"), "wb") as f:
                    f.write(base64.b64decode(shot["data"]))
                return checks

        checks = asyncio.run(run()) or checks
    finally:
        edge.terminate(); srv.terminate()
    bad = [c for c in checks if not c["ok"]]
    print(f"\n[tab_insights_check] {len(checks)-len(bad)}/{len(checks)} PASS")
    for c in bad:
        print("  × " + c["name"] + " — " + c["detail"])
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
