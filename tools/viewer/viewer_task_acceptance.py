# -*- coding: utf-8 -*-
"""viewer_task_acceptance.py — Viewer 五类真实用户任务验收 + 有效 G1 证据卡 + 同资产版本切换（CDP + 无头 Chromium）。

    python3 tools/viewer/viewer_task_acceptance.py \
        --model small=/path/a.obj --model large=/path/b.obj \
        --shots-dir /tmp/viewer_task_shots --json /tmp/viewer_task_acceptance.json

覆盖的七个操作场景（五个历史任务 + 两项补充，每个场景新建无头浏览器进程，浏览器缓存关闭，
临时主根/报告根/夹具根，不写真实 reports，不改真实模型）：
1. 打开失败形变报告：从深链打开到首屏出现最坏形变/超线姿态行；
2. 定位具体缺陷：点姿态排行中的超线姿态，进入 3D 定位并产出叠加线；
3. 切换不同资产：在已高亮旧资产缺陷时切到另一资产，检查旧读数/旧高亮无残留；
4. 打开失效证据：打开一条格式合法但本机不存在的 G1 证据深链，检查拒绝提示；
5. 修复后重新检测：把同一份夹具改为过闸读数并重载，检查页面显示新结论且旧失败读数消失；
6. 有效 G1 证据卡（补充）：打开本机同版核验通过的真实 G1 深链，检查共享证据卡与「定位」高亮；
7. 同资产切换版本（补充）：同一资产追加第二版 OBJ，点击另一版 chip 的紧邻帧必须撤下旧网格/
   旧读数并显示加载态，加载完成后再落定新版（防止“选 B 看 A”）。

每个任务记录：完成耗时（页面 performance.now 毫秒，导航类从文档起点算）、交互耗时
（动作到可见结果）、逻辑操作步数（steps）、模型遮挡面积占比（视口 canvas 采样网格被
DOM 浮层覆盖的比例 %）、页面错误数、验收判据与结果文本。截图走 CDP Page.captureScreenshot
（与 core/cdp_harness.py::Cdp.shot 同一接口），保存到 --shots-dir。

口径限制：
- 夹具形变报告是 testdata/viewer_fixture 的合成读数（8 顶点/12 面），任务 1/2/3/5 的
  “定位/高亮”验证的是 Viewer 交互与状态清理，不是真实资产几何质量。
- 模型使用 --model 传入的真实 OBJ（只复制到临时目录）；任务 3 需要至少两个模型。
- 场景 7 会把第二个真实模型追加为 small 资产的第二版，并清掉该资产舞台磁盘缓存以暴露
  加载态；它验证版本切换时的清场与落定顺序，不衡量多版本渲染质量。
- 补充场景 6 在真实小模型上现跑 g1gate（或读取 --g1gate-json 的真实报告），把真实 SELF_INTERSECT
  face_a/face_b 证据写入临时 asset.json；校验真实面序摘要与舞台三角索引一致，点击定位后页面面集合
  必须逐项等于报告证据面号，不再使用构造面号。
- 无头 Chromium 软件渲染的绝对耗时仅作为可重复的相对回归基线。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import time
import zlib
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlencode

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
for _p in (str(_ROOT), str(_ROOT / "tools" / "viewer")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.cdp_harness import cdp_session, free_port, serve_process  # noqa: E402
from paths_hash import (DIST_DIRNAME, LOGICAL_TOOL_PREFIX, TOOL_REPO_ROOT, bytes_digest, sha256_file)  # noqa: E402
from proc_io import py_argv, run_capture, write_json  # noqa: E402
import viewer_browser_bench as vb  # noqa: E402
from real_geometry_evidence_verify import verify_geometry, verify_highlight  # noqa: E402

SCHEMA = 1
MEASURE_TIMEOUT_S = float(os.environ.get("VTA_TIMEOUT", "60"))

ACCEPT_INIT = r"""
(() => {
  const M = window.__acceptMarks = {marks: {}, errors: [], switchTarget: null, switchVariantTarget: null};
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
    const vc = (window.__V && window.__V.counts) ? window.__V.counts() : null;
    const targetName = M.switchVariantTarget;
    if (targetName && M.marks.switchVariantDone == null && vc && vc.meshVisible === true
        && (vc.verts || 0) > 0 && /读数：obj_three|已核验|源件 sha/.test(txt(sum))) {
      const on = [...document.querySelectorAll('#v3dPick .chipbtn.on')].map(b => b.dataset.n);
      const base = String(targetName).split('/').pop().replace(/\.[^.]+$/, '');
      if (on.length === 1 && on[0] === targetName && txt(sum).includes(base))
        M.marks.switchVariantDone = performance.now();
    }
    if (M.marks.stageRetryReady == null && window.__V && window.__V.stageState
        && window.__V.stageState().state === 'READY' && vc && vc.meshVisible === true && (vc.verts || 0) > 0)
      M.marks.stageRetryReady = performance.now();
    const notice = document.getElementById('evidenceRefNotice');
    mark('notice', visible(notice) && txt(notice).length > 0);
    const card = document.getElementById('v3dG1Card');
    mark('card', visible(card) && !!card.querySelector('.evidence-card-body'));
    mark('cardAction', visible(card) && !!card.querySelector('.evidence-card-action'));
    mark('highlighted', visible(card) && !!card.querySelector('.evidence-card-action[aria-pressed="true"]')
      && visible(document.getElementById('hlTrace')));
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


def _solid_png(rgba=(48, 120, 160, 255), w=96, h=96):
    raw = b"".join(b"\x00" + bytes(rgba) * w for _ in range(h))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _setup_fixture(viewer: vb.TempViewer, repo: Path):
    """把夹具放到主根下（静态 URL 可读），并给临时资产补指针 GLB 让形变读数归属精确匹配。"""
    viewer.fixture = viewer.main / "testdata" / "viewer_fixture"
    viewer.fixture.mkdir(parents=True)
    sp = viewer.reports / "status.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    fixture_sha = "e" * 64
    for a in st["assets"]:
        a["files"] = {"glb": {"raw": f"{DIST_DIRNAME}/{a['dir']}/默认/{a['dir']}.glb"}}
    small = viewer.assets["small"]["asset"]
    srec = next(a for a in st["assets"] if a["dir"] == small)
    srec["asset_id"] = small
    srec["files"]["blend"] = {"exists": True, "freeze_sha": fixture_sha}
    srec["pose_evidence"] = {
        "schema": "pose_evidence_v1", "tool_rev": 2,
        "asset": {"id": small, "dir": small, "label": small,
                  "version": {"source_file": "fixture.blend", "source_kind": "blend",
                              "source_sha256": fixture_sha, "geo_hash": "fixturegeo"}},
        "formal": {"verdict": "FAIL CLOTH", "is_formal_authority": True,
                   "worst": {"cloth": {"p999": 81.1, "max": 83.2, "part": "body"}}},
        "shadow": {"enabled": True, "observation_only": True, "mode": "risk",
                   "verdict_shadow": "FAIL CLOTH", "new_class_fail": [], "delta_p999": {},
                   "extra_poses": 12, "impact": "observation_only_never_changes_formal_verdict_or_exit_code"},
        "localization": [{"part": "body", "class": "cloth", "p999": 81.1,
                          "bone": "upperarm_L", "deg": 45.0, "spike_rate": 0.1,
                          "target": {"schema": "pose_localization_v1", "mesh_id": "body",
                                     "mesh_part": "body", "mesh_source_hash": "fixture-mesh",
                                     "mesh_scope_source_hash": "fixture-scope",
                                     "face_order_hash": "fixture-face-order",
                                     "space": "gltf_yup_world", "vertex_offset": 0, "vertex_count": 8,
                                     "vertex_ids": [4, 5, 6, 7], "face_ids": [2, 3],
                                     "bone": "upperarm_L", "pose_deg": 45.0, "class": "cloth"}}],
        "shadow_localization": [],
        "isolation": {"formal_equal_when_shadow_on": True,
                      "shadow_never_changes_formal_verdict": True,
                      "layers": ["formal", "shadow", "localization", "shadow_localization"]},
    }
    write_json(sp, st)
    src = repo / "testdata" / "viewer_fixture" / "defect" / "千恋万花-丛雨" / "defect_congyu_sym_animated.json"
    raw = json.loads(src.read_text(encoding="utf-8"))
    raw["glb"] = f"{DIST_DIRNAME}/{viewer.assets['small']['asset']}/默认/{viewer.assets['small']['asset']}.glb"
    raw["outfit"] = "默认"
    raw["mesh_scope_source_hash"] = "fixture-scope"
    raw["mesh_source_hashes"] = {"body": "fixture-mesh"}
    raw["mesh_face_order_hashes"] = {"body": "fixture-face-order"}
    dst = viewer.fixture / "defect" / viewer.assets["small"]["asset"]
    dst.mkdir(parents=True)
    fp = dst / f"defect_{viewer.assets['small']['asset']}.json"
    write_json(fp, raw)
    return fp, raw


def _setup_g1_fixture(viewer: vb.TempViewer, repo: Path, g1gate_json: str = ""):
    """用真实 g1gate 深穿报告构造本机可核验的 G1 证据（面号来自真实检测，不是构造值）。"""
    from core.gate_codes import g1_finding_ref
    asset = viewer.assets["small"]["asset"]
    a = viewer.assets["small"]
    primary_rel = a["obj_rel"].replace("\\", "/")
    model_path = viewer.main / a["genrel"] / primary_rel
    if not model_path.is_file():
        raise RuntimeError(f"临时小模型不存在：{model_path}")
    report_path = Path(g1gate_json) if g1gate_json else viewer.tmp / "real_g1gate.json"
    if not g1gate_json:
        g1gate_script = repo / "tools" / "gate" / "g1gate.py"
        cp = run_capture(py_argv("-W", "ignore", g1gate_script, model_path, "--json", report_path),
                         cwd=repo, timeout=240)
        if not report_path.is_file():
            tail = ((cp.stdout or "") + "\n" + (cp.stderr or ""))[-1200:]
            raise RuntimeError(f"真实 g1gate 未产出报告（rc={cp.returncode}）：{tail}")
    rep = json.loads(report_path.read_text(encoding="utf-8"))
    rows = [c for c in (rep.get("checks") or [])
            if isinstance(c, dict) and c.get("code") == "SELF_INTERSECT"]
    if len(rows) != 1:
        raise RuntimeError(f"真实 g1gate 报告缺唯一 SELF_INTERSECT 行（{len(rows)} 行）")
    row = rows[0]
    if row.get("exec") != "OK" or row.get("level") not in ("BLOCKED", "WARN") or not row.get("evidence"):
        raise RuntimeError("真实 g1gate SELF_INTERSECT 未给出可定位 evidence（需 BLOCKED/WARN + exec=OK）")

    pm = _fetch_json(f"http://127.0.0.1:{viewer.port}/api/partmap?dir={quote(asset)}")
    variant = next((v for v in (pm.get("variants") or []) if v.get("registered")
                    and str(v.get("name") or "").replace("\\", "/").endswith(primary_rel)), None)
    if not variant or not variant.get("model_ref"):
        raise RuntimeError("临时模型未登记到 partmap，无法构造 G1 证据夹具")
    model_ref = variant["model_ref"]
    q = urlencode({"dir": asset, "obj": model_ref, "exact": "1"})
    stage = _fetch_json(f"http://127.0.0.1:{viewer.port}/api/obj-three?{q}")
    tris = stage.get("triangles")
    full_sha = stage.get("stage_source_sha256")
    if not tris or not full_sha:
        raise RuntimeError("临时舞台缺 triangles/stage_source_sha256，无法核对 G1 证据")
    short_sha = full_sha[:16]
    face_count = len(tris) // 3
    idx_sha = bytes_digest(struct.pack("<%dI" % len(tris), *tris))
    order = row.get("face_order") or {}
    if rep.get("src_sha") != short_sha or order.get("source_sha256") != full_sha:
        raise RuntimeError("真实 g1gate 源件摘要与当前小模型不一致，禁止套用旧面号")
    if order.get("indices_sha256") != idx_sha:
        raise RuntimeError("真实 g1gate 三角面序与当前舞台不一致，禁止套用面号")
    if (rep.get("readouts") or {}).get("tri_equiv") != face_count:
        raise RuntimeError("真实 g1gate 三角面数与当前舞台不一致")
    faces = sorted({int(f) for e in row["evidence"]
                    for f in (e.get("face_a"), e.get("face_b")) if isinstance(f, int)})
    if not faces or any(f < 0 or f >= face_count for f in faces):
        raise RuntimeError(f"真实 g1gate 证据面号越界：{faces} / {face_count}")
    proof = verify_geometry(str(model_path), rep, stage)
    if not proof.get("ok"):
        raise RuntimeError(f"真实 G1 几何身份复核失败：{proof.get('errors')}")
    stage_path = viewer.tmp / "real_g1_stage.json"
    write_json(stage_path, stage)
    tool_rev = rep.get("g1gate_rev") or rep.get("tool_rev") or 9
    g1 = {"verdict": rep.get("verdict"), "tool_rev": tool_rev, "src_file": variant["name"],
          "src_sha256": short_sha, "readouts": rep.get("readouts") or {},
          "checks": [row], "source_ref": {"asset": asset, "model": model_ref}}
    ref = g1_finding_ref({"asset": asset, "model": model_ref}, short_sha, tool_rev,
                         g1["verdict"], [row])
    if not ref:
        raise RuntimeError("G1 证据引用计算失败")
    write_json(viewer.main / asset / "asset.json", {"checks": {"g1gate": g1}})
    url = (f"http://127.0.0.1:{viewer.port}/{LOGICAL_TOOL_PREFIX}/defect_viewer/?g1ref={ref['id']}"
           f"&asset={quote(asset)}&model_ref={quote(model_ref)}&tab=variant&vtab=3d")
    pens = [float(e.get("pen_mm") if e.get("pen_mm") is not None else e.get("depth_mm") or 0)
            for e in row["evidence"]]
    return {"url": url, "ref_id": ref["id"], "model_ref": model_ref, "faces": faces,
            "face_count": face_count, "detail": row.get("detail") or "",
            "evidence_count": len(row["evidence"]), "max_pen_mm": max(pens) if pens else None,
            "g1gate_rc": None if g1gate_json else cp.returncode,
            "report_path": str(report_path), "stage_path": str(stage_path),
            "geometry_proof": proof}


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
        return s ? {asset:s.asset, tab:s.tab, dtab:s.dtab, sel_pose:s.sel_pose, visible:s.visible,
                    edges_listed:s.edges_listed, edges_total:s.edges_total} : null; })(),
      evidenceLocate: (window.__V && window.__V.evidenceLocate) ? window.__V.evidenceLocate() : null,
      locateHud: (() => { const h = document.getElementById('evidenceLocateHud');
        return h ? {hidden:h.hidden, text:(h.innerText || '').slice(0, 260)} : null; })(),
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
      v3dSummary: ((document.getElementById('v3dSummary') || {}).innerText || '').slice(0, 300),
      cheapPreview: (() => { const e = document.getElementById('v3dCheapPreview');
        const i = document.getElementById('v3dCheapPreviewImg');
        return e ? {hidden: e.hidden, visible: !e.hidden && e.getClientRects().length > 0,
                    text: (e.innerText || '').trim().slice(0, 120),
                    imgSrc: i ? (i.getAttribute('src') || '') : '',
                    imgReady: !!(i && i.complete && i.naturalWidth > 0)} : null; })(),
      meshVisible: (window.__V && window.__V.counts) ? window.__V.counts().meshVisible : null,
      edgeVisible: (window.__V && window.__V.counts) ? window.__V.counts().edgeVisible : null,
      picks: [...document.querySelectorAll('#v3dPick .chipbtn')].map(b => ({
        name: b.dataset.n || '', on: b.classList.contains('on')})),
      verts: (window.__V && window.__V.counts) ? (window.__V.counts().verts || 0) : 0,
      stageState: (window.__V && window.__V.stageState) ? window.__V.stageState() : null,
      vResTag: (() => { const e = document.getElementById('vResTag');
        return e ? {hidden: e.style.display === 'none' || e.hidden,
                    text: (e.innerText || '').trim().slice(0, 160)} : null; })(),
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


