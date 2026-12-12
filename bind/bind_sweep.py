# -*- coding: utf-8 -*-
"""bind_sweep.py — 一批候选件过同一副骨架、同一套 heat，产出「绑定是否真生效」的分布

    blender -b <骨架源.blend> -P _rigcheck/bind_sweep.py -- \
        --src <骨架源.blend> --cands a.glb b.glb ... --out /tmp/sweep.jsonl

每条读数四个字段：覆盖（未加权/瘦/弱/零骨）、判词、左/右腿「真跟脚率」、左/右最大位移。
真跟脚率 = 该侧顶点里，推同侧 foot_ik 40mm 后位移 >0.5mm 的占比。
它是「权重有没有落在参与求值的链上」的直接读数，heat 静默失败会被它一眼照出来。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils import Matrix

from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
import bindlab  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402

o = parse_kv_argv()
src = o.get("src")
cands = o.get("cands", "")
cands = cands.split(",") if isinstance(cands, str) else list(cands)
out_path = o.get("out", "/tmp/bind_sweep.jsonl")

arm, src_mesh, rig_name = bindlab.load_skeleton(src)
print(f"SKEL {rig_name} bones={len(arm.data.bones)} src_verts={len(src_mesh.data.vertices)}")


def snap(mesh):

    return vert_array(mesh)   # 唯一实现：core/eval.py



def reset_pose():
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    for n in ("thigh_parent.L", "thigh_parent.R"):
        if arm.pose.bones.get(n):
            arm.pose.bones[n]["IK_FK"] = 0.0
    bpy.context.view_layer.update()


def side_bound(mesh, mm=40.0):
    """推同侧 foot_ik，看该侧顶点有多少真的跟着动。"""
    res = {}
    base = snap(mesh)
    # 左右分界用两髋头连线（件的朝向可能已转 90°，世界 X 不可靠）
    _bl = arm.matrix_world @ arm.data.bones["DEF-thigh.L"].head_local
    _br = arm.matrix_world @ arm.data.bones["DEF-thigh.R"].head_local
    _axis = (_bl - _br).normalized()
    _mid = (_bl + _br) / 2
    xs = (base - np.array(_mid)) @ np.array(_axis)
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        pb = arm.pose.bones.get(f"foot_ik.{side}")
        if pb is None:
            res[side] = dict(err="NO_IK")
            continue
        reset_pose()
        b2 = snap(mesh)
        pb.matrix = Matrix.Translation((0, 0, mm / 1000.0)) @ pb.matrix
        bpy.context.view_layer.update()
        d = np.linalg.norm(snap(mesh) - b2, axis=1) * 1000.0
        m = (xs * sgn) > 0.02
        res[side] = dict(n=int(m.sum()),
                         follow=round(float((d[m] > 0.5).mean()), 3) if m.any() else None,
                         max_mm=round(float(d[m].max()), 2) if m.any() else None)
    reset_pose()
    return res


rows = []
with open(out_path, "w", encoding="utf-8") as fh:
    for path in [c for c in cands if c.strip()]:
        tag = os.path.basename(os.path.dirname(os.path.dirname(path))) or os.path.basename(path)
        before = {ob.name for ob in bpy.data.objects}
        row = dict(cand=tag, file=os.path.basename(path))
        try:
            mesh, imp = bindlab.import_candidate(path)
            row.update(norm=bindlab.normalize_to(mesh, src_mesh), **imp)
            row["bind"] = bindlab.bind_heat(mesh, arm)
            row["wnorm"] = bindlab.normalize_weights(mesh, limit=4)
            cov = bindlab.bone_coverage(mesh, arm)
            row["cov"] = {k: cov[k] for k in ("verts", "unweighted_pct", "bones",
                                              "empty_bones", "thin_bones", "weak_bones")}
            row["gate"] = bindlab.gate(cov)
            row["side"] = side_bound(mesh)
        except Exception as exc:                     # 单件失败不许打断整批
            row["err"] = f"{type(exc).__name__}: {exc}"
        rows.append(row)
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        sl = row.get("side", {})
        print("SWEEP " + json.dumps({
            "cand": tag, "gate": (row.get("gate") or {}).get("verdict"),
            "unw": (row.get("cov") or {}).get("unweighted_pct"),
            "empty": len((row.get("cov") or {}).get("empty_bones", []) or []),
            "followL": (sl.get("L") or {}).get("follow"), "followR": (sl.get("R") or {}).get("follow"),
            "maxL": (sl.get("L") or {}).get("max_mm"), "maxR": (sl.get("R") or {}).get("max_mm"),
            "err": row.get("err")}, ensure_ascii=False))
        for ob in [x for x in bpy.data.objects if x.name not in before]:
            bpy.data.objects.remove(ob, do_unlink=True)

print("WROTE " + out_path)
