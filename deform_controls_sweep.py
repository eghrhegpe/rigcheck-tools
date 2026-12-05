# -*- coding: utf-8 -*-
"""deform_controls_sweep.py — 控制骨口径的形变闸门复测（不是新闸门，是同一闸门的另一条姿态路径）

    blender -b asset.blend --python deform_controls_sweep.py -- --out r.json [--deg 45] [--bones "spine,upper_arm"]

为什么要有：`probe_deform` 摆的是 **DEF 骨本身**（rotation_euler 直写）。2026-12-05 实测，
在盘的交付件全部挂着 `Copy Transforms` / `Stretch To`（Rigify 结构），直写会被约束覆盖 ⇒
`poses_run=0`；而台账里 438 姿态的旧读数是别的时刻量的。于是「形变超线 56%」既复现不了，
也不知道换个口径还算不算数。

本脚本只做一件事：**按设计摆驱动骨**（DEF-upper_arm.L → upper_arm_fk.L，必要时切 IK_FK=1），
摆完必须看到目标 DEF 骨真的动了，再量网格边长增量；摆不动的骨单独计数（`unposable`），
绝不混进「通过」。

口径提示：控制骨的轴 ≠ DEF 骨的轴（脊柱段实测差 1.2×~5.7×，docs/762），
所以本读数只能与**同口径**读数比，不能直接与 `deform_probe` 的旧数混算。
"""
import argparse
import json
import re
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riglib import (clear_pose, edge_lengths, mesh_children,  # noqa: E402
                    neutralize_double_deform, pick_armature)
from rigcheck_util import ensure_utf8_stdio, gate_mm  # noqa: E402

ensure_utf8_stdio()

REV = 1