async def _click_variant_chip(cdp, target_name: str):
    """按 dataset.n 精确找版本 chip 再真实点击（避免把中文名拼进 CSS 选择器转义出错）。"""
    p = await vb._eval_json(cdp, """(() => {
      const b = [...document.querySelectorAll('#v3dPick .chipbtn')]
        .find(x => x.dataset.n === %s);
      if (!b) return null;
      const r = b.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return null;
      return {x: r.left + r.width / 2, y: r.top + r.height / 2};
    })()""" % json.dumps(target_name))
    if not p:
        return False
    for typ in ("mousePressed", "mouseReleased"):
        await cdp.cmd("Input.dispatchMouseEvent", type=typ, x=p["x"], y=p["y"], button="left", clickCount=1)
    return True


def _defect_url(viewer: vb.TempViewer, data_file: str) -> str:
    a = viewer.assets["small"]["asset"]
    q = f"?asset={a}&tab=defect&data={data_file}&dtab=overview"
    return f"http://127.0.0.1:{viewer.port}/{LOGICAL_TOOL_PREFIX}/defect_viewer/" + quote(q, safe="?&=/%")


async def task_open_failure_report(viewer, data_file, shots: Path):
    name = "open_failure_report"
    url = _defect_url(viewer, data_file)

    async def run(cdp):
        await _wait_mark(cdp, "defectReport")
        await asyncio.sleep(0.15)
        obs = await _obs(cdp)
        obs["sceneDiag"] = await vb._eval_json(
            cdp, "window.__V && window.__V.sceneDiag ? window.__V.sceneDiag() : null")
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


