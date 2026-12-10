# -*- coding: utf-8 -*-
"""spine_split_probe.py — 把「70° 单骨」拆成 N 个关节分摊，量应变随 N 的下降（glb 口径）。

    blender -b chain_koharu_pin3.blend --python spine_split_probe.py -- \
        --total 70 --joints 1,2,3,4,7 --out reports/.../koharu_split70.json

回答「要不要整条人体骨架」：本 rig 已是 7 节 DEF-spine（每节 87mm），
真实前屈 70° 会分到 3–7 节；闸门现行「单骨 70°」是协议造出来的极端档。
只读：导出 glb → 导入（无约束）→ 每节各转 total/N → 量 skin 并集。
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

CHAIN = ["DEF-spine.001", "DEF-spine.002", "DEF-spine.003", "DEF-spine.004",
         "DEF-spine.005", "DEF-spine.006"]


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"total": 70.0, "joints": "1,2,3,4,6", "out": "split.json", "asset": "asset"}
    i = 0
    while i < len(argv):
        if argv[i] == "--total":
            o["total"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--joints":
            o["joints"] = argv[i + 1]; i += 2
        elif argv[i] == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif argv[i] == "--asset":
            o["asset"] = argv[i + 1]; i += 2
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
    """每节加一份 world-X 旋转增量（局部 basis 换算），链上累积 = N×deg。"""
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
    arm0 = pick_arm(); meshes0 = skin_meshes(arm0)
    bpy.ops.export_scene.gltf(filepath="/tmp/spine_split_rest.glb", export_format="GLB",
                              export_skins=True, export_all_influences=True,
                              export_materials="NONE", use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath="/tmp/spine_split_rest.glb")
    arm = pick_arm(); meshes = skin_meshes(arm)

    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}
    rows = []
    for n in [int(x) for x in o["joints"].split(",") if x.strip()]:
        bones = CHAIN[:n]
        # 单节情形用 DEF-spine.002（闸门原档），多节从 .001 起摊
        if n == 1:
            bones = ["DEF-spine.002"]
        ps._clear(arm)
        apply_chain(arm, bones, o["total"] / n)
        r = measure(arm, meshes, rest, edges, base)
        r.update({"joints": n, "bones": bones, "deg_each": round(o["total"] / n, 1)})
        rows.append(r)
        print("SPLIT N=%d  每节 %.1f°  p999 %.2f  ELS %.3f  abs %.1fmm  max %.1fmm  disp %.1fmm"
              % (n, o["total"] / n, r["p999"], r["els"], r["abs_p999_mm"],
                 r["abs_max_mm"], r["max_disp_mm"]))
        ps._clear(arm)

    data = {"asset": o["asset"], "total_deg": o["total"], "rows": rows}
    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("SPLIT -> %s" % out)


if __name__ == "__main__":
    main()
