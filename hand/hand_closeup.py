# -*- coding: utf-8 -*-
"""hand_closeup.py — 白模阶段的手部特写取景（无骨也能跑）

    blender -b --factory-startup -P _rigcheck/hand/hand_closeup.py -- \
        --src <v3.obj|glb|blend> --outdir DIR --tag v3 [--res 1200] [--side both|L|R] [--ortho 0.125]

为什么另开一件（2026-12-15）：`hand_views` 与 `finger_count` 都靠 `DEF-hand.<side>` 权重圈手部，
**白模（G1 出口体检选版）没有这组骨，两件同时 SKIP**；而整身 `viewcompare` 1024px 里手只有 ~100px、
单指 2–3px，肉眼会把分开的五指看成一块楔子（本会话据此误判「未分指」，用户拿 Tripo 线框截屏反驳才纠正）。
本件只做**取景**，不下任何判据：区域 = 手臂轴最外端 2% 带 ∩ 身高 66–84% 带（避开长发末梢与裙摆），
相机沿「深度轴」（跨距最小轴）贴脸正交，画幅 0.170×臂展 ≈ 13cm（含腕口荷叶边与指尖），单指 60+px。

口径：
- bbox 取 p1–p99，理由同 `render_ortho_views`（min/max 会被游离薄片撑开）；
- 轴向不猜：身高轴 = 跨距最大轴；手臂轴 = 其余轴里跨距 ≥0.25×身高 且较大者（T-Pose 前提）；
- **俯视相机 up 用 +X 不用 +Y**：视线沿 −Z 时 up=(0,1,0) 与视线平行，`to_track_quat` 退化成
  随机朝向（实测 v3/v4 因此拍偏到画幅外）；up=X 才稳定；
- stdout 一行 `HC`，带 center / ortho / mm-per-px，供下游换算与复算。

不判指头数：那是 `finger_count`（绑骨后）与 `hand_views --mode wire` 的活。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json
import os
import sys

import numpy as np

from proc_io import write_json  # noqa: E402

try:                              # 纯 Python 下 import 即失败：空参调用要能干净退出
    import bpy                    # noqa: E402
    from mathutils import Vector  # noqa: E402
except ModuleNotFoundError:       # pragma: no cover
    bpy = None
    Vector = None

from core import render_common            # noqa: E402
import riglib                   # noqa: E402
from core.view_cam import aim_at  # noqa: E402
from rigcheck_util import (parse_kv_argv as opts, ensure_utf8_stdio,     # noqa: E402
                           sha256_of)

REV = 1               # 取景/产物口径版本；改视角或画幅规则必须 +1
MIN_VERTS = 100       # 流浪碎屑不参与取景（同 view_compare 教训）


def world_verts(objs):
    out = []
    for ob in objs:
        mw = np.array(ob.matrix_world)
        vs = np.array([v.co[:] for v in ob.data.vertices])
        if len(vs):
            out.append(vs @ mw[:3, :3].T + mw[:3, 3])
    return np.vstack(out) if out else np.zeros((0, 3))


def axes_of(W):
    """→ (身高轴, 手臂轴, 深度轴)。轴向由跨距算，不按惯例硬编码。"""
    lo, hi = np.percentile(W, 1, axis=0), np.percentile(W, 99, axis=0)
    spans = hi - lo
    up = int(np.argmax(spans))
    rest = [i for i in range(3) if i != up]
    cand = [i for i in rest if spans[i] >= 0.25 * spans[up]] or rest
    arm = max(cand, key=lambda i: spans[i])
    depth = [i for i in range(3) if i not in (up, arm)][0]
    return lo, hi, spans, up, arm, depth


def hand_center(W, hi, spans, up, arm, depth, sign, inward_frac=0.0):
    """单侧手部中心：手臂轴极值处 2% 带 ∩ 身高 66–84% 带，再沿手臂轴往体内退。"""
    tip = hi[arm] if sign > 0 else (hi[arm] - spans[arm])
    band_z = (W[:, up] > np.percentile(W[:, up], 1) + 0.66 * spans[up]) & \
             (W[:, up] < np.percentile(W[:, up], 1) + 0.84 * spans[up])
    near = np.abs(W[:, arm] - tip) < 0.02 * spans[arm]
    sel = band_z & near
    if sel.sum() < 20:                       # 手不在肩膀高度（举高/垂手）→ 退回纯极值带
        sel = near
    c = W[sel].mean(axis=0).astype(float)
    c[arm] -= sign * inward_frac               # 从指尖往掌侧退，把手掌框进来
    return c


def _parse_options(o, base_dir="."):
    src = o.get("src")
    if not src:
        return None
    return {
        "src": src,
        "outdir": os.path.abspath(o.get("outdir", base_dir)),
        "tag": o.get("tag", os.path.splitext(os.path.basename(src))[0]),
        "res": int(o.get("res", 1200)),
        "side": o.get("side", "both"),
        "ortho_k": float(o.get("ortho", 0.200)),
        "json": o.get("json"),
    }


def side_signs(side):
    """左右侧到手臂轴符号：L=+1，R=-1；both 双侧。"""
    return {"L": 1, "R": -1} if side == "both" else {side: 1 if side == "L" else -1}


def _prepare_scene(meshes, res):
    """隐藏非网格、平滑网格并建正交相机；返回 (scene, cam, cam_data)。"""
    for ob in bpy.data.objects:
        ob.hide_render = ob.type != "MESH"
    for ob in meshes:
        me = ob.data
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        me.update()
    scene = bpy.context.scene
    render_common.setup_gray_workbench(scene, res, res)
    cam, cd = render_common.create_ortho_cam(scene, "HC")
    cd.clip_start, cd.clip_end = 0.005, 100.0
    return scene, cam, cd


def _manifest_base(src, tag, meshes, up, arm, depth, spans, res, ortho):
    return {"src": os.path.abspath(src), "src_sha16": sha256_of(src, short=16),
            "tag": tag, "tool": "hand_closeup", "rev": REV,
            "objects": [{"name": ob.name, "verts": len(ob.data.vertices),
                         "faces": len(ob.data.polygons)} for ob in meshes],
            "axes": {"up": up, "arm": arm, "depth": depth,
                     "spans": [round(float(s), 4) for s in spans]},
            "res": res, "ortho": round(ortho, 4), "mm_per_px": round(ortho / res * 1000, 4),
            "views": {}, "note": "只出证据，不判手指数/指间分离是否合格"}


def _render_side(cam, cd, outdir, tag, sname, c, depth, spans, ortho):
    """固定三视角（掌背侧）出图；返回 [(view, path)]。"""
    cv = Vector(tuple(c))
    d = np.zeros(3)
    d[depth] = 1.0
    views = []
    for view, dv, up_hint in (("back", np.array([0.0, 0.0, 1.0]), "X"),
                              ("palm", np.array([0.0, 0.0, -1.0]), "X"),
                              ("side", d, "Z")):
        cam.location = cv + Vector(tuple(dv)) * float(spans.max()) * 2.5
        aim_at(cam, cv, up=up_hint)
        cd.ortho_scale = ortho
        path = riglib.render_still(outdir, "%s_hand_%s" % (tag, sname), view)
        views.append((view, path))
    return views


def main(argv=None):
    ensure_utf8_stdio()
    if bpy is None:
        print("HC SKIP 需在 blender 下运行（本机无 bpy）")
        return 0
    p = _parse_options(opts(argv))
    if p is None:
        print("HC ERR 缺 --src")
        return 2
    src, outdir, tag = p["src"], p["outdir"], p["tag"]
    res, side, ortho_k = p["res"], p["side"], p["ortho_k"]
    os.makedirs(outdir, exist_ok=True)
    meshes, _, _ = riglib.import_model(src)
    if not meshes:
        print("HC SKIP 无网格")
        return 0
    _scene, cam, cd = _prepare_scene(meshes, res)
    W = world_verts([x for x in meshes if len(x.data.vertices) >= MIN_VERTS] or meshes)
    lo, hi, spans, up, arm, depth = axes_of(W)
    ortho = float(spans[arm]) * ortho_k
    print("HC axes up=%d arm=%d depth=%d span=%s" %
          (up, arm, depth, tuple(round(float(s), 3) for s in spans)))

    out = []
    manifest = _manifest_base(src, tag, meshes, up, arm, depth, spans, res, ortho)
    for sname, sign in side_signs(side).items():
        c = hand_center(W, hi, spans, up, arm, depth, sign)
        # 极值带只框到指尖：沿手臂轴往体内退 0.42 画幅，指尖与腕口才同框
        c[arm] -= sign * ortho * 0.20
        for view, path in _render_side(cam, cd, outdir, tag, sname, c, depth, spans, ortho):
            out.append(path)
            manifest["views"]["%s_%s" % (sname, view)] = os.path.basename(path)
        manifest["views"].setdefault("center_" + sname, [round(float(v), 4) for v in c])
        print("HC %s side=%s center=%s ortho=%.4f mm/px=%.3f" %
              (tag, sname, tuple(round(float(v), 3) for v in c), ortho, ortho / res * 1000))
    jp = p["json"] or os.path.join(outdir, "%s_hand.json" % tag)
    write_json(jp, manifest, indent=1)
    print("HC DONE %d 张 → %s" % (len(out), jp))
    return 0


if __name__ == "__main__":
    sys.exit(main())