async def task_locate_pose_evidence(viewer, shots: Path):
    name = "locate_pose_evidence"
    asset = viewer.assets["small"]["asset"]
    url = f"http://127.0.0.1:{viewer.port}/{LOGICAL_TOOL_PREFIX}/defect_viewer/?asset={quote(asset)}"

    async def run(cdp):
        await _wait_mark(cdp, "boot")
        await cdp.wait("!!document.querySelector('[data-testid=\"vw-pose-loc-btn\"]')", 10000)
        before = await vb._eval_json(cdp, """(() => {
          const card = document.querySelector('[data-testid="vw-pose-evidence"]');
          if (!card) return {};
          const id = card.querySelector('[data-testid="vw-pose-identity"]');
          const regions = [...card.children].map(c => c.dataset.testid)
            .filter(t => t && t !== 'vw-pose-identity');
          return {regions, sameAsset: id && id.dataset.sameAsset,
            versionMatch: id && id.dataset.versionMatch,
            text: (card.innerText || '').replace(/\\s+/g, ' ').slice(0, 500)};
        })()""") or {}
        await vb._eval_json(cdp, "document.querySelector('[data-testid=\"vw-pose-loc-btn\"]').scrollIntoView({block:'center'})")
        await asyncio.sleep(0.2)
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        t0 = await vb._eval_json(cdp, "performance.now()")
        clicked = await _click(cdp, '[data-testid="vw-pose-loc-btn"]')
        located = await cdp.wait(
            "(() => { const s = window.__V && window.__V.evidenceLocate && window.__V.evidenceLocate();"
            " return !!(s && s.candidate_found); })()", 20000)
        await asyncio.sleep(0.35)
        t1 = await vb._eval_json(cdp, "performance.now()")
        obs = await _obs(cdp)
        obs["sceneDiag"] = await vb._eval_json(
            cdp, "window.__V && window.__V.sceneDiag ? window.__V.sceneDiag() : null")
        marks = await _marks(cdp)
        shot = shots / f"{name}.png"
        await cdp.shot(str(shot))
        loc = obs.get("evidenceLocate") or {}
        hud = obs.get("locateHud") or {}
        snap = obs.get("snap") or {}
        diag = obs.get("sceneDiag") or {}
        cov = diag.get("coverage") or {}
        ndc = diag.get("model_ndc") or {}
        dur = (t1 - t0) if isinstance(t0, (int, float)) and isinstance(t1, (int, float)) else None
        checks = {
            "four_regions": before.get("regions") == [
                "vw-pose-formal", "vw-pose-samples", "vw-pose-localization", "vw-pose-next"],
            "samples_separate_unknown": "保留样本：未提供（未知）" in before.get("text", ""),
            "identity_same_asset_version": (before.get("sameAsset") == "true"
                                           and before.get("versionMatch") == "true"),
            "clicked": bool(clicked),
            "candidate_not_exact": (bool(located) and loc.get("candidate_found") is True
                                    and loc.get("candidate_pose") == 0 and loc.get("matched") is False
                                    and loc.get("ok") is False),
            "same_bone_part_deg": (loc.get("bone") == "upperarm_L" and loc.get("part") == "body"
                                   and loc.get("deg") == 45.0),
            "same_asset_version_verified": (loc.get("asset_match") is True
                                            and loc.get("version_match") is True
                                            and loc.get("version_kind") == "blend"),
            "entered_3d_stage": (obs.get("stageHidden") is False and obs.get("tab3dOn") is True
                                 and snap.get("tab") == "defect" and snap.get("dtab") == "3d"
                                 and snap.get("sel_pose") == 0),
            "focus_exact": loc.get("focus") is True and loc.get("focus_state") == "exact",
            "states_split": (loc.get("overall_state") == "CANDIDATE"
                             and loc.get("bone_state") == "exact"
                             and loc.get("mesh_state") == "exact"),
            "model_diag_ok": (diag.get("model_loaded") is True
                              and diag.get("model_mesh_visible") is True
                              and (diag.get("camera") or {}).get("inside_bounds") is False),
            "model_full_in_view": (ndc.get("full_in_frustum") is True
                                   and 0.25 <= float(cov.get("height_fraction") or 0) <= 0.95
                                   and 0.08 <= float(cov.get("width_fraction") or 0) <= 0.95),
            "target_bone_in_frustum": bool((diag.get("target_bone_point") or {}).get("in_frustum")),
            "mesh_part_highlighted": ((diag.get("evidence_part_highlight") or {}).get("visible") is True
                                      and (diag.get("evidence_part_highlight") or {}).get("faces") == 2
                                      and (diag.get("evidence_part_highlight") or {}).get("vertices") == 4),
            "hud_visible": (hud.get("hidden") is False
                            and "候选姿态：upperarm_L 45°" in hud.get("text", "")
                            and "非同版定位" in hud.get("text", "")
                            and "定位状态：CANDIDATE" in hud.get("text", "")
                            and "骨骼定位：EXACT" in hud.get("text", "")
                            and "网格定位：EXACT" in hud.get("text", "")
                            and "资产目录：✓" in hud.get("text", "")
                            and "文件 SHA256（blend）：✓" in hud.get("text", "")
                            and "几何指纹：fixturegeo" in hud.get("text", "")),
            "deform_overlay_present": ((snap.get("visible") or {}).get("deform", 0) > 0),
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return _rec(name, ok, ["在概览四区证据卡点击查看候选姿态", "进入 3D 候选，不标为同版定位"],
                    dur, dur, obs, marks, [str(shot_before), str(shot)], checks)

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


async def task_rapid_asset_switch(viewer, data_file, shots: Path):
    name = "rapid_asset_switch"
    url = _defect_url(viewer, data_file)
    small = viewer.assets["small"]["asset"]
    target = viewer.assets["large"]["asset"]

    async def run(cdp):
        await _wait_mark(cdp, "poseRow")
        await _click(cdp, "#dPoseTable button.pc-row")
        await _wait_mark(cdp, "defectPainted")
        before = await _obs(cdp)
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        await cdp.ev("window.__acceptMarks.switchTarget = " + json.dumps(target)
                     + "; window.__acceptMarks.marks.switchDone = null", await_promise=False, on_error="dict")
        seq = [target, small, target, small, target]
        await cdp.ev("""(() => {
          const seq = %s;
          const s = document.getElementById('gasset');
          window.__acceptMarks.marks.action = performance.now();
          seq.forEach((v, i) => setTimeout(() => {
            s.value = v;
            s.dispatchEvent(new Event('change', {bubbles: true}));
          }, i * 20));
        })()""" % json.dumps(seq), await_promise=False, on_error="dict")
        await _wait_mark(cdp, "switchDone")
        await asyncio.sleep(0.25)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        m = marks.get("marks") or {}
        duration = (m.get("switchDone") - m.get("action")) if m.get("switchDone") is not None and m.get("action") is not None else None
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        checks = {
            "sequence_dispatched": seq[-1] == target and len(seq) >= 5,
            "final_asset_selected": after.get("asset") == target and (after.get("snap") or {}).get("asset") == target,
            "old_failure_text_gone": "24.5" not in after.get("dSummary", "") and "thigh_R" not in after.get("dSummary", ""),
            "old_rows_gone": not after.get("dRows"),
            "old_stage_hidden": after.get("stageHidden") is True,
            "old_trace_hidden": after.get("hlTraceHidden") is True,
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, [f"激活旧高亮后 20ms 间隔快速交替切换资产 {len(seq)} 次（落点 {target}）"],
                       duration, duration, after, marks, [str(shot_before), str(shot_after)], checks),
                "sequence": seq, "before": before, "after": after}

    return await _page(viewer, url, run)


