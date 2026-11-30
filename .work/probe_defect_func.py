"""形变页功能体检（只读）：截断口径披露、gate 归属、tAll 默认态、读数表筛选。

用法：先起服务 python _rigcheck/viewer_serve.py --port 8127
     再跑     python _rigcheck/.work/probe_defect_func.py
输出：PROBE 行（JSON）+ JUDGE 行（本轮四项改动的判定），不改任何文件。
"""
import os, sys, json, time, tempfile, subprocess
from urllib.parse import quote

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from rigcheck_util import ensure_utf8_stdio
ensure_utf8_stdio()

import asyncio, websockets

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
SERVE = "http://127.0.0.1:8127"
CDP = 9241

D_CONGYU = "/_rigcheck/reports/defect/千恋万花-丛雨/defect_congyu_textured.json"
D_FANGNAI = "/_rigcheck/reports/defect/千恋万花-朝武芳乃/animdefect_fangnai.json"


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
        await asyncio.sleep(1.5)

        async def ev(expr):
            r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True)
            if r.get("exceptionDetails"):
                return {"__error__": str(r["exceptionDetails"])[:300]}
            return r.get("result", {}).get("value")

        return await steps(ev, cmd)


SNAP = "JSON.stringify(window.__V.snapshot())"
EDGE_HEAD = ("[...document.querySelectorAll('#edgeTable .row')].map(r=>r.innerText.replace(/\\s+/g,' ')).join(' || ')")


