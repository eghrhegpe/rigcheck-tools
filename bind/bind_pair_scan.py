# -*- coding: utf-8 -*-
"""bind_pair_scan.py — 一个进程里跑完多对候选：绑定 + 覆盖 + 双侧 40mm 形变读数

    blender -b <骨架源.blend> -P _rigcheck/bind/bind_pair_scan.py -- \
        --src <骨架源.blend> --pairs "标签:文件|标签:文件|..." --out /tmp/pairs.jsonl

读数口径与 strain_scan 完全一致（推 foot_ik 40mm、边增量、l0>=2.5mm 才计），
但不再为每个件起一次 Blender。绑定一律走 bindlab（含朝向对齐），报告里带 rot_deg。
"""
import tempfile
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
from core.foot_pose import reset_pose_basis, zero_thigh_parent_ik_fk  # noqa: E402
from bind import bind_lab as bindlab  # noqa: E402
from rigcheck_util import jsonl_line, parse_kv_argv  # noqa: E402

o = parse_kv_argv()
src = o["src"]
pairs = []
for chunk in o.get("pairs", "").split("|"):
    if not chunk.strip():
        continue
    lab, f = chunk.split(":", 1)
    pairs.append((lab.strip(), f.strip()))
out_path = o.get("out", os.path.join(tempfile.gettempdir(), "pairs.jsonl"))
MINL0 = float(o.get("minl0", 2.5))
MM = float(o.get("mm", 40))

arm, src_mesh, rig_name = bindlab.load_skeleton(src)
print(f"SKEL {rig_name} bones={len(arm.data.bones)}")


def snap(mesh):

    return vert_array(mesh)   # 唯一实现：core/eval.py



def reset():
    zero_thigh_parent_ik_fk(arm)
    reset_pose_basis(arm)


def weights(mesh):
    names = [g.name for g in mesh.vertex_groups]
    gi = {n: i for i, n in enumerate(names)}
    W = np.zeros((len(mesh.data.vertices), len(names)), dtype=np.float32)
    for v in mesh.data.vertices:
        for g in v.groups:
            W[v.index, g.group] = g.weight
    return W, gi


def strain(mesh, side):
    pb = arm.pose.bones.get("foot_ik.%s" % side)
    if pb is None:
        return dict(err="NO_IK")
    reset()
    R = snap(mesh)
    pb.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ pb.matrix
    bpy.context.view_layer.update()
    C = snap(mesh)
    e = np.array([list(ed.vertices) for ed in mesh.data.edges])
    l0 = np.linalg.norm(R[e[:, 0]] - R[e[:, 1]], axis=1) * 1000
    l1 = np.linalg.norm(C[e[:, 0]] - C[e[:, 1]], axis=1) * 1000
    inc = l1 - l0
    ok = l0 >= MINL0
    W, gi = weights(mesh)
    kn = arm.data.bones.get("ORG-shin.%s" % side) or arm.data.bones.get("DEF-shin.%s" % side)
    knee = (arm.matrix_world @ kn.head_local).z * 1000
    shf = W[:, gi.get("DEF-shin.%s" % side, 0)] + W[:, gi.get("DEF-foot.%s" % side, 0)]
    below = (R[:, 2] * 1000 < knee - 30)
    band = (shf > 0.5)[e[:, 0]] & (shf > 0.5)[e[:, 1]] & below[e[:, 0]] & below[e[:, 1]]
    reset()
    return dict(all_max=round(float(inc.max()), 2) if len(inc) else None,
                p99=round(float(np.percentile(inc[ok], 99)), 2) if ok.any() else None,
                over5=int((inc[ok] > 5).sum()), over2=int((inc[ok] > 2).sum()),
                band_max=round(float(inc[band].max()), 2) if band.any() else None,
                sides=int(ok.sum()))


rows = []
with open(out_path, "w", encoding="utf-8") as fh:
    for lab, path in pairs:
        before = {ob.name for ob in bpy.data.objects}
        row = dict(label=lab, file=os.path.basename(path))
        try:
            mesh, imp = bindlab.import_candidate(path)
            row.update(norm=bindlab.normalize_to(mesh, src_mesh), **imp)
            row["bind"] = bindlab.bind_heat(mesh, arm)
            bindlab.normalize_weights(mesh, limit=4)
            cov = bindlab.bone_coverage(mesh, arm)
            row["cov"] = {k: cov[k] for k in ("verts", "unweighted_pct", "n_empty",
                                              "empty_bones", "thin_bones", "weak_bones")}
            row["gate"] = bindlab.gate(cov)
            row["L"] = strain(mesh, "L")
            row["R"] = strain(mesh, "R")
        except Exception as exc:
            row["err"] = f"{type(exc).__name__}: {exc}"
        rows.append(row)
        fh.write(jsonl_line(row))
        fh.flush()
        print("PAIR " + json.dumps({k: row.get(k) for k in ("label", "err")} |
                                   {"rot": (row.get("norm") or {}).get("rot_deg"),
                                    "gate": (row.get("gate") or {}).get("verdict"),
                                    "unw": (row.get("cov") or {}).get("unweighted_pct"),
                                    "maxL": (row.get("L") or {}).get("all_max"),
                                    "maxR": (row.get("R") or {}).get("all_max"),
                                    "p99L": (row.get("L") or {}).get("p99"),
                                    "p99R": (row.get("R") or {}).get("p99"),
                                    "ov5L": (row.get("L") or {}).get("over5"),
                                    "ov5R": (row.get("R") or {}).get("over5")},
                                  ensure_ascii=False))
        for ob in [x for x in bpy.data.objects if x.name not in before]:
            bpy.data.objects.remove(ob, do_unlink=True)
print("WROTE " + out_path)