async def task_rapid_variant_switch_late_response(viewer, shots: Path):
    name = "rapid_variant_switch_late_response"
    url = viewer.url("small")

    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        picks = before.get("picks") or []
        active = next((p.get("name") for p in picks if p.get("on") and p.get("name")), "")
        target = next((p.get("name") for p in picks if not p.get("on") and p.get("name")), "")
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        if not active or not target:
            marks = await _marks(cdp)
            return _rec(name, False, ["目标版本响应比回切更晚到达时不得覆盖当前舞台"],
                        None, None, before, marks, [str(shot_before)],
                        {"two_variants_listed": False})
        old_stem = active.split("/")[-1].rsplit(".", 1)[0]
        new_stem = target.split("/")[-1].rsplit(".", 1)[0]
        await cdp.ev("""(() => {
          const M = window.__acceptMarks;
          M.late = {req: 0, resolved: 0, delays: []};
          if (!window.__origFetchForLateTest) {
            window.__origFetchForLateTest = window.fetch.bind(window);
            window.fetch = async (input, init) => {
              const u = String((input && input.url) || input || '');
              if (!u.includes('/api/obj-three')) return window.__origFetchForLateTest(input, init);
              const n = ++M.late.req;
              const delay = n === 1 ? 1500 : 100;
              M.late.delays.push(delay);
              const clean = init ? Object.assign({}, init) : {};
              delete clean.signal;
              const r = await window.__origFetchForLateTest(input, clean);
              await new Promise(res => setTimeout(res, delay));
              M.late.resolved++;
              return r;
            };
          }
        })()""", await_promise=False, on_error="dict")
        clicked1 = await _click_variant_chip(cdp, target)
        req_seen = await cdp.wait("!!(window.__acceptMarks.late && window.__acceptMarks.late.req >= 1)", 3)
        clicked2 = await _click_variant_chip(cdp, active)
        back_ok = await cdp.wait(
            "!!(window.__V && window.__V.stageState && window.__V.stageState().state === 'READY'"
            " && window.__V.stageState().version_id === " + json.dumps(active) + ""
            " && window.__V.counts && window.__V.counts().meshVisible === true"
            " && (window.__V.counts().verts || 0) > 0)", 6)
        mid = await _obs(cdp)
        mid_late = await vb._eval_json(cdp, "window.__acceptMarks.late || null") or {}
        shot_mid = shots / f"{name}_back_before_late.png"
        await cdp.shot(str(shot_mid))
        landed = await cdp.wait("!!(window.__acceptMarks.late && window.__acceptMarks.late.resolved >= 1)", 6)
        await asyncio.sleep(0.35)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        late = await vb._eval_json(cdp, "window.__acceptMarks.late || null") or {}
        shot_after = shots / f"{name}_after_late.png"
        await cdp.shot(str(shot_after))
        st_mid = mid.get("stageState") or {}
        st_after = after.get("stageState") or {}
        duration = None
        checks = {
            "two_variants_listed": bool(active) and bool(target),
            "target_request_started": bool(clicked1) and bool(req_seen) and (late.get("req") or 0) >= 1,
            "late_delay_injected": bool(late.get("delays")) and late["delays"][0] >= 1000,
            "back_clicked": bool(clicked2),
            "back_ready_before_late": bool(back_ok) and (mid_late.get("resolved") or 0) == 0
                and st_mid.get("state") == "READY" and st_mid.get("version_id") == active,
            "mid_shows_active_version": mid.get("meshVisible") is True and (mid.get("verts") or 0) > 0
                and old_stem in mid.get("v3dSummary", ""),
            "late_response_landed": bool(landed) and (late.get("resolved") or 0) >= 1,
            "final_identity_unchanged": st_after.get("state") == "READY"
                and st_after.get("version_id") == active and st_after.get("error") is None,
            "final_mesh_unchanged": after.get("meshVisible") is True
                and (after.get("verts") or 0) == (mid.get("verts") or 0)
                and old_stem in after.get("v3dSummary", "") and new_stem not in after.get("v3dSummary", ""),
            "final_target_not_leaked": all(p.get("name") == active for p in after.get("picks") or [] if p.get("on")),
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["向目标版本注入延迟响应并立即回切原版本",
                                  "等待延迟响应真正到达，确认身份/画面/读数仍停留在原版本"],
                       duration, duration, after, marks,
                       [str(shot_before), str(shot_mid), str(shot_after)], checks),
                "before": before, "mid": mid, "late": late, "after": after}

    return await _page(viewer, url, run)


async def task_switch_variant(viewer, shots: Path):
    name = "switch_variant"
    url = viewer.url("small")
    # 清掉该资产的舞台磁盘缓存，保证点另一版后有一段可观察的加载等待，而不是瞬间命中热缓存。
    viewer.clear_stage_cache("small")

    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        picks = before.get("picks") or []
        active = next((p.get("name") for p in picks if p.get("on") and p.get("name")), "")
        target = next((p.get("name") for p in picks if not p.get("on") and p.get("name")), "")
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        if not active or not target:
            marks = await _marks(cdp)
            checks = {"two_variants_listed": len(picks) >= 2 and bool(active) and bool(target)}
            return _rec(name, False, ["在 3D 页点击另一版本 chip"], None, None, before, marks,
                        [str(shot_before)], checks)
        await cdp.ev("window.__acceptMarks.switchVariantTarget = " + json.dumps(target)
                     + "; window.__acceptMarks.marks.action = performance.now()",
                     await_promise=False, on_error="dict")
        clicked = await _click_variant_chip(cdp, target)
        await asyncio.sleep(0.03)
        loading = await _obs(cdp)
        shot_loading = shots / f"{name}_loading.png"
        await cdp.shot(str(shot_loading))
        await _wait_mark(cdp, "switchVariantDone")
        await asyncio.sleep(0.2)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        m = marks.get("marks") or {}
        duration = ((m.get("switchVariantDone") - m.get("action"))
                    if m.get("switchVariantDone") is not None and m.get("action") is not None else None)
        old_stem = active.split("/")[-1].rsplit(".", 1)[0]
        new_stem = target.split("/")[-1].rsplit(".", 1)[0]
        checks = {
            "two_variants_listed": len(picks) >= 2 and bool(active) and bool(target),
            "old_stage_was_visible": before.get("meshVisible") is True and old_stem in before.get("v3dSummary", ""),
            "old_edges_were_visible": before.get("edgeVisible") is True,
            "loading_clears_old_mesh": loading.get("meshVisible") is False,
            "loading_clears_old_edges": loading.get("edgeVisible") is False,
            "loading_replaces_old_readout": "正在加载新版读数" in loading.get("v3dSummary", ""),
            "loading_shows_target_not_old": new_stem in loading.get("v3dSummary", "")
                and (old_stem in new_stem or old_stem not in loading.get("v3dSummary", "")),
            "new_variant_selected": any(p.get("on") and p.get("name") == target
                                        for p in after.get("picks") or []),
            "new_variant_loaded": after.get("meshVisible") is True and (after.get("verts") or 0) > 0
                and new_stem in after.get("v3dSummary", ""),
            "new_variant_edges_loaded": after.get("edgeVisible") is True,
            "old_reading_gone": old_stem in new_stem or old_stem not in after.get("v3dSummary", ""),
        }
        ok = bool(clicked) and all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, [f"在 3D 页点击另一版本 chip（{new_stem}）"],
                       duration, duration, after, marks,
                       [str(shot_before), str(shot_loading), str(shot_after)], checks),
                "before": before, "loading": loading, "after": after}

    return await _page(viewer, url, run)


def _stage_path_matches(path, base):
    """核心迁移序列比对：允许在 PREPARING 与 READY/ERROR 之间多出低成本预览态。"""
    seq = list(path)
    if "PREVIEW_VISIBLE" in seq:
        i = seq.index("PREVIEW_VISIBLE")
        if (i == 0 or seq[i - 1] != "FULL_GEOMETRY_PREPARING" or i + 1 >= len(seq)
                or seq[i + 1] not in ("FULL_GEOMETRY_READY", "ERROR")):
            return False
        seq.pop(i)
    return seq == list(base)


