"""首页/台账「超线边」口径体检（只读）：真值件与降级件各看一遍。

用法：先起服务 python _rigcheck/viewer_serve.py --port 8128
     再跑     python _rigcheck/.work/probe_home_over.py
输出：PROBE + JUDGE 行，不改任何文件。
"""
import os, sys, json, time, tempfile, subprocess
from urllib.parse import quote

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

import asyncio, websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
SERVE = "http://127.0.0.1:8128"
CDP = 9242

# 真值件（已固化 over_total）与降级件（存量报告缺失/对不上，只给 worst5）
GOOD = "碧蓝航线-独角兽"
BAD = "千恋万花-丛雨"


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
        time.sleep(0.3)
    return False


async def session(page, url, steps):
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

        await cmd("Page.enable")
        await cmd("Runtime.enable")
        await cmd("Page.navigate", url=url)
        t0 = time.time()
        while time.time() - t0 < 45:
            r = await cmd("Runtime.evaluate", expression="!!(window.__viewerReady && window.__V)",
                          returnByValue=True)
            if r.get("result", {}).get("value"):
                break
            await asyncio.sleep(0.4)
        await asyncio.sleep(2.0)

        async def ev(expr):
            r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True)
            if r.get("exceptionDetails"):
                return {"__error__": str(r["exceptionDetails"])[:300]}
            return r.get("result", {}).get("value")

        return await steps(ev, cmd)


def probe_steps(which, asset):
    async def steps(ev, cmd):
        out = {}
        card = f'[data-testid="vw-asset-card"][data-dir="{asset}"]'
        if which == "overview":
            out["home_metric"] = await ev(
                "[...document.querySelectorAll('.home-metric')]"
                ".map(m=>m.innerText.replace(/\\s+/g,' ')).join(' | ')")
            out["snap_asset"] = await ev("window.__V.snapshot().asset")
        else:
            # 台账一次列全部资产：不按 data-dir 锁卡，读到的永远是排在最前面那件（实测踩过）
            out["ledger_dsum"] = await ev(
                f"(document.querySelector('{card} .dsum')?.innerText || 'NO-CARD').replace(/\\s+/g,' ')")
            out["anim_spark_titles"] = await ev(
                f"[...document.querySelectorAll('{card} .spark i')].slice(0,2)"
                ".map(e=>e.title).join(' | ')")
            # 降级分支单测：8 件全部固化 over_total 后，页面上再没有「只有 worst5」的件，
            # 只能直接喂 deformOver 假字段验文案（util.js 是浏览器可 import 的 ES 模块）
            await ev("window.__deg=null;"
                     "import('/_rigcheck/defect_viewer/js/util.js')"
                     ".then(m=>{window.__deg=JSON.stringify(m.deformOver({over:null,over_worst5:5934,over_src:'worst5'}))})")
            await asyncio.sleep(0.8)
            out["degraded_unit"] = await ev("window.__deg")
        return out
    return steps


def main():
    udd = tempfile.mkdtemp(prefix="edge_home_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={CDP}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    judges = []

    def judge(n, ok, detail):
        judges.append(ok)
        print(f"JUDGE {'✅' if ok else '❌'} {n} — {detail}")

    try:
        wait_http(f"http://127.0.0.1:{CDP}/json",
                  lambda ts: any(t.get("type") == "page" for t in ts), 20)
        page = next(t for t in http_json(f"http://127.0.0.1:{CDP}/json") if t.get("type") == "page")

        def open_(asset, tab):
            return asyncio.run(session(page, f"{SERVE}/?asset={quote(asset)}&tab={tab}",
                                       probe_steps(tab, asset)))

        r_good = {**open_(GOOD, "overview"), **open_(GOOD, "ledger")}
        print("PROBE good " + json.dumps(r_good, ensure_ascii=False))
        r_bad = {**open_(BAD, "overview"), **open_(BAD, "ledger")}
        print("PROBE bad " + json.dumps(r_bad, ensure_ascii=False))

        g, b = r_good.get("home_metric") or "", r_bad.get("home_metric") or ""
        judge("深链选中正确资产", r_good.get("snap_asset") == GOOD and r_bad.get("snap_asset") == BAD,
              f"good={r_good.get('snap_asset')} bad={r_bad.get('snap_asset')}")
        judge("首页给全量真值（非 worst5）", "53,281" in b and "6,247" in g and "最坏5姿态" not in g,
              f"good={g[:70]} || bad={b[:70]}")
        gd, bd = r_good.get("ledger_dsum") or "", r_bad.get("ledger_dsum") or ""
        judge("台账卡两件均给真值、无「未固化」标注",
              "6,247" in gd and "53,281" in bd and "未固化" not in gd and "未固化" not in bd,
              f"good={gd[:80]} || bad={bd[:80]}")
        judge("动作 spark 标「采样帧」", "采样帧" in (r_good.get("anim_spark_titles") or ""),
              (r_good.get("anim_spark_titles") or "")[:120])
        deg = r_bad.get("degraded_unit") or ""
        judge("降级分支单测：无 over_total 时 total=false 且给 worst5",
              '"total":false' in deg.replace(' ', '') or '"total": false' in deg, deg[:90])
        print(f"PROBE_SUMMARY {sum(judges)}/{len(judges)} 通过")
    finally:
        edge.terminate()


main()