def _args(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--deg", type=float, default=45.0)
    ap.add_argument("--bones", default="", help="只测这些骨（逗号分隔子串匹配）")
    ap.add_argument("--top", type=int, default=8)
    return ap.parse_args(argv)


def fk_candidates(name):
    """DEF 骨 → 控制骨候选名（Rigify 惯例）。

    认三种尾巴：`.L/.R`（upper_arm.L → upper_arm_fk.L）、三位序号（spine.001 → spine_fk.001）、
    无尾巴（spine → spine_fk）。早期只处理序号，导致无 `DEF-` 前缀的骨架全判不可摆。
    """
    base = name
    for pre in ("DEF-", "ORG-", "MCH-"):
        if base.startswith(pre):
            base = base[len(pre):]
            break
    m = re.match(r"^(.*?)(\.(?:L|R|\d{3}))?$", base)
    stem, tail = (m.group(1), m.group(2) or "") if m else (base, "")
    out = [stem + "_fk" + tail]
    if tail and tail not in (".L", ".R"):
        out.append(stem + "_fk")
    return out


def control_candidates(arm, bone_name, depth=4):
    """命名映射 + 沿 Copy Transforms 的 subtarget 上溯，返回去重后的候选列表。"""
    cands = [c for c in fk_candidates(bone_name) if c in arm.pose.bones]
    chain, name, seen = [], bone_name, {bone_name}
    for _ in range(depth):
        pb = arm.pose.bones.get(name)
        if pb is None:
            break
        nxt = None
        for c in pb.constraints:
            if c.type == "COPY_TRANSFORMS" and getattr(c, "subtarget", ""):
                nxt = c.subtarget
                break
        if not nxt or nxt in seen:
            break
        chain.append(nxt)
        seen.add(nxt)
        name = nxt
    out = []
    for c in cands + chain:
        if c not in out:
            out.append(c)
    return out


def world_co(ob, dg):
    eo = ob.evaluated_get(dg)
    me = eo.to_mesh()
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    eo.to_mesh_clear()
    co = co.reshape(-1, 3)
    mw = np.array(ob.matrix_world, dtype=np.float64)
    return co @ mw[:3, :3].T + mw[:3, 3]


def main(argv=None):
    a = _args(argv[1:] if argv and argv[0].endswith(".py") else argv)
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    neutralize_double_deform(meshes)

    # rest 快照 + 联合包围盒（gate 口径与 probe_deform 一致：身高 × 0.9%）
    lo, hi, parts = np.full(3, np.inf), np.full(3, -np.inf), []
    for ob in meshes:
        me = ob.data
        co = np.empty(len(me.vertices) * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        ed = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)
        mw = np.array(ob.matrix_world, dtype=np.float64)
        w = co @ mw[:3, :3].T + mw[:3, 3]
        lo, hi = np.minimum(lo, w.min(0)), np.maximum(hi, w.max(0))
        parts.append((ob, ed, edge_lengths(w, ed)))
    height = float(hi[2] - lo[2])
    gate = float(gate_mm(height))

    # 切 FK 模式（IK 模式下 FK 控制骨被断开，摆它整套不动）
    switched = []
    for pb in arm.pose.bones:
        if "IK_FK" in pb and abs(float(pb["IK_FK"])) < 0.5:
            pb["IK_FK"] = 1.0
            switched.append(pb.name)
    if switched:
        print(f"IK_FK→1.0（{len(switched)} 个开关）")

    deform = [b.name for b in arm.data.bones if b.use_deform]
    if a.bones:
        keys = [k.strip() for k in a.bones.split(",") if k.strip()]
        deform = [b for b in deform if any(k.lower() in b.lower() for k in keys)]

    ctrl = {}
    for bn in deform:
        for cand in control_candidates(arm, bn):
            clear_pose(arm)
            bpy.context.view_layer.update()
            base = np.array(arm.pose.bones[bn].matrix, dtype=np.float64)
            arm.pose.bones[cand].rotation_euler = (0.0, 0.0, 0.0)
            arm.pose.bones[cand].rotation_mode = "XYZ"
            arm.pose.bones[cand].rotation_euler = (np.deg2rad(45), 0.0, 0.0)
            bpy.context.view_layer.update()
            if float(np.abs(np.array(arm.pose.bones[bn].matrix, dtype=np.float64) - base).max()) > 1e-5:
                ctrl[bn] = cand
                break

    rows, unposable, blocked = [], [], []
    for bn in deform:
        if bn not in ctrl:
            unposable.append(bn)
            continue
        cand = ctrl[bn]
        target = arm.pose.bones[bn]
        for axis in range(3):
            for sign in (1, -1):
                clear_pose(arm)
                bpy.context.view_layer.update()
                rest_mat = np.array(target.matrix, dtype=np.float64)
                e = [0.0, 0.0, 0.0]
                e[axis] = np.deg2rad(a.deg * sign)
                ctl = arm.pose.bones[cand]
                ctl.rotation_mode = "XYZ"
                ctl.rotation_euler = e
                bpy.context.view_layer.update()
                if float(np.abs(np.array(target.matrix, dtype=np.float64) - rest_mat).max()) < 1e-5:
                    blocked.append({"bone": bn, "via": cand, "axis": "XYZ"[axis], "deg": a.deg * sign})
                    continue
                dg = bpy.context.evaluated_depsgraph_get()
                dg.update()
                mx = 0.0
                over = 0
                for ob, ed, bl in parts:
                    c = world_co(ob, dg)
                    d = np.abs(edge_lengths(c, ed) - bl) * 1000.0
                    mx = max(mx, float(d.max()))
                    over += int((d > gate).sum())
                rows.append({"bone": bn, "via": cand, "axis": "XYZ"[axis], "deg": a.deg * sign,
                             "max_mm": round(mx, 2), "over_edges": over})
    clear_pose(arm)
    bpy.context.view_layer.update()

    rows.sort(key=lambda r: -r["max_mm"])
    failed = [r for r in rows if r["max_mm"] > gate]
    doc = {
        "tool": "deform_controls_sweep", "tool_rev": REV,
        "arm": arm.name, "meshes": [o.name for o in meshes],
        "height_m": round(height, 4), "gate_mm": round(gate, 2), "deg": a.deg,
        "deform_bones": len(deform), "posable_bones": len(ctrl), "unposable_bones": len(unposable),
        "poses_run": len(rows), "failed_poses": len(failed),
        "fail_ratio": round(len(failed) / max(1, len(rows)), 3),
        "blocked": blocked, "unposable": unposable,
        "worst": rows[: a.top],
        "controls": ctrl,
    }
    Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"CONTROLS_SWEEP {arm.name} 身高 {height:.3f}m gate {gate:.1f}mm 骨 {len(deform)}"
          f"（可控 {len(ctrl)} / 不可控 {len(unposable)}）姿态 {len(rows)} 失败 {len(failed)}"
          f"（{100.0 * len(failed) / max(1, len(rows)):.0f}%）")
    for r in rows[: a.top]:
        print(f"  {r['bone']:24} via {r['via']:22} {r['axis']}{r['deg']:+g}°  {r['max_mm']:7.1f}mm"
              f"  ×{r['max_mm'] / gate:5.1f}  over={r['over_edges']}")
    print(f"写出 {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []))