async def task_stage_load_failure_retry(viewer, shots: Path):
    name = "stage_load_failure_retry"
    url = viewer.url("small")

    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        picks = before.get("picks") or []
        active = next((p.get("name") for p in picks if p.get("on") and p.get("name")), "")
        target = next((p.get("name") for p in picks if not p.get("on") and p.get("name")), "")
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        if not active or not target:
            marks = await _marks(cdp)
            return _rec(name, False, ["加载目标版本失败后重试"], None, None, before, marks,
                        [str(shot_before)], {"two_variants_listed": False})
        old_stem = active.split("/")[-1].rsplit(".", 1)[0]
        new_stem = target.split("/")[-1].rsplit(".", 1)[0]
        await cdp.cmd("Network.enable")
        await cdp.cmd("Network.setBlockedURLs", urls=["*/api/obj-three*"])
        await cdp.ev("window.__acceptMarks.marks.action = performance.now()",
                     await_promise=False, on_error="dict")
        clicked = await _click_variant_chip(cdp, target)
        err_seen = await cdp.wait(
            "!!(window.__V && window.__V.stageState && window.__V.stageState().state === 'ERROR')", 20000)
        await asyncio.sleep(0.15)
        failed = await _obs(cdp)
        shot_failed = shots / f"{name}_error.png"
        await cdp.shot(str(shot_failed))
        await cdp.cmd("Network.setBlockedURLs", urls=[])
        await cdp.ev("window.__acceptMarks.marks.stageRetryReady = null;"
                     "window.__acceptMarks.marks.retryAction = performance.now()",
                     await_promise=False, on_error="dict")
        clicked_retry = await _click_variant_chip(cdp, target)
        ready_seen = await cdp.wait(
            "!!(window.__V && window.__V.stageState && window.__V.stageState().state === 'READY'"
            " && window.__V.counts && window.__V.counts().meshVisible === true"
            " && (window.__V.counts().verts || 0) > 0)", 30000)
        await asyncio.sleep(0.2)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        m = marks.get("marks") or {}
        duration = ((m.get("stageRetryReady") - m.get("retryAction"))
                    if m.get("stageRetryReady") is not None and m.get("retryAction") is not None else None)
        st_err = failed.get("stageState") or {}
        st_ok = after.get("stageState") or {}
        err_path = [h.get("state") for h in st_err.get("history") or [] if h.get("seq") == st_err.get("seq")]
        ok_path = [h.get("state") for h in st_ok.get("history") or [] if h.get("seq") == st_ok.get("seq")]
        checks = {
            "two_variants_listed": bool(active) and bool(target),
            "target_clicked": bool(clicked),
            "failure_state_entered": bool(err_seen) and st_err.get("state") == "ERROR",
            "failure_transition_order": _stage_path_matches(
                err_path, ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING", "ERROR"]),
            "failure_no_illegal_transitions": not (st_err.get("violations") or []),
            "failure_render_not_held": st_err.get("render_held") is False,
            "failure_keeps_target_identity": st_err.get("asset_id") == (before.get("stageState") or {}).get("asset_id")
                and st_err.get("version_id") == target and bool(st_err.get("error")),
            "failure_hides_old_mesh": failed.get("meshVisible") is not True
                and (failed.get("verts") or 0) == 0,
            "failure_hides_old_resolution": bool(failed.get("vResTag"))
                and failed["vResTag"].get("hidden") is True and failed["vResTag"].get("text") == "",
            "failure_explains_without_old_reading": "读数加载失败" in failed.get("v3dSummary", "")
                and new_stem in failed.get("v3dSummary", "")
                and (old_stem in new_stem or old_stem not in failed.get("v3dSummary", "")),
            "retry_clicked": bool(clicked_retry),
            "retry_reaches_ready": bool(ready_seen) and st_ok.get("state") == "READY" and st_ok.get("error") is None,
            "retry_transition_order": _stage_path_matches(
                ok_path, ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING",
                          "FULL_GEOMETRY_READY", "ATOMIC_COMMIT", "READY"]),
            "retry_no_illegal_transitions": not (st_ok.get("violations") or []),
            "retry_render_committed": st_ok.get("render_held") is False,
            "retry_same_target_identity": st_ok.get("asset_id") == st_err.get("asset_id")
                and st_ok.get("version_id") == target and bool(st_ok.get("source_hash")),
            "retry_shows_target_mesh": after.get("meshVisible") is True and (after.get("verts") or 0) > 0
                and "读数加载失败" not in after.get("v3dSummary", "") and new_stem in after.get("v3dSummary", ""),
            "retry_old_reading_gone": old_stem in new_stem or old_stem not in after.get("v3dSummary", ""),
            "retry_resolution_restored": bool(after.get("vResTag"))
                and after["vResTag"].get("hidden") is False and bool(after["vResTag"].get("text"))
                and after["vResTag"].get("text") != (before.get("vResTag") or {}).get("text"),
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["阻断目标版本舞台请求，确认进入 ERROR 且清场", "解除阻断并重选同一版，确认回到 READY"],
                       duration, duration, after, marks,
                       [str(shot_before), str(shot_failed), str(shot_after)], checks),
                "before": before, "failed": failed, "after": after}

    return await _page(viewer, url, run)


def _write_synthetic_preview(viewer):
    a = viewer.assets["small"]
    stem = (a["obj_name"].rsplit(".", 1)[0] if a["obj_name"].endswith(".obj")
            else Path(a["obj_name"]).stem)
    targets = [Path(r).stem for r in (a.get("obj_rels") or [])]
    tstem = next((x for x in targets if x != stem), "")
    pdir = viewer.reports / f"{a['asset']}_parts"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "front.png").write_bytes(_solid_png())
    target_rel = next((r for r in (a.get("obj_rels") or []) if Path(r).stem == tstem), "")
    (pdir / f"{tstem}_meta.json").write_text(json.dumps({
        "in": target_rel, "tag": f"{tstem}_p", "total_parts": 1, "pngs": ["front.png"]},
        ensure_ascii=False), encoding="utf-8")
    return a, tstem


def _clear_synthetic_preview(viewer):
    import glob as _glob
    a = viewer.assets["small"]
    pdir = viewer.reports / f"{a['asset']}_parts"
    for fp in _glob.glob(str(pdir / "*.png")) + _glob.glob(str(pdir / "*_meta.json")):
        try:
            Path(fp).unlink()
        except OSError:
            pass
    return a


def _target_stem(a):
    stem = Path(a["obj_name"]).stem
    targets = [Path(r).stem for r in (a.get("obj_rels") or [])]
    return next((x for x in targets if x != stem), "")


async def task_stage_preview_generated_obj(viewer, shots: Path):
    name = "stage_preview_generated_obj"
    a = _clear_synthetic_preview(viewer)
    tstem = _target_stem(a)
    url = viewer.url("small")

    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        picks = before.get("picks") or []
        active = next((p.get("name") for p in picks if p.get("on") and p.get("name")), "")
        target = next((p.get("name") for p in picks if not p.get("on") and p.get("name")), "")
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        if not active or not target:
            marks = await _marks(cdp)
            return _rec(name, False, ["无分色 PNG 时延迟几何响应，确认 OBJ 速写预览先显"], None, None,
                        before, marks, [str(shot_before)], {"two_variants_listed": False})
        await cdp.ev("""(() => {
          const orig = window.fetch;
          window.fetch = function(u, opts) {
            const s = String(u);
            const hit = s.includes('/api/obj-three') && s.includes(%s);
            if (!hit) return orig.apply(this, arguments);
            window.__acceptMarks.marks.previewAction = performance.now();
            return new Promise((resolve, reject) => setTimeout(() => {
              window.__acceptMarks.marks.previewReleased = performance.now();
              orig.call(this, u, opts).then(resolve, reject);
            }, 1800));
          };
        })()""" % json.dumps(tstem), await_promise=False, on_error="dict")
        clicked = await _click_variant_chip(cdp, target)
        seen_preview = await cdp.wait(
            "(() => { const s = window.__V && window.__V.stageState && window.__V.stageState();"
            " if (!s || s.state !== 'PREVIEW_VISIBLE' || s.preview_visible !== true) return false;"
            " if (!String(s.preview_url || '').includes('/api/obj-preview')) return false;"
            " const im = document.querySelector('#v3dCheapPreview img');"
            " return !!(im && im.complete && im.naturalWidth > 0); })()", 12000)
        mid = await _obs(cdp)
        shot_preview = shots / f"{name}_preview.png"
        await cdp.shot(str(shot_preview))
        ready = await cdp.wait(
            "!!(window.__V && window.__V.stageState && window.__V.stageState().state === 'READY'"
            " && window.__V.counts && window.__V.counts().meshVisible === true)", 30000)
        await asyncio.sleep(0.2)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        m = marks.get("marks") or {}
        duration = ((m.get("previewReleased") - m.get("previewAction"))
                    if m.get("previewReleased") is not None and m.get("previewAction") is not None else None)
        st_mid = mid.get("stageState") or {}
        st_ok = after.get("stageState") or {}
        mid_path = [h.get("state") for h in st_mid.get("history") or [] if h.get("seq") == st_mid.get("seq")]
        ok_path = [h.get("state") for h in st_ok.get("history") or [] if h.get("seq") == st_ok.get("seq")]
        pv_mid = mid.get("cheapPreview") or {}
        pv_ok = after.get("cheapPreview") or {}
        checks = {
            "two_variants_listed": bool(active) and bool(target),
            "target_clicked": bool(clicked),
            "generated_preview_state_entered": bool(seen_preview) and st_mid.get("state") == "PREVIEW_VISIBLE",
            "generated_preview_is_obj_endpoint": "/api/obj-preview" in str(st_mid.get("preview_url") or ""),
            "generated_preview_image_decoded": pv_mid.get("imgReady") is True and pv_mid.get("hidden") is False,
            "generated_preview_render_held": st_mid.get("render_held") is True
                and mid.get("meshVisible") is not True,
            "generated_preview_transition_order": mid_path == ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING",
                                                               "PREVIEW_VISIBLE"],
            "generated_preview_no_illegal_transitions": not (st_mid.get("violations") or []),
            "commit_reaches_ready": bool(ready) and st_ok.get("state") == "READY",
            "commit_transition_order": ok_path == ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING",
                                                    "PREVIEW_VISIBLE", "FULL_GEOMETRY_READY",
                                                    "ATOMIC_COMMIT", "READY"],
            "commit_preview_removed": st_ok.get("preview_visible") is False and pv_ok.get("hidden") is True,
            "commit_full_geometry_visible": after.get("meshVisible") is True and (after.get("verts") or 0) > 0,
            "target_identity_kept": st_ok.get("version_id") == target and bool(st_ok.get("source_hash")),
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["无分色 PNG 的 OBJ 版本：延迟几何响应，确认先显示 /api/obj-preview 速写预览",
                                  "完整几何返回后同帧撤预览并进入 READY"],
                       duration, duration, after, marks,
                       [str(shot_before), str(shot_preview), str(shot_after)], checks),
                "before": before, "preview": mid, "after": after}

    return await _page(viewer, url, run)


