"""skirt_proxy_spec.py — ProxyGeometry 规格（第十一轮 P2/P3 前置）

代理几何必须是**独立、可版本化**的东西，不能是「真值再抽样」。本脚本从资产里**推导**代理并把
推导过程写成 provenance，供审计：

  · 腿：按骨段（thigh / shin）生成解析胶囊，半径 = 该骨段所属网格顶点到骨轴距离的 P90；
  ·  pelvis-glute：本资产里没有这块碰撞网格（对象清单只有 leg_L/leg_R 与裙/肢体），
    因此写进 `absent` 段并标 `GEOMETRY_ABSENT_IN_ASSET`。**不拿肢体胶囊去顶替臀部团块。**

    blender -b <blend> --factory-startup -P skirt/skirt_proxy_spec.py -- --out spec.json
"""
import json
import sys

import bpy
import numpy as np

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from core.geom import seg_dist as _seg_dist  # noqa: E402

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

SCHEMA = "skirt_proxy_spec/1"
# 不按骨名硬配网格：本资产里 leg_L 由 DEF-*.R 组驱动（骨名与解剖侧相反，B08 已查实）。
# 这里按「该网格上累计权重最大的 thigh / shin 组」反查驱动骨，避免再用名字猜侧别。
LEG_MESHES = ("leg_L", "leg_R")
RADIUS_PCT = 90.0


def _w(pb, attr):
    return np.array((L.arm.matrix_world @ getattr(pb, attr))[:])


def _dist_to_seg(p, a, b):
    """点到骨段距离：转发 core.geom.seg_dist（全仓唯一实现）。"""
    return _seg_dist(p, a, b)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--objs", default=None)
    ap.add_argument("--legs", default=None)
    ap.add_argument("--legbones", default=None)
    a = ap.parse_args(argv)
    out = a.out
    if a.objs:
        apply_names(L, bpy, a.objs.split(","), a.legs.split(",") if a.legs else [],
                    a.legbones.split(",") if a.legbones else None)

    proxies, absent = [], []
    for mesh_name in LEG_MESHES:
        ob = bpy.data.objects.get(mesh_name)
        if ob is None:
            absent.append({"id": "all_%s" % mesh_name, "reason": "SOURCE_MISSING", "mesh": mesh_name})
            continue
        mass = {}
        for g in ob.vertex_groups:
            mass[g.name] = 0.0
        for v in ob.data.vertices:
            for g in v.groups:
                nm = ob.vertex_groups[g.group].name
                mass[nm] = mass.get(nm, 0.0) + g.weight
        for kind, pat in (("thigh", "DEF-thigh"), ("shin", "DEF-shin")):
            cands = [(m, n) for n, m in mass.items() if n.startswith(pat + ".")]
            if not cands:
                absent.append({"id": "%s_%s" % (kind, mesh_name), "reason": "NO_VERTEX_GROUP", "mesh": mesh_name})
                continue
            bone = max(cands)[1]
            pb = L.arm.pose.bones.get(bone)
            if pb is None:
                absent.append({"id": "%s_%s" % (kind, mesh_name), "reason": "BONE_MISSING", "bone": bone})
                continue
            a, b = _w(pb, "head"), _w(pb, "tail")
            grp = ob.vertex_groups[bone]
            gi = grp.index
            mw = ob.matrix_world
            dists = []
            for v in ob.data.vertices:
                if any(g.group == gi and g.weight > 0.5 for g in v.groups):
                    dists.append(_dist_to_seg(np.array((mw @ v.co)[:]), a, b))
            if not dists:
                absent.append({"id": "%s_%s" % (kind, mesh_name), "reason": "NO_WEIGHTED_VERTICES",
                               "bone": bone, "mesh": mesh_name})
                continue
            r = float(np.percentile(dists, RADIUS_PCT))
            mcx = sum((ob.matrix_world @ v.co).x for v in ob.data.vertices) / len(ob.data.vertices)
            side = "MIDLINE" if abs(mcx) < 0.005 else ("LEFT" if mcx < 0 else "RIGHT")
            proxies.append({
                "id": "%s_%s" % (kind, mesh_name),
                "type": "capsule", "bone": bone, "segment": kind, "mesh": mesh_name,
                "a": [round(float(x), 6) for x in a], "b": [round(float(x), 6) for x in b],
                "radius_m": round(r, 6), "tol_mm": 0.0,
                "provenance": ("DERIVED_P90_RADIAL_FROM_MESH:%s:group=%s:n=%d:rest_pose"
                               % (mesh_name, bone, len(dists))),
                "approx": True,
                "approx_note": "胶囊是腿网格的解析近似（P90 半径），不是资产自带碰撞体",
                "anatomical_side": side,
                "anatomical_side_source": "REST_MESH_CENTROID_X",
                "proxy_source": "INFERRED_FROM_SKIN_WEIGHTS",
                "proxy_geometry_type": "CAPSULE",
                "proxy_driver_bone": bone,
                "proxy_axis_source": "BONE_HEAD_TAIL/rest_pose",
                "proxy_radius_method": "WEIGHTED_VERTEX_RADIAL_P90(weight>0.5,n=%d)" % len(dists),
                "proxy_coordinate_frame": "blender-scene-world/+Z-up/meters",
            })
    # 臀部团块：资产里没有这块碰撞网格，如实报缺，不顶替
    has_glute = any(o.type == "MESH" and ("glute" in o.name.lower() or "pelvis" in o.name.lower()
                                          or "hip" in o.name.lower()) for o in bpy.data.objects)
    if not has_glute:
        absent.append({"id": "pelvis_glute", "reason": "GEOMETRY_ABSENT_IN_ASSET",
                       "note": "对象清单里无 pelvis/glute/hip 网格；腰臀真值目前没有代理可查，"
                               "不得用肢体胶囊替代"})

    doc = {"schema": SCHEMA, "armature": L.arm.name,
           "armature_world_z": round(float((L.arm.matrix_world @ L.arm.data.bones[0].matrix_local).to_translation().z), 6),
           "proxies": proxies, "absent": absent,
           "derivation": {"radius_percentile": RADIUS_PCT, "weight_threshold": 0.5,
                          "pose": "rest（frame 1，未驱动）"}}
    write_json(out, doc, indent=1, newline=True)
    print("PROXYSPEC %s capsules=%d absent=%d" % (out, len(proxies), len(absent)))
    for p in proxies:
        print("  %-12s r=%.1fmm  %s" % (p["id"], p["radius_m"] * 1000, p["provenance"]))
    for a in absent:
        print("  ABSENT %-12s %s" % (a["id"], a["reason"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(ARGV))