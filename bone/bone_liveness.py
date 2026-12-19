"""骨真在肢体里吗：转 DEF 骨，统计被驱动顶点的位置（世界坐标）。

这是 AGENTS 里已有的权威判据（「GLB 上转 DEF-thigh 45°，数腿区被驱动顶点占比」）。
本脚本把它做成坐标版：报告「被驱动顶点相对骨头的偏移方向」，
用来回答「骨架是照着哪一版网格摆的」。

用法（2026-12-19 工具化：不再硬编码某个角色的四个资产路径）：
    blender -b -P bone_liveness.py -- <a.glb|a.blend> [b.glb ...] [--out r.json]
    blender -b -P bone_liveness.py -- --glb a.glb --glb b.glb [--probes DEF-thigh.L,...]

坐标口径（2026-12-19 修）：`world_verts` 原来叫 world 却返回求值网格的**局部**坐标，
随后又拿世界坐标的 `arm.matrix_world @ pb.head` 去减它——对象带旋转/缩放/平移时系统性偏差。
现在求值顶点统一乘 `ev.matrix_world`，骨端也用世界坐标。探针默认左右上臂 + 左右大腿。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, json, os, sys
import numpy as np
from mathutils import Vector
from proc_io import write_json  # noqa: E402
from bone_geom import evaluated_world_verts  # noqa: E402

# (骨名, 旋转模式, 轴)：绕轴 45°
PROBES = [
    ("DEF-upper_arm.L", "XYZ", (0.0, 0.0, 1.0)),
    ("DEF-upper_arm.R", "XYZ", (0.0, 0.0, 1.0)),
    ("DEF-thigh.L", "XYZ", (1.0, 0.0, 0.0)),
    ("DEF-thigh.R", "XYZ", (1.0, 0.0, 0.0)),
]
PROBE_DEG = 45.0
MOVE_EPS_M = 0.002


def world_verts(mesh, dg):
    """求值后网格的**世界坐标**顶点 (N,3)。转发 bone_geom.evaluated_world_verts（riglib.world_co 唯一实现）。"""
    return evaluated_world_verts(mesh, dg)


def _open(path):
    if path.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=path)
        return None
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    return None


def run(path, probes=None):
    probes = list(PROBES if probes is None else probes)
    _open(path)
    scene = bpy.context.scene
    # 第四轮：原来取场景里第一个 ARMATURE，多骨架时和族内其它工具选的不是同一个
    from bone_geom import pick_armature
    arm = pick_armature(default=None)
    out = {"file": os.path.basename(path)}
    if arm is None:
        out["error"] = "no armature"
        return out
    from riglib import mesh_children
    cand = [o for o in mesh_children(arm) if len(o.data.vertices) > 100] or list(mesh_children(arm))
    if not cand:
        cand = [o for o in scene.objects if o.type == "MESH" and len(o.data.vertices) > 100] or \
               [o for o in scene.objects if o.type == "MESH"]
    if not cand:
        out["error"] = "no body mesh"
        return out
    mesh = max(cand, key=lambda o: len(o.data.vertices))
    out["armature"] = arm.name
    out["body"] = mesh.name
    out["n_verts"] = len(mesh.data.vertices)

    dg = bpy.context.evaluated_depsgraph_get()
    rest = world_verts(mesh, dg)
    out["rest_bbox_min"] = [round(float(x), 4) for x in rest.min(axis=0)]
    out["rest_bbox_max"] = [round(float(x), 4) for x in rest.max(axis=0)]

    out["probes"] = []
    for bname, mode, axis in probes:
        pb = arm.pose.bones.get(bname)
        if pb is None:
            out.setdefault("probes_skipped", []).append(bname)
            continue
        head = np.array(arm.matrix_world @ pb.head)
        mode_bak = pb.rotation_mode
        euler_bak = tuple(pb.rotation_euler)
        pb.rotation_mode = mode
        pb.rotation_euler = tuple(np.radians(PROBE_DEG) * np.array(axis))
        dg.update()
        after = world_verts(mesh, dg)
        d = np.linalg.norm(after - rest, axis=1)
        moved = d > MOVE_EPS_M
        rec = {
            "bone": bname,
            "bone_head": [round(float(x), 4) for x in head],
            "n_moved": int(moved.sum()),
            "moved_frac": round(float(moved.mean()), 4),
            "max_move": round(float(d.max()), 4),
        }
        if moved.sum():
            mv = rest[moved]
            rec["moved_bbox_min"] = [round(float(x), 4) for x in mv.min(axis=0)]
            rec["moved_bbox_max"] = [round(float(x), 4) for x in mv.max(axis=0)]
            rec["moved_centroid"] = [round(float(x), 4) for x in mv.mean(axis=0)]
            rec["centroid_minus_head"] = [round(float(x), 4) for x in (mv.mean(axis=0) - head)]
        out["probes"].append(rec)
        # 复位
        pb.rotation_euler = euler_bak
        pb.rotation_mode = mode_bak
        dg.update()
    return out


def main(argv=None):
    argv = list(sys.argv[sys.argv.index("--") + 1:] if argv is None else argv)
    paths, outp, probes = [], "", None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--glb" and i + 1 < len(argv):
            paths.append(argv[i + 1]); i += 2; continue
        if a == "--out" and i + 1 < len(argv):
            outp = argv[i + 1]; i += 2; continue
        if a == "--probes" and i + 1 < len(argv):
            known = {p[0]: p[2] for p in PROBES}
            probes = [(n.strip(), "XYZ", known.get(n.strip(), (1.0, 0.0, 0.0)))
                      for n in argv[i + 1].split(",") if n.strip()]
            i += 2; continue
        if not a.startswith("--"):
            paths.append(a)
        i += 1
    if not paths:
        print("用法：blender -b -P bone_liveness.py -- <a.glb|a.blend> [...] [--out r.json] [--probes B1,B2]")
        return 2
    rep = []
    for p in paths:
        r = run(p, probes)
        rep.append(r)
        print(json.dumps(r, ensure_ascii=False, indent=1))
    if outp:
        print("WROTE", write_json(outp, rep, indent=1))
    # 输入打不开 / 没骨架 / 没网格 → 没测到，返 2（untested）；原来静默返 0 等于假绿
    if any(r.get("error") for r in rep):
        return 2
    return 0


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main()))