async def task_stage_preview_visible(viewer, shots: Path):
    name = "stage_preview_visible"
    _a, tstem = _write_synthetic_preview(viewer)
    url = viewer.url("small")

    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        picks = before.get("picks") or []
        active = next((p.get("name") for p in picks if p.get("on") and p.get("name")), "")
        target = next((p.get("name") for p in picks if not p.get("on") and p.get("name")), "")
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        if not active or not target:
            marks = await _marks(cdp)
            return _rec(name, False, ["延迟目标版本几何响应，确认先显低成本预览"], None, None,
                        before, marks, [str(shot_before)], {"two_variants_listed": False})
        await cdp.ev("""(() => {
          const orig = window.fetch;
          window.fetch = function(u, opts) {
            const s = String(u);
            const hit = s.includes('/api/obj-three') && s.includes(%s);
            if (!hit) return orig.apply(this, arguments);
            window.__acceptMarks.marks.previewAction = performance.now();
            return new Promise((resolve, reject) => setTimeout(() => {
              window.__acceptMarks.marks.previewReleased = performance.now();
              orig.call(this, u, opts).then(resolve, reject);
            }, 1500));
          };
        })()""" % json.dumps(tstem), await_promise=False, on_error="dict")
        clicked = await _click_variant_chip(cdp, target)
        seen_preview = await cdp.wait(
            "!!(window.__V && window.__V.stageState && window.__V.stageState().state === 'PREVIEW_VISIBLE'"
            " && window.__V.stageState().preview_visible === true)", 10000)
        await asyncio.sleep(0.2)
        mid = await _obs(cdp)
        shot_preview = shots / f"{name}_preview.png"
        await cdp.shot(str(shot_preview))
        ready = await cdp.wait(
            "!!(window.__V && window.__V.stageState && window.__V.stageState().state === 'READY'"
            " && window.__V.counts && window.__V.counts().meshVisible === true)", 30000)
        await asyncio.sleep(0.2)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        m = marks.get("marks") or {}
        duration = ((m.get("previewReleased") - m.get("previewAction"))
                    if m.get("previewReleased") is not None and m.get("previewAction") is not None else None)
        st_mid = mid.get("stageState") or {}
        st_ok = after.get("stageState") or {}
        mid_path = [h.get("state") for h in st_mid.get("history") or [] if h.get("seq") == st_mid.get("seq")]
        ok_path = [h.get("state") for h in st_ok.get("history") or [] if h.get("seq") == st_ok.get("seq")]
        pv_mid = mid.get("cheapPreview") or {}
        pv_ok = after.get("cheapPreview") or {}
        checks = {
            "two_variants_listed": bool(active) and bool(target),
            "target_clicked": bool(clicked),
            "preview_state_entered": bool(seen_preview) and st_mid.get("state") == "PREVIEW_VISIBLE",
            "preview_render_held": st_mid.get("render_held") is True,
            "preview_no_full_mesh_yet": mid.get("meshVisible") is not True and mid.get("edgeVisible") is not True,
            "preview_overlay_visible": pv_mid.get("hidden") is False and pv_mid.get("visible") is True
                and pv_mid.get("imgReady") is True and bool(pv_mid.get("imgSrc")),
            "preview_state_exposes_url": bool(st_mid.get("preview_url"))
                and st_mid.get("preview_url") == pv_mid.get("imgSrc")
                and st_mid.get("preview_visible") is True,
            "preview_transition_order": mid_path == ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING",
                                                     "PREVIEW_VISIBLE"],
            "preview_no_illegal_transitions": not (st_mid.get("violations") or []),
            "commit_reaches_ready": bool(ready) and st_ok.get("state") == "READY",
            "commit_transition_order": ok_path == ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING",
                                                    "PREVIEW_VISIBLE", "FULL_GEOMETRY_READY",
                                                    "ATOMIC_COMMIT", "READY"],
            "commit_no_illegal_transitions": not (st_ok.get("violations") or []),
            "commit_preview_removed": st_ok.get("preview_visible") is False
                and pv_ok.get("hidden") is True and pv_ok.get("imgSrc") == "",
            "commit_full_geometry_visible": after.get("meshVisible") is True and (after.get("verts") or 0) > 0
                and st_ok.get("render_held") is False,
            "target_identity_kept": st_ok.get("version_id") == target and bool(st_ok.get("source_hash")),
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["延迟目标版本几何响应，确认先显低成本预览",
                                  "几何响应到达后确认同一帧撤预览并提交完整几何"],
                       duration, duration, after, marks,
                       [str(shot_before), str(shot_preview), str(shot_after)], checks),
                "before": before, "preview": mid, "after": after}

    return await _page(viewer, url, run)


async def task_stage_preview_error_fallback(viewer, shots: Path):
    name = "stage_preview_error_fallback"
    _a, tstem = _write_synthetic_preview(viewer)
    url = viewer.url("small")

    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        picks = before.get("picks") or []
        active = next((p.get("name") for p in picks if p.get("on") and p.get("name")), "")
        target = next((p.get("name") for p in picks if not p.get("on") and p.get("name")), "")
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        if not active or not target:
            marks = await _marks(cdp)
            return _rec(name, False, ["预览图请求失败时确认回退准备态"], None, None,
                        before, marks, [str(shot_before)], {"two_variants_listed": False})
        await cdp.cmd("Network.setBlockedURLs", urls=["*front.png*"])
        await cdp.ev("""(() => {
          const orig = window.fetch;
          window.fetch = function(u, opts) {
            const s = String(u);
            const hit = s.includes('/api/obj-three') && s.includes(%s);
            if (!hit) return orig.apply(this, arguments);
            return new Promise((resolve, reject) => setTimeout(() => {
              orig.call(this, u, opts).then(resolve, reject);
            }, 1500));
          };
        })()""" % json.dumps(tstem), await_promise=False, on_error="dict")
        clicked = await _click_variant_chip(cdp, target)
        previewed = await cdp.wait(
            "(() => { const s = window.__V && window.__V.stageState && window.__V.stageState();"
            " if (!s) return false; const hs = (s.history || []).filter(h => h.seq === s.seq).map(h => h.state);"
            " return hs.includes('PREVIEW_VISIBLE'); })()", 10000)
        await asyncio.sleep(0.2)
        mid = await _obs(cdp)
        shot_mid = shots / f"{name}_fallback.png"
        await cdp.shot(str(shot_mid))
        ready = await cdp.wait(
            "!!(window.__V && window.__V.stageState && window.__V.stageState().state === 'READY'"
            " && window.__V.counts && window.__V.counts().meshVisible === true)", 30000)
        await asyncio.sleep(0.2)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        await cdp.cmd("Network.setBlockedURLs", urls=[])
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        st_mid = mid.get("stageState") or {}
        st_ok = after.get("stageState") or {}
        mid_path = [h.get("state") for h in st_mid.get("history") or [] if h.get("seq") == st_mid.get("seq")]
        ok_path = [h.get("state") for h in st_ok.get("history") or [] if h.get("seq") == st_ok.get("seq")]
        pv_mid = mid.get("cheapPreview") or {}
        pv_ok = after.get("cheapPreview") or {}
        checks = {
            "two_variants_listed": bool(active) and bool(target),
            "target_clicked": bool(clicked),
            "preview_was_attempted": bool(previewed),
            "fallback_state_is_preparing": st_mid.get("state") == "FULL_GEOMETRY_PREPARING",
            "fallback_transition_order": mid_path == ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING",
                                                      "PREVIEW_VISIBLE", "FULL_GEOMETRY_PREPARING"],
            "fallback_no_illegal_transitions": not (st_mid.get("violations") or []),
            "fallback_overlay_removed": pv_mid.get("hidden") is True and pv_mid.get("imgSrc") == ""
                and st_mid.get("preview_visible") is False,
            "fallback_keeps_render_held": st_mid.get("render_held") is True
                and mid.get("meshVisible") is not True,
            "commit_reaches_ready": bool(ready) and st_ok.get("state") == "READY",
            "commit_transition_order": ok_path == ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING",
                                                    "PREVIEW_VISIBLE", "FULL_GEOMETRY_PREPARING",
                                                    "FULL_GEOMETRY_READY", "ATOMIC_COMMIT", "READY"],
            "commit_no_illegal_transitions": not (st_ok.get("violations") or []),
            "commit_preview_hidden": st_ok.get("preview_visible") is False and pv_ok.get("hidden") is True,
            "commit_full_geometry_visible": after.get("meshVisible") is True and (after.get("verts") or 0) > 0
                and st_ok.get("render_held") is False,
        }
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["阻断预览图请求并延迟几何响应，确认预览失败时回退准备态",
                                  "几何响应到达后确认仍能原子提交完整几何"],
                       None, None, after, marks,
                       [str(shot_before), str(shot_mid), str(shot_after)], checks),
                "before": before, "fallback": mid, "after": after}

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
        write_json(fixture_path, _fixed_report(raw))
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


