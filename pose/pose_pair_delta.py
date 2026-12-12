"""两个 blend 在同一姿态下的顶点位移差（第五十三轮）

用途：量化"改权重/裁权重"的形变代价——`weight_prune4` 把超 4 影响裁到 4 之后，
形变掉多少毫米必须量出来，否则"裁到合规"只是纸面合规（用户口径：裁重了形变会掉）。
同源拓扑的两个文件（同顶点数/同对象名）逐顶点比较；`--deg 0` 是**正对照**，必须 0.00mm，
不为 0 说明两份文件拓扑不同，后续读数无意义。

用法:
  blender -b A.blend --python pose_pair_delta.py -- A.blend B.blend --bone 左腕 --deg 60 --axis z [--json out.json]
  多骨：--bone 左腕:60 --bone 左ひじ:45（每根带角度）
"""
import json
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np


def _apply(blend, specs, axis, reset=True, mute=False):
    bpy.ops.wm.open_mainfile(filepath=blend)
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.use_deform))
    if reset:
        # 文件里**可能存着非静止姿态**：不清掉的话"rest 正对照"量的是旧姿态下的权重差
        # （Koharu 实测：不清姿态时 rest 读数 1.604mm，清完全 0）。
        for pb in arm.pose.bones:
            pb.location = (0, 0, 0)
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.scale = (1, 1, 1)
    if mute:
        for pb in arm.pose.bones:
            for c in pb.constraints:
                c.mute = True
    for name, deg in specs:
        pb = arm.pose.bones.get(name)
        if pb is None:
            raise SystemExit("PDELTA-BONE-MISSING %s in %s" % (name, blend))
        pb.rotation_mode = 'XYZ'
        idx = {'x': 0, 'y': 1, 'z': 2}[axis]
        pb.rotation_euler[idx] += deg * 3.141592653589793 / 180.0
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for o in bpy.data.objects:
        if o.type != 'MESH' or not any(m.type == 'ARMATURE' for m in o.modifiers):
            continue
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        co = np.empty(len(me.vertices) * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        co = np.c_[co, np.ones(len(co))] @ np.array(mw.transposed())
        out[o.name] = co[:, :3]
        ev.to_mesh_clear()
    return out


def main(argv):
    a, b = argv[0], argv[1]
    specs, axis, json_out = [], "z", ""
    i = 2
    while i < len(argv):
        if argv[i] == "--bone":
            nm, _, dg = argv[i + 1].partition(":")
            specs.append((nm, float(dg or 0)))
            i += 2
        elif argv[i] == "--deg":
            specs.append((specs[0][0] if specs else "hips", float(argv[i + 1])))
            i += 2
        elif argv[i] == "--axis":
            axis = argv[i + 1]
            i += 2
        elif argv[i] == "--json":
            json_out = argv[i + 1]
            i += 2
        else:
            i += 1
    A = _apply(a, specs, axis, reset="--keep-pose" not in argv, mute="--mute-constraints" in argv)
    B = _apply(b, specs, axis, reset="--keep-pose" not in argv, mute="--mute-constraints" in argv)
    if set(A) != set(B):
        raise SystemExit("PDELTA-TOPO 对象集不同：%s vs %s" % (sorted(A), sorted(B)))
    rows, allmax, tot = [], 0.0, 0
    acc = []
    for name in sorted(A):
        if A[name].shape != B[name].shape:
            raise SystemExit("PDELTA-TOPO %s 顶点数不同 %s vs %s" % (name, A[name].shape, B[name].shape))
        d = np.linalg.norm(A[name] - B[name], axis=1) * 1000.0
        acc.append(d)
        rows.append({"obj": name, "verts": int(len(d)), "max_mm": round(float(d.max()) if len(d) else 0, 3),
                     "gt1mm": int((d > 1).sum()), "gt5mm": int((d > 5).sum())})
        allmax = max(allmax, float(d.max()) if len(d) else 0.0)
        tot += len(d)
    d = np.concatenate(acc) if acc else np.zeros(1)
    rep = {"a": a, "b": b, "pose": specs, "axis": axis, "verts": tot,
           "max_mm": round(allmax, 3), "mean_mm": round(float(d.mean()), 4),
           "p50_mm": round(float(np.percentile(d, 50)), 4),
           "p95_mm": round(float(np.percentile(d, 95)), 4),
           "p999_mm": round(float(np.percentile(d, 99.9)), 4),
           "gt1mm": int((d > 1).sum()), "gt5mm": int((d > 5).sum()), "objects": rows}
    print("PDELTA pose=%s axis=%s verts=%d max=%.3fmm p95=%.3f p99.9=%.3f mean=%.4f gt1mm=%d gt5mm=%d"
          % ("+".join("%s:%.0f" % s for s in specs) or "rest", axis, rep["verts"], rep["max_mm"],
             rep["p95_mm"], rep["p999_mm"], rep["mean_mm"], rep["gt1mm"], rep["gt5mm"]))
    if json_out:
        open(json_out, "w", encoding="utf-8").write(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[sys.argv.index("--") + 1:]))
