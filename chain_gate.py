# -*- coding: utf-8 -*-
"""chain_gate.py — 整链摊派口径的门禁读数（glb 交付口径）。

    blender -b chain_koharu_pin3.blend --python chain_gate.py -- \
        --totals 45,60,70 --joints 6 --out reports/.../koharu_chain_gate.json

为什么（ADR §二十.50）：闸门现行「单骨 ±70」在解剖上不存在；真人前屈由 5–7 节分摊。
这里把总角**均摊**到整条 DEF 脊柱链，在 glb（无约束）上量 skin 并集：
  p999 / ELS / abs p99.9 / max / 最大位移，并给出 vs 2.0 的判词。
只读：导出 glb 后量，不改 blend。
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
import mathutils

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import measure_metrics as mm  # noqa: E402
import pose_sweep as ps  # noqa: E402

SPINE = ["DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
         "DEF-spine.004", "DEF-spine.005", "DEF-spine.006"]


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"totals": "45,60,70", "joints": 6, "out": "chain_gate.json", "asset": "asset",
         "mode": "chain"}
    i = 0
    while i < len(argv):
        for k in ("--totals", "--out", "--asset", "--mode"):
            if argv[i] == k:
                o[k[2:]] = argv[i + 1]; i += 2; break
        else:
            if argv[i] == "--joints":
                o["joints"] = int(argv[i + 1]); i += 2
            else:
                i += 1
    return o


def pick_arm():
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a)) if arms else None


def skin_meshes(arm):
    return [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
            and ps.klass(m.name) == "skin"]


def apply_chain(arm, bones, deg_each):
    R = mathutils.Matrix.Rotation(np.radians(deg_each), 3, "X")
    for b in bones:
        pb = arm.pose.bones.get(b)
        if pb is None:
            continue
        m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (m.inverted() @ R @ m).to_quaternion()
    ps._flush()


def measure(arm, meshes, rest, edges, base):
    cur = {m.name: ps._co(m) for m in meshes}
    l0s, l1s, disp = [], [], 0.0
    for n, e in edges.items():
        if not len(e):
            continue
        k = base[n] >= mm.MIN_EDGE
        if not k.any():
            continue
        l0s.append(base[n][k])
        l1s.append(np.linalg.norm(cur[n][e[k][:, 0]] - cur[n][e[k][:, 1]], axis=1))
        disp = max(disp, float(np.linalg.norm(cur[n] - rest[n], axis=1).max()))
    l0 = np.concatenate(l0s); l1 = np.concatenate(l1s)
    r = mm.report(l0, l1, min_edge=mm.MIN_EDGE)
    return {"p999": round(float(r["p999"]), 3), "els": round(float(r["els"]), 4),
            "abs_p999_mm": round(float(r["abs_p999_mm"]), 1),
            "abs_max_mm": round(float(r["abs_max_mm"]), 1),
            "max_disp_mm": round(disp * 1000, 1), "n": int(r["n"])}


def main():
    o = parse_argv()
    totals = [float(x) for x in o["totals"].split(",") if x.strip()]
    arm0 = pick_arm(); m0 = skin_meshes(arm0)
    bpy.ops.export_scene.gltf(filepath="/tmp/chain_gate_rest.glb", export_format="GLB",
                              export_skins=True, export_all_influences=True,
                              export_materials="NONE", use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath="/tmp/chain_gate_rest.glb")
    arm = pick_arm(); meshes = skin_meshes(arm)

    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}

    rows = []
    for total in totals:
        if o["mode"] == "single":
            bones, each = ["DEF-spine.002"], total
        else:
            bones = SPINE[:o["joints"]]
            each = total / len(bones)
        ps._clear(arm)
        applied = [b for b in bones if b in arm.pose.bones]
        apply_chain(arm, applied, each)
        r = measure(arm, meshes, rest, edges, base)
        r.update({"total_deg": total, "joints": len(applied), "deg_each": round(each, 1),
                  "verdict": "PASS" if r["p999"] <= 2.0 else "FAIL"})
        rows.append(r)
        print("CHAIN %-5s %5.1f° / %d 节，每节 %.1f°  p999 %.2f  ELS %.3f  abs %.1fmm  max %.1fmm  disp %.1fmm"
              % (r["verdict"], total, len(applied), each, r["p999"], r["els"],
                 r["abs_p999_mm"], r["abs_max_mm"], r["max_disp_mm"]))
        ps._clear(arm)

    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    data = {"asset": o["asset"], "mode": o["mode"], "joints": o["joints"],
            "rows": rows, "limit": 2.0}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("CHAIN -> %s" % out)


main()