async def task_valid_evidence_card(viewer, g1: dict, shots: Path):
    name = "valid_evidence_card"

    async def run(cdp):
        await _wait_mark(cdp, "cardAction")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        card = await vb._eval_json(cdp, """(() => {
          const c = document.getElementById('v3dG1Card');
          if (!c) return null;
          return {hidden: c.hidden,
            title: (c.querySelector('.evidence-card-title') || {}).innerText || '',
            badges: [...c.querySelectorAll('.evidence-card-badge')].map(x => x.innerText),
            summary: (c.querySelector('.evidence-card-summary') || {}).innerText || '',
            counts: [...c.querySelectorAll('.evidence-card-counts li')].map(x => x.innerText),
            action: (c.querySelector('.evidence-card-action') || {}).innerText || ''};
        })()""") or {}
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        await cdp.ev("window.__acceptMarks.marks.action = performance.now()", await_promise=False, on_error="dict")
        clicked = await _click(cdp, "#v3dG1Card .evidence-card-action")
        await _wait_mark(cdp, "highlighted")
        await asyncio.sleep(0.15)
        after = await _obs(cdp)
        marks = await _marks(cdp)
        trace = await vb._eval_json(cdp, """(() => {
          const t = document.getElementById('hlTrace');
          return t ? {hidden: t.hidden, text: (t.innerText || '').slice(0, 180)} : null;
        })()""") or {}
        page_g1 = await vb._eval_json(cdp, "window.__V && window.__V.g1Evidence ? window.__V.g1Evidence() : null") or {}
        page_hl = await vb._eval_json(cdp, "window.__V && window.__V.g1Highlight ? window.__V.g1Highlight() : null")
        page_stage = await vb._eval_json(cdp, "window.__V && window.__V.stageState ? window.__V.stageState() : null") or {}
        stage = json.loads(Path(g1["stage_path"]).read_text(encoding="utf-8"))
        hl_geometry = verify_highlight(page_hl, stage, g1.get("faces") or [])
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        m = marks.get("marks") or {}
        duration = m.get("cardAction")
        interaction = (m.get("highlighted") - m.get("action")) if m.get("action") is not None and m.get("highlighted") is not None else None
        max_pen = g1.get("max_pen_mm")
        depth_ok = False
        if isinstance(max_pen, (int, float)):
            for line in card.get("counts") or []:
                mm = re.search(r"样本最深真穿：\s*([0-9.]+)\s*mm", line)
                if mm and abs(float(mm.group(1)) - max_pen) <= 0.051:
                    depth_ok = True
                    break
        checks = {
            "card_visible": card.get("hidden") is False and bool(card.get("title")),
            "shared_title_uses_finding_label": "深穿" in card.get("title", ""),
            "three_shared_badges": card.get("badges") == ["报告分项：已阻断", "报告检测：已执行", "本机定位：同版已核验"],
            "report_readout_shown": card.get("summary", "").startswith("报告读数：深穿 ") and bool(card.get("counts")),
            "depth_readout_shown": depth_ok,
            "action_text_matches_faces": card.get("action") == f"定位 {len(g1.get('faces') or [])} 个涉及面",
            "action_locates_highlight": bool(clicked) and bool(trace.get("text")) and trace.get("hidden") is False,
            "located_faces_match_report": sorted((page_g1 or {}).get("faces") or []) == sorted(g1.get("faces") or []),
            "real_faces_inside_stage": all(0 <= int(f) < int(g1.get("face_count") or 0)
                                           for f in g1.get("faces") or []),
            "geometry_identity_proven_before_render": bool((g1.get("geometry_proof") or {}).get("ok")),
            "highlight_geometry_matches_real_defect_faces": bool(hl_geometry.get("ok")),
            "model_present": (after.get("verts") or 0) > 0,
            "stage_state_ready": page_stage.get("state") == "READY",
            "stage_identity_bound": bool(page_stage.get("asset_id") and page_stage.get("version_id")
                                         and page_stage.get("source_hash")),
            "stage_evidence_bound": page_stage.get("evidence_id") == g1.get("ref_id"),
            "stage_transition_path_ordered": _stage_path_matches(
                [h.get("state") for h in page_stage.get("history") or []
                 if h.get("seq") == page_stage.get("seq")],
                ["IDENTITY_RESERVED", "FULL_GEOMETRY_PREPARING", "FULL_GEOMETRY_READY",
                 "ATOMIC_COMMIT", "READY"]),
            "stage_no_illegal_transitions": not (page_stage.get("violations") or []),
            "stage_render_committed": page_stage.get("render_held") is False,
        }
        shot_switch = None
        target = next((p.get("name") for p in after.get("picks") or [] if not p.get("on") and p.get("name")), "")
        if not target:
            # 同版 G1 深链是严格锁定态：选择器只展示当前版，从入口上防误切版。
            picks = after.get("picks") or []
            notice_text = (after.get("notice") or {}).get("text") or ""
            checks["strict_g1_variant_locked"] = (
                len(picks) == 1 and bool(picks[0].get("on")) and "同版 G1 证据已核验" in notice_text)
        if target:
            await cdp.ev("window.__acceptMarks.switchVariantTarget = " + json.dumps(target)
                         + "; window.__acceptMarks.marks.switchVariantDone = null",
                         await_promise=False, on_error="dict")
            switched = await _click_variant_chip(cdp, target)
            if switched:
                await _wait_mark(cdp, "switchVariantDone")
                await asyncio.sleep(0.15)
                switched_obs = await _obs(cdp)
                g1_after = await vb._eval_json(cdp, "window.__V && window.__V.g1Evidence ? window.__V.g1Evidence() : null") or {}
                trace_after = await vb._eval_json(cdp, "(() => { const t = document.getElementById('hlTrace'); return t ? {hidden: t.hidden, text: (t.innerText || '').slice(0, 120)} : null; })()") or {}
                shot_switch = shots / f"{name}_after_switch.png"
                await cdp.shot(str(shot_switch))
                checks["switch_variant_clears_highlight"] = (
                    switched_obs.get("hlTraceHidden") is True and trace_after.get("hidden") is True
                    and not (g1_after.get("faces") or []))
            else:
                checks["switch_variant_clears_highlight"] = False
        steps = ["打开同版 G1 证据深链", "点击证据卡「定位」按钮"]
        shot_list = [str(shot_before), str(shot_after)]
        if target:
            steps.append("切到另一版本，确认旧高亮清场")
        if shot_switch:
            shot_list.append(str(shot_switch))
        ok = all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, steps, duration, interaction, after, marks, shot_list, checks),
                "card": card, "trace": trace, "highlight_geometry": hl_geometry,
                "stage_state": page_stage, "geometry_proof": g1.get("geometry_proof")}

    return await _page(viewer, g1["url"], run)


