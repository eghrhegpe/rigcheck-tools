"""Read-only G6 root-cause probe: decomposition for one varied-bone LBS pose."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pose import pose_sweep as ps  # noqa: E402
import measure_metrics as mm  # noqa: E402
from tools.rig import rig_profile as rp  # noqa: E402
from tools.weight.weight_bind_contract import mesh_plan  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--part", required=True)
    p.add_argument("--bone", required=True)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:])
    obj = bpy.data.objects[args.part]
    mods = [m for m in obj.modifiers if m.type == "ARMATURE"]
    if len(mods) != 1 or mods[0].use_deform_preserve_volume:
        raise ValueError("probe requires one ordinary LBS armature modifier")
    arm = mods[0].object
    bone = args.bone
    ps._clear(arm)
    rest = np.array(ps._co(obj), dtype=float)
    edges = ps._edges([obj])[obj.name]
    base = np.linalg.norm(rest[edges[:, 1]] - rest[edges[:, 0]], axis=1)
    keep = mm.keep_mask(base)
    poses = [row for row in ps.sweep(arm, [obj], [bone], [-60, 0, 60], [-60, 60]) if row["part"] == obj.name]
    s = max(poses, key=lambda row: row["p999"])
    ps._pose2(arm, bone, s["x"], s["z"])
    delta = np.array((arm.matrix_world @ arm.pose.bones[bone].matrix
                      @ arm.data.bones[bone].matrix_local.inverted()
                      @ arm.matrix_world.inverted()))
    fullmove = rest @ delta[:3, :3].T + delta[:3, 3] - rest
    desc = {bone, *(b.name for b in arm.data.bones[bone].children_recursive)}
    plans = mesh_plan(obj)
    weights = np.array([sum(w for n, w in row if n in desc) for row in plans])
    cur = np.array(ps._co(obj), dtype=float)
    ratio = np.linalg.norm(cur[edges[:, 1]] - cur[edges[:, 0]], axis=1) / np.maximum(base, 1e-12)
    qavg = weights[edges].mean(axis=1)
    e_same = (rest[edges[:, 1]] - rest[edges[:, 0]]) + qavg[:, None] * (fullmove[edges[:, 1]] - fullmove[edges[:, 0]])
    ratio_same = np.linalg.norm(e_same, axis=1) / np.maximum(base, 1e-12)
    max_err = np.max(np.linalg.norm(rest + weights[:, None] * fullmove - cur, axis=1))
    incidence = {}
    for poly in obj.data.polygons:
        for key in poly.edge_keys:
            incidence[key] = incidence.get(key, 0) + 1
    threshold = {"skin": rp.ACCEPT_STRETCH_SKIN, "cloth": rp.ACCEPT_STRETCH_CLOTH,
                 "hair": rp.ACCEPT_STRETCH_HAIR}[s["class"]]
    hot = np.flatnonzero(keep & (ratio > threshold))
    head = np.array(arm.matrix_world @ arm.data.bones[bone].head_local)
    idx = sorted(hot, key=lambda i: -ratio[i])[:10]
    rows = []
    for i in idx:
        a, b = edges[i]
        mid = (rest[a] + rest[b]) / 2
        rows.append({"edge": [int(a), int(b)], "faces_on_edge": incidence.get(tuple(sorted((a, b))), 0),
                     "rest_mm": float(1000*base[i]), "stretch": float(ratio[i]),
                     "mid_world_m": mid.tolist(), "to_joint_mm": float(1000*np.linalg.norm(mid-head)),
                     "weight_on_moving_chain": weights[[a, b]].tolist(),
                     "weights": [plans[a], plans[b]], "equal_endpoint_weight_ratio": float(ratio_same[i])})
    out = {"gate_cell": s, "world_joint_m": head.tolist(), "lbs_max_error_mm": 1000 * float(max_err),
           "stretch_threshold": threshold, "hot_count": len(hot),
           "hot_equal_endpoint_weight_max": float(ratio_same[hot].max()) if len(hot) else None,
           "top_edges":rows}
    args.out.write_text(json.dumps(out, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
