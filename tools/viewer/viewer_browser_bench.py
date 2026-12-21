# -*- coding: utf-8 -*-
"""viewer_browser_bench.py — Viewer 真实浏览器端到端基准（CDP + 无头 Chromium）。

    python3 tools/viewer/viewer_browser_bench.py \
        --model small=/path/a.obj --model mid=/path/b.obj --model large=/path/c.obj \
        --cold 3 --warm 5 --json out.json

口径：
- 临时主根 / 报告根 / fixture 根，**不写真实 reports，也不改真实模型**（只复制模型与分件读数）。
- 每次测量都是**全新无头浏览器进程 + 新页面导航**，浏览器缓存关闭（Network.setCacheDisabled）；
  每轮前 touch 临时 status.json（serve 的 60s TTL 到期会后台重跑 run.py status 冲掉夹具）。
- 冷启动：先删临时报告里的 `.viewer-three-v2` 舞台缓存再导航；热缓存：保留缓存再导航。
- 所有时间来自页面内 `performance.now()`（同一时间轴），由注入脚本逐帧采样：
  * ttfb            导航响应的 TTFB（responseStart - navigationStart）
  * boot            `window.__viewerReady && window.__V` 首次为真
  * report_visible  首个变体 chip 可见（变体报告入口已渲染）
  * model_ready     `__V.counts().verts > 0` 且 `#v3dSummary` 已写入 obj_three 读数
  * model_painted   模型就绪后再经过 2 帧（真正提交到屏幕）
  * interactive     模型绘制后连续 3 帧耗时 < 40ms（主线程可响应）
  * drag_changed    交互复核：CDP 真实鼠标拖拽后截图与拖拽前不同（模型确实能转）
  * js_heap_peak/end、long_task_*、fps_after_model（默认 1.2s 观测窗，可用 --observe-ms 调大）、
    gpu_info（calls/triangles/geometries）；百万面软渲染慢帧可用 --paint-timeout-ms/--observe-ms 延长观察
- 可选 `--stale-evidence`：打开一条格式合法但本机不存在的 G1 证据深链，测量拒绝提示出现时间。
- 真实百万面压力基线（默认护栏不变，仅临时子进程放开顶点上限）：
    RIGCHECK_REPORTS_ROOT=/home/user/dev/rigcheck-reports \
    python3 tools/viewer/viewer_browser_bench.py --model huge=/path/real_1.4m.glb \
      --cold 0 --warm 1 --allow-heavy-stage --prebuild-stage --json out.json
  `prebuild` 记录后端完整构建耗时与载荷字节；浏览器 warm 运行记录解析/建网格/首帧/交互。
  真实库目前只有 5.4万/9万/143万/149万面档位，20万/50万/100万/200万原生档位缺样本。
- 快速跨资产切换、连续证据打开与有效 G1「证据就绪时间」在 viewer_task_acceptance.py 与后续扩展中。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.cdp_harness import cdp_session, free_port, serve_process  # noqa: E402
from paths_hash import (ENV_MAIN_ROOT, ENV_REPORTS_ROOT, LOGICAL_TOOL_PREFIX,
                        REPORTS_DIRNAME, TOOL_REPO_ROOT, reports_root)  # noqa: E402
from proc_io import py_argv, write_json  # noqa: E402

SCHEMA = 1
MEASURE_TIMEOUT_S = float(os.environ.get("VB_TIMEOUT", "90"))
PARTS_ROOT = reports_root() / "part"

INIT_SCRIPT = r"""
(() => {
  const M = window.__benchMarks = {
    navStart: performance.now(), boot: null, report: null, model: null, modelError: null,
    modelPainted: null, idle: null, notice: null, errors: [], framesAfterModel: 0,
    minFrameMs: null, maxFrameMs: null, frameDtSum: 0, heapPeak: 0, heapEnd: 0,
    paintStart: null, paintEnd: null, paintFrames: 0, longTasks: [], longTaskSupported: false,
  };
  addEventListener('error', e => M.errors.push(String(e.message || e)));
  addEventListener('unhandledrejection', e => M.errors.push('rej:' + String(e.reason)));
  try {
    new PerformanceObserver(list => {
      for (const e of list.getEntries()) M.longTasks.push({start: e.startTime, dur: e.duration});
    }).observe({entryTypes: ['longtask']});
    M.longTaskSupported = true;
  } catch (e) {}
  let lastT = performance.now(), idleRun = 0;
  const tick = (t) => {
    const dt = t - lastT; lastT = t;
    try {
      if (performance.memory) {
        M.heapPeak = Math.max(M.heapPeak, performance.memory.usedJSHeapSize || 0);
        M.heapEnd = performance.memory.usedJSHeapSize || 0;
      }
    } catch (e) {}
    if (M.boot == null && window.__viewerReady && window.__V) M.boot = performance.now();
    const pick = document.getElementById('v3dPick');
    if (M.report == null && window.__viewerReady && pick && !pick.hidden && pick.querySelector('.chipbtn'))
      M.report = performance.now();
    const sum = document.getElementById('v3dSummary');
    const sumTxt = sum ? sum.innerText : '';
    const verts = (window.__V && window.__V.counts) ? (window.__V.counts().verts || 0) : 0;
    if (M.model == null && verts > 0 && /读数：obj_three|已核验|源件 sha/.test(sumTxt))
      M.model = performance.now();
    if (M.model == null && M.modelError == null && window.__viewerReady
        && /obj_three 生成失败|超过上限|加载失败|load_error/.test(sumTxt))
      M.modelError = performance.now();
    if (M.model != null) {
      M.framesAfterModel++;
      M.frameDtSum += dt;
      let drawn = true;
      try { const gi = window.__V && window.__V.gpuInfo ? window.__V.gpuInfo() : null;
        if (gi) drawn = (gi.calls || 0) > 0 && (gi.geometries || 0) > 0; } catch (e) {}
      if (drawn && M.framesAfterModel >= 2 && M.modelPainted == null) M.modelPainted = t;
      if (M.minFrameMs == null || dt < M.minFrameMs) M.minFrameMs = dt;
      if (M.maxFrameMs == null || dt > M.maxFrameMs) M.maxFrameMs = dt;
      if (dt < 40) idleRun++; else idleRun = 0;
      if (M.idle == null && M.modelPainted != null && idleRun >= 3) M.idle = t;
      if (M.modelPainted != null) {
        if (M.paintStart == null) M.paintStart = t;
        M.paintFrames++;
        M.paintEnd = t;
      }
    }
    const notice = document.getElementById('evidenceRefNotice');
    if (M.notice == null && notice && !notice.hidden && (notice.innerText || '').trim().length > 0)
      M.notice = performance.now();
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
})();
"""


def _readout_stem(obj_rel: str) -> str:
    return os.path.splitext(os.path.basename(obj_rel.replace("\\", "/")))[0]


class TempViewer:
    """临时主根/报告根/fixture 根；启动用本仓库 viewer_serve.py 的临时服务。"""

    def __init__(self, repo: Path):
        self.repo = repo
        self.tmp = Path(tempfile.mkdtemp(prefix="viewer-browser-bench-"))
        self.main = self.tmp / "main"
        self.reports = self.tmp / REPORTS_DIRNAME
        self.fixture = self.tmp / "fixture"
        self.main.mkdir()
        self.reports.mkdir()
        # 页面静态件走 /_rigcheck/defect_viewer/：临时主根下放 _rigcheck 链接指向本仓库。
        os.symlink(str(repo), str(self.main / LOGICAL_TOOL_PREFIX))
        self.assets: dict[str, dict] = {}
        self.port = 0
        self.allow_heavy_stage = False

    def _register_obj(self, a: dict, src: Path):
        """把一个 OBJ 放进已有资产的生成源，并补对应分件读数（仅用于登记状态）。"""
        obj_rel = f"智能网格/{src.name}"
        dst = self.main / a["genrel"] / obj_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        stem = _readout_stem(obj_rel)
        # 复用真实分件读数（仅用于让前端把该版当成“已登记”，不参与模型几何）。
        parts_candidates = sorted(PARTS_ROOT.glob(f"*/{stem}_parts.json"))
        parts_src = parts_candidates[0] if parts_candidates else Path("")
        parts_dst = self.reports / "part" / a["asset"] / f"{stem}_parts.json"
        parts_dst.parent.mkdir(parents=True, exist_ok=True)
        if parts_src.is_file():
            shutil.copyfile(parts_src, parts_dst)
        else:
            # 无既有分件读数就按当前模型现算一份；与舞台同一 build 口径，超上限模型得到空 parts
            # （partmap 仍登记；后续 obj_three 请求会如实返回顶点上限错误）。
            from tools.part.obj_three import build as build_three
            pr = build_three(str(src))
            write_json(parts_dst, {"parts": pr.get("parts") or [], "verts": pr.get("verts"),
                                   "faces": pr.get("faces"),
                                   "raw_components": pr.get("raw_components"),
                                   "tool": "obj_three.build"})
        return obj_rel, parts_src

    def add_model(self, label: str, src: Path):
        asset = f"bench-{label}"
        genrel = f"{asset}/生成源"
        a = {"asset": asset, "genrel": genrel, "obj_rel": "", "obj_rels": [],
             "obj_name": src.name, "src_bytes": src.stat().st_size, "src_path": src}
        obj_rel, parts_src = self._register_obj(a, src)
        a.update(obj_rel=obj_rel, obj_rels=[obj_rel], parts_src=str(parts_src))
        self.assets[label] = a
        self._write_status()

    def add_variant(self, label: str, src: Path):
        """往已有临时资产追加第二版 OBJ，用于真实浏览器里的版本切换场景。"""
        a = self.assets[label]
        obj_rel, _ = self._register_obj(a, src)
        rels = a.setdefault("obj_rels", [a["obj_rel"]])
        if obj_rel == a["obj_rel"] or obj_rel in rels:
            raise ValueError(f"临时资产已有同名版本：{obj_rel}")
        rels.append(obj_rel)
        self._write_status()
        return obj_rel

    def _write_status(self):
        assets = []
        for a in self.assets.values():
            asset, genrel, obj_rel = a["asset"], a["genrel"], a["obj_rel"]
            objs = list(a.get("obj_rels") or [obj_rel])
            assets.append({
                "dir": asset, "flags": [], "status": "ok", "tri": 0, "joints": 0,
                "model_dirs": [{"dir": genrel, "objs": objs, "glbs": []}],
                "outfits": [{"name": "默认", "art": None, "url": None, "has_art": False,
                             "delivered": False, "source": "derived:refs"}],
                "generations": [{"name": "默认·生成源", "dir": genrel, "outfit": "默认",
                                 "obj_count": len(objs)}],
            })
        write_json(self.reports / "status.json", {"generated": "2026-12-21", "assets": assets})

    def serve_env(self):
        env = dict(os.environ)
        env[ENV_MAIN_ROOT] = str(self.main)
        env[ENV_REPORTS_ROOT] = str(self.reports)
        env["RIGCHECK_FIXTURE_DATASOURCES"] = str(self.fixture)
        if self.allow_heavy_stage:
            env["RIGCHECK_STAGE_MAX_VERTS"] = "2500000"
        return env

    def touch_status(self):
        """status.json 的 ttl 是 60s；基准跨分钟运行时若不刷新 mtime，serve 会后台跑
        run.py status 重写临时 status.json，把夹具登记冲掉（实测 60s 后整轮超时）。"""
        sp = self.reports / "status.json"
        if sp.exists():
            os.utime(sp, None)

    def clear_stage_cache(self, label: str):
        d = self.reports / "part" / self.assets[label]["asset"] / ".viewer-three-v2"
        if d.exists():
            shutil.rmtree(d)

    def url(self, label: str, stale_evidence: bool = False) -> str:
        a = self.assets[label]
        if stale_evidence:
            q = (f"?g1ref={'0' * 64}&asset={a['asset']}&model_ref={a['obj_rel']}"
                 "&tab=variant&vtab=3d")
        else:
            q = (f"?asset={a['asset']}&tab=variant&vtab=3d&obj={a['obj_name']}")
        from urllib.parse import quote
        return f"http://127.0.0.1:{self.port}/{LOGICAL_TOOL_PREFIX}/defect_viewer/" + quote(q, safe="?&=/")


async def _eval_json(cdp, expr):
    raw = await cdp.ev(f"JSON.stringify({expr})", await_promise=False, on_error="dict")
    if raw is None:
        return None
    try:
        return json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return None


async def _drag_changes_image(cdp):
    """CDP 真实拖拽一次，返回截图是否变化（模型/场景确实响应）。"""
    box = await _eval_json(cdp, """(() => {
      const c = document.querySelector('#viewport canvas') || document.querySelector('canvas');
      if (!c) return null;
      const r = c.getBoundingClientRect();
      return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height};
    })()""")
    if not box or box.get("w", 0) < 10:
        return False, "no-canvas", None
    import base64
    s0 = (await cdp.cmd("Page.captureScreenshot", format="png"))["data"]
    x, y = box["x"], box["y"]
    await cdp.cmd("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
    for i in range(1, 7):
        await cdp.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x + i * 18, y=y + i * 4,
                      button="left", buttons=1)
        await asyncio.sleep(0.03)
    await cdp.cmd("Input.dispatchMouseEvent", type="mouseReleased", x=x + 108, y=y + 24, button="left", clickCount=1)
    await asyncio.sleep(0.25)
    s1 = (await cdp.cmd("Page.captureScreenshot", format="png"))["data"]
    changed = base64.b64decode(s0) != base64.b64decode(s1)
    after_ms = await cdp.ev("performance.now()", await_promise=False, on_error="dict")
    return changed, ("changed" if changed else "identical"), after_ms


async def vb_eval_now(cdp):
    v = await cdp.ev("performance.now()", await_promise=False, on_error="value")
    return float(v) if isinstance(v, (int, float)) else None


async def measure_once(cdp, viewer: TempViewer, label: str, mode: str, run_id: int,
                       timeout=None, stale_evidence=False, paint_timeout_ms=3000,
                       observe_ms=1200):
    timeout = MEASURE_TIMEOUT_S if timeout is None else timeout
    url = viewer.url(label, stale_evidence=stale_evidence)
    print(f"[bench] {label} {mode}#{run_id} -> {url[:90]}", file=sys.stderr, flush=True)
    # 先落到 about:blank 掐断旧页面渲染/异步回调，再导航目标 URL：
    # 否则上一轮重场景的残留 replaceState 可能与新导航竞争，让新页丢掉深链参数落到资产首页。
    await cdp.go("about:blank")
    await asyncio.sleep(0.2)
    await cdp.go(url)
    t0 = time.perf_counter()
    marks = None
    while time.perf_counter() - t0 < timeout:
        raw = await cdp.ev("window.__benchMarks ? JSON.stringify(window.__benchMarks) : ''",
                           await_promise=False, on_error="dict")
        if isinstance(raw, str) and raw:
            try:
                m = json.loads(raw)
            except Exception:
                m = None
            pnow = await vb_eval_now(cdp) if m and m.get("model") is not None else None
            painted_timeout = pnow is not None and pnow - m["model"] > paint_timeout_ms
            observe_done = (m and m.get("paintEnd") is not None and m.get("paintStart") is not None
                            and m["paintEnd"] - m["paintStart"] >= observe_ms)
            if m and (observe_done or m.get("modelError") is not None
                      or painted_timeout or (stale_evidence and m.get("notice") is not None)):
                marks = m
                break
        await asyncio.sleep(0.05)
    print(f"[bench] {label} {mode}#{run_id} marks_ok={marks is not None}", file=sys.stderr, flush=True)
    rec = {"run_id": run_id, "mode": mode, "label": label, "url": url,
           "ok": marks is not None, "stale_evidence": stale_evidence,
           "paint_timeout_ms": paint_timeout_ms, "observe_ms": observe_ms}
    if marks is None:
        tail = await _eval_json(cdp, "({href: location.href, rs: document.readyState, "
                                    "boot: !!window.__viewerReady, v: !!window.__V, "
                                    "sel: (document.getElementById('gasset')||{}).value || '', "
                                    "res: performance.getEntriesByType('resource').map(e=>e.name.split('/api/')[1]||e.name.split('/').pop()).slice(-12), "
                                    "errs: (window.__benchMarks||{}).errors||[], "
                                    "body: (document.body.innerText||'').slice(0,120), "
                                    "sum: (document.getElementById('v3dSummary')||{}).innerText||''})")
        rec.update(error="timeout", debug=tail)
        print(f"[bench] {label} {mode}#{run_id} TIMEOUT debug={str(tail)[:600]}", file=sys.stderr, flush=True)
        lp = getattr(viewer, "serve_log_path", None)
        if lp:
            try:
                print("[bench] serve tail: " + Path(lp).read_text(errors="replace")[-600:], file=sys.stderr, flush=True)
            except OSError as exc:
                print(f"[bench] serve tail 读取失败: {exc}", file=sys.stderr, flush=True)
        return rec
    nav = await _eval_json(cdp, """(() => {
      const n = performance.getEntriesByType('navigation')[0] || {};
      const res = performance.getEntriesByType('resource').filter(e => e.name.includes('/api/obj-three'))
        .map(e => ({start: e.startTime, responseStart: e.responseStart, end: e.responseEnd,
                    ttfb: e.responseStart - e.startTime, size: e.transferSize, transfer: e.transferSize}));
      return {ttfb: n.responseStart - n.startTime, responseStart: n.responseStart,
              responseEnd: n.responseEnd, domInteractive: n.domInteractive, loadEnd: n.loadEventEnd,
              objThree: res};
    })()""") or {}
    paint = marks.get("modelPainted")
    page_now = await vb_eval_now(cdp)
    gpu_info = await _eval_json(cdp, "window.__V && window.__V.gpuInfo ? window.__V.gpuInfo() : null")
    rec.update({
        "ttfb_ms": round(nav.get("responseStart", 0.0), 3),
        "nav_response_end_ms": round(nav.get("responseEnd", 0.0), 3),
        "boot_ms": round(marks["boot"], 3) if marks.get("boot") is not None else None,
        "report_visible_ms": round(marks["report"], 3) if marks.get("report") is not None else None,
        "model_ready_ms": round(marks["model"], 3) if marks.get("model") is not None else None,
        "model_painted_ms": round(paint, 3) if paint is not None else None,
        "main_thread_idle_ms": round(marks["idle"], 3) if marks.get("idle") is not None else None,
        "min_frame_ms_after_model": round(marks["minFrameMs"], 3) if marks.get("minFrameMs") is not None else None,
        "max_frame_ms_after_model": round(marks["maxFrameMs"], 3) if marks.get("maxFrameMs") is not None else None,
        "notice_ms": round(marks["notice"], 3) if marks.get("notice") is not None else None,
        "obj_three_requests": nav.get("objThree") or [],
        "errors": marks.get("errors") or [],
        "model_error_ms": round(marks["modelError"], 3) if marks.get("modelError") is not None else None,
        "long_task_count": len(marks.get("longTasks") or []),
        "long_task_max_ms": round(max((x.get("dur") or 0 for x in marks.get("longTasks") or []), default=0.0), 3),
        "long_task_total_ms": round(sum((x.get("dur") or 0 for x in marks.get("longTasks") or []), 0.0), 3),
        "js_heap_peak_mb": round((marks.get("heapPeak") or 0) / 1048576.0, 3),
        "js_heap_end_mb": round((marks.get("heapEnd") or 0) / 1048576.0, 3),
        "frames_after_model": marks.get("framesAfterModel") or 0,
        "elapsed_after_model_ms": (round(max(1e-6, page_now - marks["model"]), 3)
                                   if marks.get("model") is not None and page_now is not None else None),
        "fps_after_model": (round((marks.get("paintFrames") or 0) * 1000.0
                                  / max(1e-6, (marks.get("paintEnd") or 0) - (marks.get("paintStart") or 0)), 2)
                            if marks.get("paintFrames") and marks.get("paintEnd") is not None
                            and marks.get("paintStart") is not None else None),
        "gpu_info": gpu_info,
    })
    if not stale_evidence:
        print(f"[bench] {label} {mode}#{run_id} drag begin", file=sys.stderr, flush=True)
        changed, why, drag_at = await _drag_changes_image(cdp)
        print(f"[bench] {label} {mode}#{run_id} drag={changed}/{why} at={drag_at}", file=sys.stderr, flush=True)
        rec["drag_changed"] = changed
        rec["drag_note"] = why
        # 可交互时间：真实拖拽后截图确实变化的那次页面时钟；拖不动则为 None，不拿帧率凑数。
        rec["interactive_ms"] = (round(drag_at, 3) if changed and isinstance(drag_at, (int, float))
                                 else None)
        after = await _eval_json(cdp, "({notice:(document.getElementById('evidenceRefNotice')||{}).innerText||'', "
                                     "sum:(document.getElementById('v3dSummary')||{}).innerText||'', "
                                     "errs:(window.__benchMarks||{}).errors||[]})") or {}
        rec["summary_text"] = (after.get("sum") or "")[:300]
        rec["post_errors"] = after.get("errs") or []
    else:
        after = await _eval_json(cdp, "({notice:(document.getElementById('evidenceRefNotice')||{}).innerText||'', "
                                     "errs:(window.__benchMarks||{}).errors||[]})") or {}
        rec["notice_text"] = (after.get("notice") or "")[:300]
        rec["post_errors"] = after.get("errs") or []
    return rec


async def _measure_fresh(viewer: TempViewer, label: str, mode: str, run_id: int,
                         stale_evidence=False, paint_timeout_ms=3000, observe_ms=1200):
    """每轮一个全新无头浏览器进程：连续导航会累积 WebGL 上下文/渲染线程残留，
    十几轮后偶发页面不再完成启动（空壳/空舞台），进程级隔离把环境泄漏与页面指标分开。"""
    viewer.touch_status()
    async with cdp_session(0, free_port(), with_serve=False, prefix="vb",
                           viewport=(1500, 1150)) as cdp:
        await cdp.emulate(1500, 1150)
        await cdp.cmd("Network.enable")
        await cdp.cmd("Network.setCacheDisabled", cacheDisabled=True)
        await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=INIT_SCRIPT)
        return await measure_once(cdp, viewer, label, mode, run_id, stale_evidence=stale_evidence,
                                  paint_timeout_ms=paint_timeout_ms, observe_ms=observe_ms)


def _prebuild_stage(viewer, label: str, timeout=300.0):
    """基准专用：直接请求一次舞台接口，记录后端完整构建耗时与响应字节数（不计入浏览器指标）。"""
    import urllib.parse as up
    a = viewer.assets[label]
    url = (f"http://127.0.0.1:{viewer.port}/api/obj-three?"
           + up.urlencode({"dir": a["asset"], "obj": a["obj_rel"]}))
    t0 = time.perf_counter()
    rec = {"label": label, "url": url}
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read()
            rec.update(status=r.status, bytes=len(body),
                       seconds=round(time.perf_counter() - t0, 3))
            try:
                d = json.loads(body)
                rec.update(has_positions=bool(d.get("positions")), n_verts=d.get("n_verts"),
                           n_tris=d.get("n_tris"), error=d.get("error"))
            except Exception as exc:
                rec["parse_error"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:
        rec.update(error=f"{type(exc).__name__}: {exc}",
                   seconds=round(time.perf_counter() - t0, 3))
    print(f"[bench] prebuild {label} {rec}", file=sys.stderr, flush=True)
    return rec


async def run_bench(models, repo: Path, cold=3, warm=5, stale_evidence=False,
                    allow_heavy_stage=False, prebuild_stage=False,
                    paint_timeout_ms=3000, observe_ms=1200):
    viewer = TempViewer(repo)
    viewer.allow_heavy_stage = allow_heavy_stage
    viewer.port = free_port()
    serve_cmd = py_argv("-W", "ignore", repo / "tools/viewer/viewer_serve.py", "--port", viewer.port)
    out = {"schema": SCHEMA, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "python": sys.version.split()[0], "cold": cold, "warm": warm,
           "viewport": "1500x1150", "fresh_browser_per_run": True,
           "paint_timeout_ms": paint_timeout_ms, "observe_ms": observe_ms, "models": []}
    try:
        for label, src in models:
            viewer.add_model(label, Path(src))
        # 同一临时 serve 贯穿全程（保留后端进程内缓存，冷/热只由舞台缓存目录决定）。
        with serve_process(serve_cmd, repo, viewer.port, prefix="vb_serve_",
                           env=viewer.serve_env()) as (_serve, log_path):
            viewer.serve_log_path = log_path
            if prebuild_stage:
                out["prebuild"] = {}
                for label, _src in models:
                    out["prebuild"][label] = await asyncio.to_thread(_prebuild_stage, viewer, label)
            for label, src in models:
                m = {"label": label, "asset": viewer.assets[label]["asset"],
                     "src_bytes": Path(src).stat().st_size, "cold_runs": [], "warm_runs": []}
                rid = 0
                for i in range(cold):
                    viewer.clear_stage_cache(label)
                    rid += 1
                    m["cold_runs"].append(await _measure_fresh(viewer, label, "cold", rid,
                                                              paint_timeout_ms=paint_timeout_ms,
                                                              observe_ms=observe_ms))
                for i in range(warm):
                    rid += 1
                    m["warm_runs"].append(await _measure_fresh(viewer, label, "warm", rid,
                                                              paint_timeout_ms=paint_timeout_ms,
                                                              observe_ms=observe_ms))
                if stale_evidence:
                    rid += 1
                    m["stale_evidence"] = await _measure_fresh(viewer, label, "stale-evidence", rid,
                                                              stale_evidence=True,
                                                              paint_timeout_ms=paint_timeout_ms,
                                                              observe_ms=observe_ms)
                out["models"].append(m)
    finally:
        shutil.rmtree(viewer.tmp, ignore_errors=True)
    return out


def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def _pct(xs, p):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    import math
    idx = min(len(xs) - 1, max(0, int(math.ceil(p / 100.0 * len(xs))) - 1))
    return xs[idx]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Viewer 真实浏览器端到端基准（CDP）")
    ap.add_argument("--model", action="append", default=[], metavar="LABEL=PATH")
    ap.add_argument("--cold", type=int, default=3, help="冷启动重复次数")
    ap.add_argument("--warm", type=int, default=5, help="热缓存重复次数")
    ap.add_argument("--stale-evidence", action="store_true", help="额外测一条本机失效 G1 证据深链")
    ap.add_argument("--allow-heavy-stage", action="store_true",
                    help="仅基准用：临时服务放开 obj_three 顶点上限，测量真实百万面舞台代价")
    ap.add_argument("--prebuild-stage", action="store_true",
                    help="仅基准用：浏览器测量前直接预热舞台缓存并记录后端构建耗时/字节数")
    ap.add_argument("--paint-timeout-ms", type=int, default=3000,
                    help="模型就绪后等待首帧提交的上限（毫秒，默认 3000；百万面软渲染可调大）")
    ap.add_argument("--observe-ms", type=int, default=1200,
                    help="绘制后帧率观测窗（毫秒，默认 1200；慢帧资产可调大）")
    ap.add_argument("--json", default="", help="结果 JSON 落点")
    args = ap.parse_args(argv)
    models = []
    for item in args.model:
        label, sep, path = item.partition("=")
        if not sep or not label or not os.path.isfile(path):
            ap.error(f"--model 需要 LABEL=PATH 且文件存在：{item}")
        models.append((label, path))
    if not models:
        ap.error("至少给一个 --model LABEL=PATH")
    report = asyncio.run(run_bench(models, TOOL_REPO_ROOT, cold=args.cold, warm=args.warm,
                                   stale_evidence=args.stale_evidence,
                                   allow_heavy_stage=args.allow_heavy_stage,
                                   prebuild_stage=args.prebuild_stage,
                                   paint_timeout_ms=args.paint_timeout_ms,
                                   observe_ms=args.observe_ms))
    for m in report["models"]:
        ok_cold = [r for r in m["cold_runs"] if r.get("ok")]
        ok_warm = [r for r in m["warm_runs"] if r.get("ok")]
        print(f"[{m['label']}] {m['src_bytes']}B "
              f"cold ttfb={_median([r.get('ttfb_ms') for r in ok_cold])}ms "
              f"boot={_median([r.get('boot_ms') for r in ok_cold])}ms "
              f"report={_median([r.get('report_visible_ms') for r in ok_cold])}ms "
              f"model_ready={_median([r.get('model_ready_ms') for r in ok_cold])}ms "
              f"painted={_median([r.get('model_painted_ms') for r in ok_cold])}ms "
              f"interactive={_median([r.get('interactive_ms') for r in ok_cold])}ms "
              f"min_frame={_median([r.get('min_frame_ms_after_model') for r in ok_cold])}ms | "
              f"warm model_ready p50={_median([r.get('model_ready_ms') for r in ok_warm])}ms "
              f"p95={_pct([r.get('model_ready_ms') for r in ok_warm], 95)}ms "
              f"drag_ok={all(r.get('drag_changed') for r in ok_warm)}")
        if m.get("stale_evidence"):
            s = m["stale_evidence"]
            print(f"    stale-evidence ok={s.get('ok')} notice={s.get('notice_ms')}ms text={str(s.get('notice_text'))[:60]!r}")
    if args.json:
        write_json(args.json, report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())