async def task_g1_highlight_clears_on_variant_switch(viewer, shots: Path):
    name = "g1_highlight_clears_on_switch"
    url = viewer.url("small")

    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        await _wait_mark(cdp, "cardAction")
        await asyncio.sleep(0.15)
        before = await _obs(cdp)
        picks = before.get("picks") or []
        target = next((p.get("name") for p in picks if not p.get("on") and p.get("name")), "")
        shot_before = shots / f"{name}_before.png"
        await cdp.shot(str(shot_before))
        if not target:
            marks = await _marks(cdp)
            return _rec(name, False, ["本机 G1 高亮后切换另一版本"], None, None, before, marks,
                        [str(shot_before)], {"two_variants_listed": False})
        await cdp.ev("window.__acceptMarks.marks.variantAction = performance.now()", await_promise=False, on_error="dict")
        await _click(cdp, "#v3dG1Card .evidence-card-action")
        await _wait_mark(cdp, "highlighted")
        await asyncio.sleep(0.15)
        lit = await _obs(cdp)
        page_g1 = await vb._eval_json(cdp, "window.__V && window.__V.g1Evidence ? window.__V.g1Evidence() : null") or {}
        page_hl = await vb._eval_json(cdp, "window.__V && window.__V.g1Highlight ? window.__V.g1Highlight() : null")
        shot_lit = shots / f"{name}_lit.png"
        await cdp.shot(str(shot_lit))
        await cdp.ev("window.__acceptMarks.switchVariantTarget = " + json.dumps(target)
                     + "; window.__acceptMarks.marks.switchVariantDone = null",
                     await_promise=False, on_error="dict")
        clicked = await _click_variant_chip(cdp, target)
        if clicked:
            await _wait_mark(cdp, "switchVariantDone")
            await asyncio.sleep(0.2)
        after = await _obs(cdp)
        page_g1_after = await vb._eval_json(cdp, "window.__V && window.__V.g1Evidence ? window.__V.g1Evidence() : null") or {}
        page_hl_after = await vb._eval_json(cdp, "window.__V && window.__V.g1Highlight ? window.__V.g1Highlight() : null")
        marks = await _marks(cdp)
        m = marks.get("marks") or {}
        duration = ((m.get("switchVariantDone") - m.get("variantAction"))
                    if m.get("switchVariantDone") is not None and m.get("variantAction") is not None else None)
        shot_after = shots / f"{name}_after.png"
        await cdp.shot(str(shot_after))
        checks = {
            "g1_highlight_was_active": (lit.get("hlTraceHidden") is False and bool(page_hl)
                                        and bool(page_g1.get("faces"))),
            "new_variant_selected": any(p.get("on") and p.get("name") == target
                                        for p in after.get("picks") or []),
            "highlight_trace_hidden_after_switch": after.get("hlTraceHidden") is True,
            "highlight_mesh_gone_after_switch": page_hl_after is None,
            "old_g1_faces_gone_after_switch": not (page_g1_after.get("faces") or []),
        }
        ok = bool(clicked) and all(checks.values()) and not (marks.get("errors") or [])
        return {**_rec(name, ok, ["本机 G1 证据卡定位高亮", f"切到另一版本 {target}，确认旧高亮清场"],
                       duration, duration, after, marks, [str(shot_before), str(shot_lit), str(shot_after)], checks),
                "lit_faces": page_g1.get("faces"), "target_variant": target}

    return await _page(viewer, url, run)


async def _warm(viewer: vb.TempViewer, label: str):
    async def run(cdp):
        await _wait_mark(cdp, "variantPainted")
        return True

    return await _page(viewer, viewer.url(label), run)


async def run_acceptance(models, repo: Path, shots_dir: Path, g1gate_json: str = ""):
    if len(models) < 2:
        raise ValueError("任务验收需要至少两个 --model（small=... large=...）用于切换资产场景")
    shots_dir.mkdir(parents=True, exist_ok=True)
    viewer = vb.TempViewer(repo)
    viewer.port = free_port()
    out = {
        "schema": SCHEMA, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version.split()[0], "viewport": "1500x1150",
        "shots_dir": str(shots_dir), "models": [{"label": k, "path": str(v)} for k, v in models],
        "tasks": [],
    }
    try:
        for label, src in models:
            viewer.add_model(label, Path(src))
        by_label = dict(models)
        variant_rel = viewer.add_variant("small", Path(by_label.get("large") or models[1][1]))
        out["variant_fixture"] = {"asset": viewer.assets["small"]["asset"], "added": variant_rel}
        fixture_path, raw = _setup_fixture(viewer, repo)
        serve_cmd = py_argv("-W", "ignore", repo / "tools/viewer/viewer_serve.py", "--port", viewer.port)
        with serve_process(serve_cmd, repo, viewer.port, prefix="vta_serve_",
                           env=viewer.serve_env()) as (_serve, _log):
            entries = _fetch_json(f"http://127.0.0.1:{viewer.port}/api/datasources")
            hit = next((e for e in entries if e.get("asset") == viewer.assets["small"]["asset"]), None)
            if not hit:
                raise RuntimeError("临时夹具未出现在 /api/datasources：" + repr(entries)[:400])
            data_file = hit["file"]
            out["fixture"] = {"asset": viewer.assets["small"]["asset"], "data_file": data_file,
                              "path": str(fixture_path), "synthetic": True}
            for label, _ in models[:2]:
                await _warm(viewer, label)

            async def run_valid_evidence():
                # 只在最后这个场景前写 asset.json：避免 G1 证据卡/不一致提示干扰前面的普通版本切换场景。
                g1 = _setup_g1_fixture(viewer, repo, g1gate_json)
                out["g1_fixture"] = {"ref_id": g1["ref_id"], "model_ref": g1["model_ref"],
                                     "faces": g1["faces"], "face_count": g1["face_count"],
                                     "detail": g1["detail"], "evidence_count": g1["evidence_count"],
                                     "max_pen_mm": g1["max_pen_mm"], "synthetic": False,
                                     "report": g1["report_path"],
                                     "geometry_proof": g1["geometry_proof"]}
                return await task_valid_evidence_card(viewer, g1, shots_dir)

            tasks = [
                ("open_failure_report", lambda: task_open_failure_report(viewer, data_file, shots_dir)),
                ("locate_defect", lambda: task_locate_defect(viewer, data_file, shots_dir)),
                ("locate_pose_evidence", lambda: task_locate_pose_evidence(viewer, shots_dir)),
                ("switch_asset", lambda: task_switch_asset(viewer, data_file, shots_dir)),
                ("switch_variant", lambda: task_switch_variant(viewer, shots_dir)),
                ("rapid_variant_switch_late_response",
                 lambda: task_rapid_variant_switch_late_response(viewer, shots_dir)),
                ("stage_load_failure_retry", lambda: task_stage_load_failure_retry(viewer, shots_dir)),
                ("stage_preview_generated_obj", lambda: task_stage_preview_generated_obj(viewer, shots_dir)),
                ("stage_preview_visible", lambda: task_stage_preview_visible(viewer, shots_dir)),
                ("stage_preview_error_fallback", lambda: task_stage_preview_error_fallback(viewer, shots_dir)),
                ("rapid_asset_switch", lambda: task_rapid_asset_switch(viewer, data_file, shots_dir)),
                ("stale_evidence", lambda: task_stale_evidence(viewer, data_file, shots_dir)),
                ("retest_after_fix", lambda: task_retest_after_fix(viewer, fixture_path, raw, shots_dir)),
                ("valid_evidence_card", run_valid_evidence),
                ("g1_highlight_clears_on_switch", lambda: task_g1_highlight_clears_on_variant_switch(viewer, shots_dir)),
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
        shutil.rmtree(viewer.tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Viewer 五类真实用户任务验收 + 有效 G1 证据卡 + 版本切换（CDP 无头浏览器）")
    ap.add_argument("--model", action="append", default=[], metavar="LABEL=PATH",
                    help="真实 OBJ 模型，可重复；任务 3 需要至少两个（如 small=... large=...）")
    ap.add_argument("--shots-dir", default=str(Path(tempfile.gettempdir()) / "viewer_task_shots"),
                    help="截图输出目录")
    ap.add_argument("--g1gate-json", default="", help="可选：复用已生成的真实 g1gate JSON（需与小模型同源）")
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
    repo = TOOL_REPO_ROOT
    res = asyncio.run(run_acceptance(models, repo, Path(a.shots_dir), a.g1gate_json))
    if a.json:
        write_json(Path(a.json), res)
    for t in res["tasks"]:
        print(f"{t['task']:<20} ok={str(t.get('ok')):<5} duration_ms={t.get('duration_ms')} "
              f"interaction_ms={t.get('interaction_ms')} steps={t.get('step_count')} "
              f"occlusion_pct={t.get('occlusion_pct')} errors={t.get('error_count')}")
    return 0 if all(t.get("ok") for t in res["tasks"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
