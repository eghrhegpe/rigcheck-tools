# -*- coding: utf-8 -*-
"""hand_closeup.py — 白模阶段的手部特写取景（无骨也能跑）

    blender -b --factory-startup -P _rigcheck/hand_closeup.py -- \
        --src <v3.obj|glb|blend> --outdir DIR --tag v3 [--res 1200] [--side both|L|R] [--ortho 0.125]

为什么另开一件（2026-12-15）：`hand_views` 与 `finger_count` 都靠 `DEF-hand.<side>` 权重圈手部，
**白模（S3 选版）没有这组骨，两件同时 SKIP**；而整身 `viewcompare` 1024px 里手只有 ~100px、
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
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy                      # noqa: E402
from mathutils import Vector    # noqa: E402

import render_common            # noqa: E402
import riglib                   # noqa: E402
from rigcheck_util import parse_kv_argv as opts, ensure_utf8_stdio  # noqa: E402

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


def main():
    ensure_utf8_stdio()
    o = opts()
    src = o.get("src")
    if not src:
        print("HC ERR 缺 --src")
        return 2
    outdir = os.path.abspath(o.get("outdir", "."))
    tag = o.get("tag", os.path.splitext(os.path.basename(src))[0])
    res = int(o.get("res", 1200))
    side = o.get("side", "both")
    ortho_k = float(o.get("ortho", 0.170))
    os.makedirs(outdir, exist_ok=True)

    meshes, _, _ = riglib.import_model(src)
    if not meshes:
        print("HC SKIP 无网格")
        return 0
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

    W = world_verts([x for x in meshes if len(x.data.vertices) >= MIN_VERTS] or meshes)
    lo, hi, spans, up, arm, depth = axes_of(W)
    ortho = float(spans[arm]) * ortho_k
    print("HC axes up=%d arm=%d depth=%d span=%s" %
          (up, arm, depth, tuple(round(float(s), 3) for s in spans)))

    sides = {"L": 1, "R": -1} if side == "both" else {side: 1 if side == "L" else -1}
    out = []
    for sname, sign in sides.items():
        c = hand_center(W, hi, spans, up, arm, depth, sign)
        cv = Vector(tuple(c))
        d = np.zeros(3)
        d[depth] = 1.0
        for view, dv, up_hint in (("front", d, "Z"), ("top", np.array([0.0, 0.0, 1.0]), "X")):
            cam.location = cv + Vector(tuple(dv)) * float(spans.max()) * 2.5
            cam.rotation_euler = (cv - cam.location).to_track_quat("-Z", up_hint).to_euler()
            cd.ortho_scale = ortho
            out.append(riglib.render_still(outdir, "%s_hand_%s" % (tag, sname), view))
        print("HC %s side=%s center=%s ortho=%.4f mm/px=%.3f" %
              (tag, sname, tuple(round(float(v), 3) for v in c), ortho, ortho / res * 1000))
    print("HC DONE %d 张" % len(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())