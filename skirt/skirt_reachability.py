"""skirt_reachability.py — 声明可达域（ProxyReachabilityAudit P0.1）

关键区别：
  OBSERVED_OCCUPANCY   当前帧裙面实际占据的体素（= 测量姿态）
  DECLARED_REACHABILITY 声明姿态包络下裙面扫掠的体素并集（+ 一圈边界不确定）
不把「当前裙面到哪里」当作可达域——否则代理漏掉的区域会自动变成不可达。

    blender -b <blend> --factory-startup -P skirt/skirt_reachability.py -- \
        --config configs/skirt_reachability.json --out reach.json \
        --obs-bone DEF-thigh.L --obs-angle 50 --obs-axis lat --obs-frame 30
"""
import hashlib
import json
import sys

import bpy
from mathutils import Quaternion, Vector

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from proc_io import read_json  # noqa: E402

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

SCHEMA = "skirt_reachability_set/1"


def dg(o):
    s = json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def set_pose(bone, axis, angle, frame=34):
    pb = L.arm.pose.bones[bone]
    pb.rotation_mode = "QUATERNION"
    M = (L.arm.matrix_world @ L.arm.data.bones[bone].matrix_local).to_3x3()
    axw = {"lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "world_y": (0.0, -1.0, 0.0),
           "abduct": (0.0, 1.0 if bone.endswith(".L") else -1.0, 0.0)}[axis]
    pb.rotation_quaternion = Quaternion((M.inverted() @ Vector(axw)).normalized(),
                                       angle * 3.141592653589793 / 180.0)
    bpy.context.scene.frame_set(frame)
    bpy.context.view_layer.update()


def cells_now(cell):
    """必须走 depsgraph：armature 变形只体现在 evaluated mesh 上。"""
    dg_ = bpy.context.evaluated_depsgraph_get()
    out = set()
    for ob in L.SKIRT_OBJS:
        eo = ob.evaluated_get(dg_)
        me = eo.to_mesh()
        mw = eo.matrix_world
        for v in me.vertices:
            p = mw @ v.co
            out.add((int(round(p.x / cell)), int(round(p.y / cell)), int(round(p.z / cell))))
        eo.to_mesh_clear()
    return out


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/skirt_reachability.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    ap.add_argument("--obs-bone", default="DEF-thigh.L")
    ap.add_argument("--obs-angle", type=float, default=50.0)
    ap.add_argument("--obs-axis", default="lat")
    ap.add_argument("--obs-frame", type=int, default=30)
    a = ap.parse_args(argv)
    cfg = read_json(a.config)
    if cfg.get("status") != "FROZEN":
        raise SystemExit("可达域规则未冻结")
    cell = cfg["algorithm"]["cell_mm"] / 1000.0
    apply_names(L, bpy, a.objs.split(","), a.legs.split(","), a.legbones.split(","))

    # 1) 观测占据域（测量姿态）
    set_pose(a.obs_bone, a.obs_axis, a.obs_angle, a.obs_frame)
    obs = cells_now(cell)

    # 2) 声明可达域 = 包络内扫掠并集
    env = cfg["declared_envelope"]
    poses, union = [], set()
    for axis in env["motion_axes"]:
        for side in env["sides"]:
            for ang in env["angles_deg"]:
                b = "DEF-thigh.%s" % side
                set_pose(b, axis, ang, 34)
                c = cells_now(cell)
                union |= c
                poses.append({"bone": b, "axis": axis, "angle_deg": ang, "frame": 34, "cells": len(c)})
    # 3) 留出姿态验证（不参与并集）
    ho_cfg = {"bone": "DEF-thigh.R", "axis": "abduct", "angle_deg": 35.0, "frame": 34}
    set_pose(ho_cfg["bone"], ho_cfg["axis"], ho_cfg["angle_deg"], ho_cfg["frame"])
    ho = cells_now(cell)
    # 并集保留给留出姿态前先备份
    covered = len(ho & union)
    cover = round(covered / max(len(ho), 1), 4)

    # 4) 边界不确定圈：紧邻 concrete 的单元
    ring = set()
    for (x, y, z) in union:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    t = (x + dx, y + dy, z + dz)
                    if t not in union:
                        ring.add(t)

    doc = {"schema": SCHEMA, "readonly": True, "status": "FROZEN",
           "rule_revision": dg(cfg),
           "rule": cfg,
           "observed_occupancy": {"pose": {"bone": a.obs_bone, "axis": a.obs_axis,
                                           "angle_deg": a.obs_angle, "frame": a.obs_frame},
                                  "cells": len(obs),
                                  "cells_not_in_reachability": len(obs - union)},
           "declared_reachability": {"sweep": poses, "concrete_cells": len(union),
                                     "boundary_ring_cells": len(ring),
                                     "cell_mm": cfg["algorithm"]["cell_mm"]},
           "holdout_check": {"pose": ho_cfg, "cells": len(ho), "covered_by_union": covered,
                             "coverage": cover,
                             "verdict": "PASS" if cover >= 0.95 else "PARTIAL"},
           "concrete": sorted(list(union)), "ring": sorted(list(ring)),
           "note": ("声明可达域来自冻结包络的扫掠并集，不是当前帧的实际占据；"
                    "边界一圈标 UNKNOWN 不并入可达；留出姿态只用于覆盖率自检")}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    print("REACH %s rev=%s concrete=%d ring=%d obs=%d obs_outside=%d holdout=%.4f %s" % (
        a.out, doc["rule_revision"], len(union), len(ring), len(obs),
        doc["observed_occupancy"]["cells_not_in_reachability"], cover, doc["holdout_check"]["verdict"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(ARGV))
