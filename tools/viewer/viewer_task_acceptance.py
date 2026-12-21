# -*- coding: utf-8 -*-
"""viewer_task_acceptance.py — Viewer 五类真实用户任务验收（CDP + 无头 Chromium）。

    python3 tools/viewer/viewer_task_acceptance.py \
        --model small=/path/a.obj --model large=/path/b.obj \
        --shots-dir /tmp/viewer_task_shots --json /tmp/viewer_task_acceptance.json

覆盖的五个操作任务（每个任务新建无头浏览器进程，浏览器缓存关闭，临时主根/报告根/夹具根，
不写真实 reports，不改真实模型）：
1. 打开失败形变报告：从深链打开到首屏出现最坏形变/超线姿态行；
2. 定位具体缺陷：点姿态排行中的超线姿态，进入 3D 定位并产出叠加线；
3. 切换不同资产：在已高亮旧资产缺陷时切到另一资产，检查旧读数/旧高亮无残留；
4. 打开失效证据：打开一条格式合法但本机不存在的 G1 证据深链，检查拒绝提示；
5. 修复后重新检测：把同一份夹具改为过闸读数并重载，检查页面显示新结论且旧失败读数消失。

每个任务记录：完成耗时（页面 performance.now 毫秒，导航类从文档起点算）、交互耗时
（动作到可见结果）、逻辑操作步数（steps）、模型遮挡面积占比（视口 canvas 采样网格被
DOM 浮层覆盖的比例 %）、页面错误数、验收判据与结果文本。截图走 CDP Page.captureScreenshot
（与 core/cdp_harness.py::Cdp.shot 同一接口），保存到 --shots-dir。

口径限制：
- 夹具形变报告是 testdata/viewer_fixture 的合成读数（8 顶点/12 面），任务 1/2/3/5 的
  “定位/高亮”验证的是 Viewer 交互与状态清理，不是真实资产几何质量。
- 模型使用 --model 传入的真实 OBJ（只复制到临时目录）；任务 3 需要至少两个模型。
- 无头 Chromium 软件渲染的绝对耗时仅作为可重复的相对回归基线。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
for _p in (str(_ROOT), str(_ROOT / "tools" / "viewer")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.cdp_harness import cdp_session, free_port, wait_http  # noqa: E402
from proc_io import write_json  # noqa: E402
import viewer_browser_bench as vb  # noqa: E402

SCHEMA = 1
MEASURE_TIMEOUT_S = float(os.environ.get("VTA_TIMEOUT", "60"))

ACCEPT_INIT = r"""
(() => {
  const M = window.__acceptMarks = {marks: {}, errors: [], switchTarget: null};
  addEventListener('error', e => M.errors.push(String(e.message || e)));
  addEventListener('unhandledrejection', e => M.errors.push('rej:' + String(e.reason)));
  const txt = el => ((el && (el.innerText || el.textContent)) || '').trim();
  const visible = el => !!(el && !el.hidden && el.offsetParent !== null && el.getClientRects().length);
  const mark = (k, ok) => { if (M.marks[k] == null && ok) M.marks[k] = performance.now(); };
  let frames = 0;
  const tick = () => {
    mark('boot', !!(window.__viewerReady && window.__V));
    const dsum = document.getElementById('dSummary');
    mark('defectReport', visible(dsum) && !!dsum.querySelector('[data-testid="vw-defect-metric"]')
      && /最坏形变/.test(txt(dsum)));
    mark('poseRow', visible(document.querySelector('#dPoseTable button.pc-row')));
    const stage = document.getElementById('dViewStage');
    mark('defectStage', visible(stage));
    if (visible(stage)) {
      frames++;
      mark('defectPainted', frames >= 3);
    }
    const pick = document.getElementById('v3dPick');
    mark('variantReport', !!(window.__viewerReady && pick && !pick.hidden));
    const sum = document.getElementById('v3dSummary');
    const verts = (window.__V && window.__V.counts) ? (window.__V.counts().verts || 0) : 0;
    mark('variantModel', verts > 0 && /读数：obj_three|已核验|源件 sha/.test(txt(sum)));
    if (verts > 0) {
      frames++;
      mark('variantPainted', frames >= 3);
    }
    const notice = document.getElementById('evidenceRefNotice');
    mark('notice', visible(notice) && txt(notice).length > 0);
    const card = document.getElementById('v3dG1Card');
    mark('card', visible(card) && !!card.querySelector('.evidence-card-body'));
    mark('cardAction', visible(card) && !!card.querySelector('.evidence-card-action'));
    const target = M.switchTarget;
    const sel = document.getElementById('gasset');
    if (target && !M.marks.switchDone && window.__V && window.__V.snapshot
        && sel && sel.value === target && window.__V.snapshot().asset === target
        && !/24\.5|thigh_R/i.test(txt(dsum))) {
      M.marks.switchDone = performance.now();
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
})();
"""

_OCCLUSION_JS = r"""(() => {
  const c = document.getElementById('c') || document.querySelector('#viewport canvas') || document.querySelector('canvas');
  if (!c) return null;
  const r = c.getBoundingClientRect();
  if (r.width < 10 || r.height < 10) return null;
  let covered = 0, total = 0;
  for (let i = 0; i < 24; i++) for (let j = 0; j < 18; j++) {
    const x = r.left + (i + .5) / 24 * r.width, y = r.top + (j + .5) / 18 * r.height;
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
    total++;
    const top = document.elementFromPoint(x, y);
    if (top && top !== c && !c.contains(top)) covered++;
  }
  return total ? Math.round(1000 * covered / total) / 10 : null;
})()"""


def _has_over(text: str) -> bool:
    """行文本里的“超线 N”是否真为非零超线边（排除“超线 0”）。"""
    return re.search(r"超线\s*[1-9]", text or "") is not None


def _fetch_json(url: str):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def _setup_fixture(viewer: vb.TempViewer, repo: Path):
    """把夹具放到主根下（静态 URL 可读），并给临时资产补指针 GLB 让形变读数归属精确匹配。"""
    viewer.fixture = viewer.main / "testdata" / "viewer_fixture"
    viewer.fixture.mkdir(parents=True)
    sp = viewer.reports / "status.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    for a in st["assets"]:
        a["files"] = {"glb": {"raw": f"rigcheck-dist/{a['dir']}/默认/{a['dir']}.glb"}}
    sp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    src = repo / "testdata" / "viewer_fixture" / "defect" / "千恋万花-丛雨" / "defect_congyu_sym_animated.json"
    raw = json.loads(src.read_text(encoding="utf-8"))
    raw["glb"] = f"rigcheck-dist/{viewer.assets['small']['asset']}/默认/{viewer.assets['small']['asset']}.glb"
    raw["outfit"] = "默认"
    dst = viewer.fixture / "defect" / viewer.assets["small"]["asset"]
    dst.mkdir(parents=True)
    fp = dst / f"defect_{viewer.assets['small']['asset']}.json"
    fp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return fp, raw


def _fixed_report(raw: dict):
    fixed = json.loads(json.dumps(raw))
    for p in fixed.get("poses", []):
        p["max_mm"] = 0.8
        p["over"] = 0
        p["edges"] = []
        p["seam"] = []
        p["seam_over"] = 0
        p["seam_p95_mm"] = 0.0
    fixed["seam_worst_mm"] = 0.0
    fixed["seam_over_total"] = 0
    fixed["severity"] = [0] * len(fixed.get("severity") or [])
    return fixed


async def _page(viewer: vb.TempViewer, url: str, fn):
    viewer.touch_status()
    async with cdp_session(0, free_port(), with_serve=False, prefix="vta", viewport=(1500, 1150)) as cdp:
        await cdp.emulate(1500, 1150)
        await cdp.cmd("Network.enable")
        await cdp.cmd("Network.setCacheDisabled", cacheDisabled=True)
        await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=ACCEPT_INIT)
        await cdp.go("about:blank")
        await asyncio.sleep(0.15)
        await cdp.go(url)
        return await fn(cdp)


async def _wait_mark(cdp, name: str, timeout=None):
    timeout = MEASURE_TIMEOUT_S if timeout is None else timeout
    expr = f"!!(window.__acceptMarks && window.__acceptMarks.marks[{json.dumps(name)}] != null)"
    return await cdp.wait(expr, timeout)


async def _marks(cdp):
    raw = await cdp.ev("JSON.stringify(window.__acceptMarks || {})", await_promise=False, on_error="dict")
    try:
        return json.loads(raw) if isinstance(raw, str) and raw else {}
    except Exception:
        print(f"[task] __acceptMarks 解析失败: {raw!r:.120}", file=sys.stderr)
        return {}


async def _obs(cdp):
    v = await vb._eval_json(cdp, """({
      href: location.href,
      asset: (document.getElementById('gasset') || {}).value || '',
      snap: (() => { const s = window.__V && window.__V.snapshot && window.__V.snapshot();
        return s ? {asset:s.asset, tab:s.tab, sel_pose:s.sel_pose, visible:s.visible,
                    edges_listed:s.edges_listed, edges_total:s.edges_total} : null; })(),
      dSummary: ((document.getElementById('dSummary') || {}).innerText || '').slice(0, 300),
      dWarn: (() => { const w = document.getElementById('dWarn');
        return w ? {hidden:w.hidden, bad:w.classList.contains('bad'), text:(w.innerText || '').slice(0, 160)} : null; })(),
      dRows: [...document.querySelectorAll('#dPoseTable button.pc-row')].map(b =>
        (b.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 120)),
      stageHidden: (document.getElementById('dViewStage') || {}).hidden,
      tab3dOn: !!(document.getElementById('dTab3D') && /\\bon\\b/.test(document.getElementById('dTab3D').className)),
      hlTraceHidden: (document.getElementById('hlTrace') || {}).hidden,
      notice: (() => { const n = document.getElementById('evidenceRefNotice');
        return n ? {hidden:n.hidden, text:(n.innerText || '').slice(0, 260)} : null; })(),
      cardHidden: (document.getElementById('v3dG1Card') || {}).hidden,
      verts: (window.__V && window.__V.counts) ? (window.__V.counts().verts || 0) : 0,
    })""") or {}
    v["occlusion_pct"] = await vb._eval_json(cdp, _OCCLUSION_JS)
    return v


def _rec(task: str, ok: bool, steps: list, duration_ms, interaction_ms, obs: dict,
         marks: dict, screenshots: list, checks: dict, errors=None):
    page_errors = (marks.get("errors") or []) + (errors or [])
    return {
        "task": task, "ok": bool(ok), "steps": steps, "step_count": len(steps),
        "duration_ms": round(duration_ms, 1) if isinstance(duration_ms, (int, float)) else None,
        "interaction_ms": round(interaction_ms, 1) if isinstance(interaction_ms, (int, float)) else None,
        "occlusion_pct": obs.get("occlusion_pct"),
        "error_count": len(page_errors), "errors": page_errors[:10],
        "checks": checks, "observation": obs, "marks": marks.get("marks") or {},
        "screenshots": screenshots,
    }


def _click_js(cdp, sel: str):
    """返回元素中心坐标；由调用方通过 CDP Input 真实点击。"""
    return vb._eval_json(cdp, f"""(() => {{
      const b = document.querySelector({json.dumps(sel)});
      if (!b) return null;
      const r = b.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return null;
      return {{x: r.left + r.width / 2, y: r.top + r.height / 2}};
    }})()""")


async def _click(cdp, sel: str):
    p = await _click_js(cdp, sel)
    if not p:
        return False
    for typ in ("mousePressed", "mouseReleased"):
        await cdp.cmd("Input.dispatchMouseEvent", type=typ, x=p["x"], y=p["y"], button="left", clickCount=1)
    return True


def _defect_url(viewer: vb.TempViewer, data_file: str) -> str:
    from urllib.parse import quote
    a = viewer.assets["small"]["asset"]
    q = f"?asset={a}&tab=defect&data={data_file}&dtab=overview"
    return f"http://127.0.0.1:{viewer.port}/_rigcheck/defect_viewer/" + quote(q, safe="?&=/%")


async def task_open_failure_report(viewer, data_file, shots: Path):
    name = "open_failure_report"
    url = _defect_url(viewer, data_file)

    async def run(cdp):
        await _wait_mark(cdp, "defectReport")
        await asyncio.sleep(0.15)
        obs = await _obs(cdp)
        marks = await _marks(cdp)
        shot = shots / f"{name}.png"
        await cdp.shot(str(shot))
        duration = (marks.get("marks") or {}).get("defectReport")
        checks = {
            "report_visible": (marks.get("marks") or {}).get("defectReport") is not None,
            "worst_deform_shown": "最坏形变" in obs.get("dSummary", "") and "mm" in obs.get("dSummary", ""),
            "over_pose_row_shown": any(_has_over(r) for r in obs.get("dRows") or []),
            "no_bad_ownership_warning": not (obs.get("dWarn") or {}).get("bad"),
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return _rec(name, ok, ["打开失败形变报告链接"], duration, duration, obs, marks,
                    [str(shot)], checks)

    return await _page(viewer, url, run)


async def task_locate_defect(viewer, data_file, shots: Path):
    name = "locate_defect"
    url = _defect_url(viewer, data_file)

    async def run(cdp):
        await _wait_mark(cdp, "poseRow")
        idx = await vb._eval_json(cdp, "(document.querySelector('#dPoseTable button.pc-row')||{}).dataset?.poseIndex ?? null")
        await cdp.ev("window.__acceptMarks.marks.action = performance.now()", await_promise=False, on_error="dict")
        clicked = await _click(cdp, "#dPoseTable button.pc-row")
        await _wait_mark(cdp, "defectPainted")
        await asyncio.sleep(0.15)
        obs = await _obs(cdp)
        marks = await _marks(cdp)
        shot = shots / f"{name}.png"
        await cdp.shot(str(shot))
        m = marks.get("marks") or {}
        duration = m.get("defectPainted")
        interaction = (m.get("defectPainted") - m.get("action")) if m.get("action") is not None and m.get("defectPainted") is not None else None
        snap = obs.get("snap") or {}
        checks = {
            "pose_clicked": bool(clicked),
            "entered_3d_stage": obs.get("stageHidden") is False and obs.get("tab3dOn") is True,
            "selected_clicked_pose": snap.get("sel_pose") == (int(idx) if idx is not None else -1),
            "deform_overlay_present": (snap.get("visible") or {}).get("deform", 0) > 0,
            "edge_list_present": (snap.get("edges_listed") or 0) > 0,
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return _rec(name, ok, [f"在报告首屏点击超线姿态行 #{idx} 进入 3D 定位"], duration, interaction,
                    obs, marks, [str(shot)], checks)

    return await _page(viewer, url, run)


async def task_switch_asset(viewer, data_file, shots: Path):
    name = "switch_asset"
    url = _defect_url(viewer, data_file)
    target = viewer.assets["large"]["asset"]

    async def run(cdp):
        await _wait_mark(cdp, "poseRow")
        await _click(cdp, "#dPoseTable button.pc-row")
        await _wait_mark(cdp, "defectPainted")
        before = await _obs(cdp)
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        await cdp.ev("window.__acceptMarks.switchTarget = " + json.dumps(target), await_promise=False, on_error="dict")
        await cdp.ev("""(() => {
          const s = document.getElementById('gasset');
          window.__acceptMarks.marks.action = performance.now();
          s.value = %s;
          s.dispatchEvent(new Event('change', {bubbles: true}));
        })()""" % json.dumps(target), await_promise=False, on_error="dict")
        await _wait_mark(cdp, "switchDone")
        await asyncio.sleep(0.2)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        m = marks.get("marks") or {}
        duration = (m.get("switchDone") - m.get("action")) if m.get("switchDone") is not None and m.get("action") is not None else None
        checks = {
            "old_highlight_existed": ((before.get("snap") or {}).get("visible") or {}).get("deform", 0) > 0,
            "new_asset_selected": after.get("asset") == target and (after.get("snap") or {}).get("asset") == target,
            "old_failure_text_gone": "24.5" not in after.get("dSummary", "") and "thigh_R" not in after.get("dSummary", ""),
            "old_rows_gone": not after.get("dRows"),
            "old_stage_hidden": after.get("stageHidden") is True,
            "old_trace_hidden": after.get("hlTraceHidden") is True,
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["在失败报告点姿态行激活高亮", f"在顶栏切换到另一资产 {target}"],
                       duration, duration, after, marks, [str(shot_before), str(shot_after)], checks),
                "before": before, "after": after}

    return await _page(viewer, url, run)


async def task_stale_evidence(viewer, data_file, shots: Path):
    name = "stale_evidence"
    url = viewer.url("small", stale_evidence=True)

    async def run(cdp):
        await _wait_mark(cdp, "notice")
        await asyncio.sleep(0.15)
        obs = await _obs(cdp)
        marks = await _marks(cdp)
        shot = shots / f"{name}.png"
        await cdp.shot(str(shot))
        duration = (marks.get("marks") or {}).get("notice")
        text = ((obs.get("notice") or {}).get("text") or "")
        checks = {
            "notice_visible": (obs.get("notice") or {}).get("hidden") is False,
            "explains_stale_evidence": "同版源件" in text or "不会换版" in text,
            "no_evidence_card_claim": obs.get("cardHidden") is True,
            "model_not_loaded_as_substitute": (obs.get("verts") or 0) == 0,
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return _rec(name, ok, ["打开失效 G1 证据深链"], duration, duration, obs, marks,
                    [str(shot)], checks)

    return await _page(viewer, url, run)


async def task_retest_after_fix(viewer, fixture_path: Path, raw: dict, shots: Path):
    name = "retest_after_fix"
    url = _defect_url(viewer, f"/testdata/viewer_fixture/defect/{viewer.assets['small']['asset']}/defect_{viewer.assets['small']['asset']}.json")

    async def run(cdp):
        await _wait_mark(cdp, "defectReport")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        fixture_path.write_text(json.dumps(_fixed_report(raw), ensure_ascii=False), encoding="utf-8")
        await cdp.go(url)
        await _wait_mark(cdp, "defectReport")
        await asyncio.sleep(0.15)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        duration = (marks.get("marks") or {}).get("defectReport")
        checks = {
            "before_showed_failure": "24.5" in before.get("dSummary", "") and any(_has_over(r) for r in before.get("dRows") or []),
            "after_shows_fixed_reading": "0.8mm" in after.get("dSummary", "").replace(" ", "") or "0.8" in after.get("dSummary", ""),
            "old_failure_gone": "24.5" not in after.get("dSummary", "") and "thigh_R" not in after.get("dSummary", ""),
            "after_rows_not_over": bool(after.get("dRows")) and all(not _has_over(r) for r in after.get("dRows") or []),
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["修复夹具读数后重新加载报告"], duration, duration, after, marks,
                       [str(shot_before), str(shot_after)], checks),
                "before": before, "after": after}

    return await _page(viewer, url, run)


async def _warm(viewer: vb.TempViewer, label: str):
    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        return True

    return await _page(viewer, viewer.url(label), run)


async def run_acceptance(models, repo: Path, shots_dir: Path):
    if len(models) < 2:
        raise ValueError("任务验收需要至少两个 --model（small=... large=...）用于切换资产场景")
    shots_dir.mkdir(parents=True, exist_ok=True)
    viewer = vb.TempViewer(repo)
    viewer.port = free_port()
    old_env = {}
    serve = None
    serve_log = None
    out = {
        "schema": SCHEMA, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version.split()[0], "viewport": "1500x1150",
        "shots_dir": str(shots_dir), "models": [{"label": k, "path": str(v)} for k, v in models],
        "tasks": [],
    }
    try:
        for label, src in models:
            viewer.add_model(label, Path(src))
        fixture_path, raw = _setup_fixture(viewer, repo)
        old_env = viewer.env()
        serve_log = tempfile.NamedTemporaryFile(prefix="vta_serve_", suffix=".log", delete=False)
        serve = subprocess.Popen(
            [sys.executable, "-W", "ignore", str(repo / "tools/viewer/viewer_serve.py"),
             "--port", str(viewer.port)], cwd=str(repo), stdout=serve_log, stderr=subprocess.STDOUT)
        if not wait_http(f"http://127.0.0.1:{viewer.port}/api/status",
                         lambda d: isinstance(d, dict) and "assets" in d, 30,
                         exited=lambda: serve.poll() is not None):
            raise RuntimeError("临时 viewer_serve 未就绪：" + Path(serve_log.name).read_text(errors="replace")[-400:])
        entries = _fetch_json(f"http://127.0.0.1:{viewer.port}/api/datasources")
        hit = next((e for e in entries if e.get("asset") == viewer.assets["small"]["asset"]), None)
        if not hit:
            raise RuntimeError("临时夹具未出现在 /api/datasources：" + repr(entries)[:400])
        data_file = hit["file"]
        out["fixture"] = {"asset": viewer.assets["small"]["asset"], "data_file": data_file,
                          "path": str(fixture_path), "synthetic": True}
        for label, _ in models[:2]:
            await _warm(viewer, label)
        tasks = [
            ("open_failure_report", lambda: task_open_failure_report(viewer, data_file, shots_dir)),
            ("locate_defect", lambda: task_locate_defect(viewer, data_file, shots_dir)),
            ("switch_asset", lambda: task_switch_asset(viewer, data_file, shots_dir)),
            ("stale_evidence", lambda: task_stale_evidence(viewer, data_file, shots_dir)),
            ("retest_after_fix", lambda: task_retest_after_fix(viewer, fixture_path, raw, shots_dir)),
        ]
        for name, fn in tasks:
            print(f"[task] {name} ...", file=sys.stderr, flush=True)
            try:
                rec = await fn()
            except Exception as exc:
                rec = {"task": name, "ok": False, "error": f"{type(exc).__name__}: {exc}",
                       "steps": [], "step_count": 0}
            out["tasks"].append(rec)
            print(f"[task] {name} ok={rec.get('ok')} duration_ms={rec.get('duration_ms')} "
                  f"steps={rec.get('step_count')} occlusion={rec.get('occlusion_pct')}", file=sys.stderr, flush=True)
        return out
    finally:
        if serve is not None:
            serve.terminate()
            try:
                serve.wait(timeout=5)
            except subprocess.TimeoutExpired:
                serve.kill()
        for k, val in old_env.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val
        shutil.rmtree(viewer.tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Viewer 五类真实用户任务验收（CDP 无头浏览器）")
    ap.add_argument("--model", action="append", default=[], metavar="LABEL=PATH",
                    help="真实 OBJ 模型，可重复；任务 3 需要至少两个（如 small=... large=...）")
    ap.add_argument("--shots-dir", default="/tmp/viewer_task_shots", help="截图输出目录")
    ap.add_argument("--json", default="", help="可选：完整结果写入 JSON")
    a = ap.parse_args(argv)
    models = []
    for spec in a.model:
        if "=" not in spec:
            ap.error(f"--model 需要 LABEL=PATH：{spec}")
        label, path = spec.split("=", 1)
        if not Path(path).is_file():
            ap.error(f"模型不存在：{path}")
        models.append((label, Path(path)))
    if len(models) < 2:
        ap.error("至少传两个 --model（small=... large=...）")
    repo = Path(__file__).resolve().parents[2]
    res = asyncio.run(run_acceptance(models, repo, Path(a.shots_dir)))
    if a.json:
        write_json(Path(a.json), res)
    for t in res["tasks"]:
        print(f"{t['task']:<20} ok={str(t.get('ok')):<5} duration_ms={t.get('duration_ms')} "
              f"interaction_ms={t.get('interaction_ms')} steps={t.get('step_count')} "
              f"occlusion_pct={t.get('occlusion_pct')} errors={t.get('error_count')}")
    return 0 if all(t.get("ok") for t in res["tasks"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
