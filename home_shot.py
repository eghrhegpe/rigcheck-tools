"""无头渲染资产控制台首页 → PNG（不弹 GUI、不靠人点选）。

为什么存在：控制台首页 defect_viewer 是纯 API 驱动的 SPA（app.js 顶是
`await _statP`，整页 UI 挂在 /api/status fetch 之后）。Edge 的
`--screenshot --virtual-time-budget` 快进定时器但**不等真实网络**，
永远截在「加载中/空态」——这是工具硬限制，不是项目缺陷。
正解是 CDP：起 headless Edge 带 --remote-debugging-port，轮询到
gasset.value == 目标资产（= fetch 已回 + 深链已选中 + renderHome 已跑）
再 captureScreenshot。深链走根路径 `/?asset=`，依赖 viewer_serve 的
302 保留 query（2026-11-30 修）。

依赖 websockets（本机已装）；缺了就提示，不强塞进 stdlib 编排器。
    python _rigcheck/home_shot.py --asset 千恋万花-丛雨 [--out x.png] [--tab overview]
"""
import os, sys, time, json, base64, argparse, tempfile, subprocess, urllib.request
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio   # docs/143 修复 #6（GBK 控制台下 print 中文会抛）
ensure_utf8_stdio()

try:
    import asyncio, websockets
except ImportError:
    sys.exit("需要 websockets：pip install websockets（本机通常已有）")

HERE = os.path.dirname(os.path.abspath(__file__))          # _rigcheck
REPO = os.path.dirname(HERE)
EDGE = os.environ.get("EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
if not os.path.isfile(EDGE):
    sys.exit(f"找不到 Edge：{EDGE}（设环境变量 EDGE 指定）")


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
    ap.add_argument("--asset", required=True, help="资产目录名（status.json 的 dir）")
    ap.add_argument("--tab", default="overview", help="首页阶段轴：overview/refimg/defect/...")
    ap.add_argument("--q", default="", metavar="K=V[&K=V]",
                    help="追加到深链的额外查询参数（194：?tab=ledger&sec=crit 这类子页深链）")
    ap.add_argument("--out", default="", help="PNG 落点，默认 reports/home_shot_<资产>.png")
    ap.add_argument("--serve-port", type=int, default=8199)
    ap.add_argument("--cdp-port", type=int, default=9222)
    a = ap.parse_args()
    out = a.out or os.path.join(HERE, "reports", f"home_shot_{a.asset}.png")

    serve = subprocess.Popen([sys.executable, os.path.join(HERE, "viewer_serve.py"),
                              "--port", str(a.serve_port)], cwd=REPO,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    udd = tempfile.mkdtemp(prefix="edgehome_")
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
                await cmd("Page.enable"); await cmd("Runtime.enable")
                # 走根路径深链：/?asset=... 经 302（已修保留 query）落到 index.html?asset=...
                await cmd("Page.navigate",
                          url=f"http://127.0.0.1:{a.serve_port}/?asset={quote(a.asset)}&tab={a.tab}"
                              + (("&" + a.q.lstrip("&")) if a.q else ""))
                ok = False; t0 = time.time()
                # 147 B3：id 从 contract.json dom_ids 段取（不再裸写）
                _gid = json.load(open(os.path.join(HERE, "defect_viewer", "contract.json"),
                                      encoding="utf-8")).get("dom_ids", {}).get("gasset", "gasset")
                while time.time() - t0 < 25:
                    try:
                        r = await cmd("Runtime.evaluate", expression=(
                            "var e=document.getElementById('%s');e?e.value:''" % _gid), returnByValue=True)
                        if r.get("result", {}).get("value") == a.asset:
                            ok = True; break
                    except Exception:
                        pass
                    await asyncio.sleep(0.5)
                await asyncio.sleep(2.0)   # 立绘 img 加载
                shot = await cmd("Page.captureScreenshot", format="png")
                open(out, "wb").write(base64.b64decode(shot["data"]))
                return ok

        ok = asyncio.run(run())
        print(f"[home_shot] 选中生效={ok}  图={out}  {os.path.getsize(out)} bytes")
        return 0 if ok else 1
    finally:
        edge.terminate(); serve.terminate()
        import shutil; shutil.rmtree(udd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