def main():
    udd = tempfile.mkdtemp(prefix="edge_probe_")
    edge = subprocess.Popen([EDGE, "--headless", "--disable-gpu",
                             f"--remote-debugging-port={CDP}", f"--user-data-dir={udd}",
                             "--no-first-run", "--no-default-browser-check",
                             "--window-size=1500,1150", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    judges = []

    def judge(name, ok, detail):
        judges.append((name, ok))
        print(f"JUDGE {'✅' if ok else '❌'} {name} — {detail}")

    try:
        wait_http(f"http://127.0.0.1:{CDP}/json",
                  lambda ts: any(t.get("type") == "page" for t in ts), 20)
        page = next(t for t in http_json(f"http://127.0.0.1:{CDP}/json") if t.get("type") == "page")

        # ---- 1) 丛雨静态读数（跨资产深链：资产=丛雨，读数=芳乃时才该暴露 gate 归属）----
        async def steps_congyu(ev, cmd):
            out = {}
            out["snap"] = await ev(SNAP)
            out["counts_default"] = await ev("JSON.stringify(window.__V.counts())")
            out["tAll_default"] = await ev("document.getElementById('tAll').checked")
            out["edge_head"] = await ev(EDGE_HEAD)
            out["enote"] = await ev("document.querySelector('#edgeTable .enote')?.innerText.replace(/\\s+/g,' ')")
            # 结构自证：enote 不闭合会把后面的 table 吞成子节点（字体/滚动全跟着 .enote 走）
            out["enote_n"] = await ev("document.querySelectorAll('#edgeTable .enote').length")
            out["table_inside_enote"] = await ev("!!document.querySelector('#edgeTable .enote table')")
            out["overview_card"] = await ev(
                "[...document.querySelectorAll('#dSummary .dmetric')].map(d=>d.innerText.replace(/\\s+/g,' ')).join(' | ')")
            # 筛选三连：只看当前姿态 / 只看接缝 / 只看跨件
            for fid in ("fPose", "fSeam", "fCross"):
                await ev(f"document.getElementById('{fid}').checked=true;"
                         f"document.getElementById('{fid}').dispatchEvent(new Event('change'))")
                await asyncio.sleep(0.4)
                out[f"snap_{fid}"] = await ev(SNAP)
                out[f"head_{fid}"] = await ev(EDGE_HEAD)
                await ev(f"document.getElementById('{fid}').checked=false;"
                         f"document.getElementById('{fid}').dispatchEvent(new Event('change'))")
                await asyncio.sleep(0.3)
            # 手动开并集 → 点姿态行应自动关掉
            await ev("document.getElementById('tAll').checked=true;"
                     "document.getElementById('tAll').dispatchEvent(new Event('change'))")
            await asyncio.sleep(0.5)
            out["counts_union"] = await ev("JSON.stringify(window.__V.counts())")
            await ev("window.__V.setPose(2)")
            await asyncio.sleep(0.5)
            out["tAll_after_setpose"] = await ev("document.getElementById('tAll').checked")
            out["counts_after_setpose"] = await ev("JSON.stringify(window.__V.counts())")
            return out

        r1 = asyncio.run(session(
            page, f"{SERVE}/?asset={quote('千恋万花-丛雨')}&tab=defect&data={quote(D_CONGYU)}", steps_congyu))
        print("PROBE cong_yu " + json.dumps(r1, ensure_ascii=False))
        s = json.loads(r1["snap"])
        c = json.loads(r1["counts_default"])
        cu = json.loads(r1["counts_union"])
        ca = json.loads(r1["counts_after_setpose"])
        judge("gate 归属 = 读数自带", s["gate_src"] == "当前 defect json" and abs(s["gate_mm"] - 9.0) < 0.06,
              f"gate_src={s['gate_src']} gate_mm={s['gate_mm']}")
        judge("tAll 默认关 → 叠加层是单姿态样本", r1["tAll_default"] is False and c["def"] <= 400,
              f"tAll={r1['tAll_default']} def={c['def']} seam={c['seam']}")
        judge("并集显式开仍生效（13 姿态）", cu["def"] > 4000, f"union def={cu['def']}")
        judge("setPose 自动退并集", r1["tAll_after_setpose"] is False and ca["def"] <= 400,
              f"tAll={r1['tAll_after_setpose']} def={ca['def']}")
        judge("表头披露真实总数 ≠ 样本数",
              "真实总数" in r1["edge_head"] and "导出样本" in r1["edge_head"],
              r1["edge_head"][:150])
        judge("静态读数 enote 结构闭合（table 不被吞）",
              r1["enote_n"] == 1 and r1["table_inside_enote"] is False,
              f"enote_n={r1['enote_n']} table_inside={r1['table_inside_enote']}")
        fp = json.loads(r1["snap_fPose"])
        fs = json.loads(r1["snap_fSeam"])
        fc = json.loads(r1["snap_fCross"])
        judge("筛选：只看当前姿态", fp["edges_filtered"] <= 600 and fp["edge_filters"]["fPose"],
              f"filtered={fp['edges_filtered']} / 样本 {s['edges_total']}")
        judge("筛选：只看接缝", fs["edges_filtered"] == 2600, f"filtered={fs['edges_filtered']}")
        judge("筛选：只看跨件（本读数应为 0）", fc["edges_filtered"] == 0,
              f"filtered={fc['edges_filtered']}｜{str(r1['head_fCross'])[:60]}")

        # ---- 2) 芳乃动作读数（跨资产：资产=丛雨、读数=芳乃 → gate 必须用读数自己的）----
        async def steps_fangnai(ev, cmd):
            out = {}
            out["snap"] = await ev(SNAP)
            out["edge_head"] = await ev(EDGE_HEAD)
            out["enote"] = await ev("document.querySelector('#edgeTable .enote')?.innerText.replace(/\\s+/g,' ')")
            # 结构自证：enote 不闭合会把后面的 table 吞成子节点（字体/滚动全跟着 .enote 走）
            out["enote_n"] = await ev("document.querySelectorAll('#edgeTable .enote').length")
            out["table_inside_enote"] = await ev("!!document.querySelector('#edgeTable .enote table')")
            out["overview_gate"] = await ev(
                "[...document.querySelectorAll('#dSummary .dmetric')].map(d=>d.innerText.replace(/\\s+/g,' ')).join(' | ')")
            out["pose_item0"] = await ev("document.querySelector('#list .pose')?.innerText.replace(/\\s+/g,' ')")
            out["pose_bar"] = await ev("document.getElementById('poseBar')?.innerText.replace(/\\s+/g,' ')")
            out["has_object_object"] = await ev(
                "document.getElementById('pane-defect').innerText.includes('[object Object]')")
            out["stats_gate"] = await ev("document.getElementById('stats')?.innerText.replace(/\\s+/g,' ').slice(0,300)")
            return out

        r2 = asyncio.run(session(
            page, f"{SERVE}/?asset={quote('千恋万花-丛雨')}&tab=defect&data={quote(D_FANGNAI)}", steps_fangnai))
        print("PROBE fangnai " + json.dumps(r2, ensure_ascii=False))
        s2 = json.loads(r2["snap"])
        judge("跨资产读数 gate 取自身（9.01 而非指针件 9.11）",
              s2["gate_src"] == "当前 defect json" and abs(s2["gate_mm"] - 9.01) < 0.02,
              f"gate={s2['gate_mm']} src={s2['gate_src']}")
        judge("动作读数无接缝候选池行", "接缝候选池" not in (r2["edge_head"] or ""),
              str(r2["edge_head"])[:120])
        judge("动作读数 enote 结构闭合（table 不被吞）",
              r2["enote_n"] == 1 and r2["table_inside_enote"] is False,
              f"enote_n={r2['enote_n']} table_inside={r2['table_inside_enote']}")
        judge("动作读数披露帧截断", "帧" in (r2["edge_head"] or "") or "帧" in (r2["enote"] or ""),
              str(r2["enote"])[:120])
        judge("bones 两形态无回归", r2["has_object_object"] is False and "undefined" not in (r2["pose_bar"] or ""),
              f"pose_bar={str(r2['pose_bar'])[:90]}")

        bad = [n for n, ok in judges if not ok]
        print(f"PROBE_SUMMARY {len(judges) - len(bad)}/{len(judges)} 通过"
              + (f"｜未过：{bad}" if bad else ""))
    finally:
        edge.terminate()


main()
