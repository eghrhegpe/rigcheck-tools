# -*- coding: utf-8 -*-
"""glb_ruler.py — 交付口径探针：同姿势下 blend 尺 vs glb 尺（导出→重导入）。

    blender -b chain_koharu_pin3.blend --python glb_ruler.py -- \
        --out reports/ruler_2026-12-09/koharu_glb.json --asset koharu \
        [--poses "DEF-spine.002:70,-70;DEF-upper_arm.R:-60,60"]

只读：glb 写进 out 同目录，不改 blend。存在的理由（ADR §二十.45 方案 A）：
闸门用 blend+bbone 的读数判 WARN，但交付的是 glb；这里把两个口径的量并列，
并记录顶点/边数差（导出器焊重复 loop，数量会变，禁止按索引比）。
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
import pose_util  # noqa: E402

MIN_EDGES_MM = (0.0, 2.0, 4.0)


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"out": "glb_ruler.json", "asset": "asset",
         "poses": "DEF-spine.002:70,-70;DEF-upper_arm.R:-60,60"}
    i = 0
    while i < len(argv):
        if argv[i] == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif argv[i] == "--asset":
            o["asset"] = argv[i + 1]; i += 2
        elif argv[i] == "--poses":
            o["poses"] = argv[i + 1]; i += 2
        else:
            i += 1
    return o


def poses_of(spec):
    out = []
    for chunk in spec.split(";"):
        if ":" not in chunk:
            continue
        bone, degs = chunk.split(":", 1)
        for d in [x for x in degs.split(",") if x.strip()]:
            out.append((bone.strip(), float(d)))
    return out


def pick_arm():
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    if not arms:
        return None
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a))


def meshes_of(arm):
    if arm is not None:
        ms = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm]
        if ms:
            return ms
    return [m for m in bpy.data.objects if m.type == "MESH"]


def world_rot(arm, bone):
    """当前该骨的世界旋转增量：pose 3x3 × rest 3x3 的逆。"""
    pb = arm.pose.bones[bone]
    m_rest = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    m_pose = (arm.matrix_world @ pb.matrix).to_3x3()
    return m_pose @ m_rest.inverted()


def pose_by_world(arm, bone, rot):
    """把世界旋转增量落到 pose bone 的局部 basis（导入骨轴向被重估时用它复现同一姿势）。"""
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    ps._clear(arm)
    pose_util.mute(pb)          # 与大姿势扫描同源：不静音约束，COPY_TRANSFORMS 会把姿势盖回去
    m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (m.inverted() @ rot @ m).to_quaternion()
    ps._flush()
    return True


def measure(arm, meshes, poses, world=False):
    """返回 [(bone, deg, report 字典)]；world=True 时用世界旋转复现（供 glb 侧用）。"""
    ps.BASE.clear()
    ps._clear(arm)
    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}
    rows = []
    for bone, deg in poses:
        if bone not in arm.pose.bones:
            rows.append({"bone": bone, "deg": deg, "missing": True})
            continue
        if isinstance(deg, mathutils.Matrix):
            pose_by_world(arm, bone, deg)
            shown = 0.0
        else:
            if not ps._pose2(arm, bone, deg, 0.0):
                rows.append({"bone": bone, "deg": deg, "missing": True})
                continue
            shown = deg
        cur = {m.name: ps._co(m) for m in meshes}
        l0s, l1s = [], []
        for n, e in edges.items():
            if not len(e):
                continue
            l1 = np.linalg.norm(cur[n][e[:, 0]] - cur[n][e[:, 1]], axis=1)
            l0s.append(base[n]); l1s.append(l1)
        l0 = np.concatenate(l0s); l1 = np.concatenate(l1s)
        disp = max(float(np.linalg.norm(cur[n] - rest[n], axis=1).max()) for n in cur)
        # 分类并集：skin/cloth/hair（与闸门 G6/G6t 的账本同构）
        cls_l0, cls_l1 = {}, {}
        for n, e in edges.items():
            if not len(e):
                continue
            k = mm.keep_mask(base[n])
            if not k.any():
                continue
            c = ps.klass(n)
            cls_l0.setdefault(c, []).append(base[n][k])
            cls_l1.setdefault(c, []).append(
                np.linalg.norm(cur[n][e[k][:, 0]] - cur[n][e[k][:, 1]], axis=1))
        per = {}
        for me in MIN_EDGES_MM:
            r = mm.report(l0, l1, min_edge=me / 1000.0)
            per["%.1f" % me] = {k: (round(v, 4) if isinstance(v, float) else v)
                                for k, v in r.items()}
            for c in cls_l0:
                rc = mm.report(np.concatenate(cls_l0[c]), np.concatenate(cls_l1[c]),
                               min_edge=me / 1000.0)
                per["%.1f" % me][c] = {"p999": round(rc["p999"], 3),
                                       "els": round(rc["els"], 4),
                                       "abs_p999_mm": round(rc["abs_p999_mm"], 1),
                                       "n": rc["n"]}
        rows.append({"bone": bone, "deg": shown, "max_disp_mm": round(disp * 1000, 1),
                     "min_edge_mm": per})
    ps._clear(arm)
    return rows, {"verts": int(sum(len(v) for v in rest.values())),
                  "edges": int(sum(len(e) for e in edges.values())),
                  "parts": sorted(rest)}


def main():
    o = parse_argv()
    poses = poses_of(o["poses"])
    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)

    arm = pick_arm()
    meshes = meshes_of(arm)
    blend_rows, blend_meta = measure(arm, meshes, poses)
    # 记录每格的「世界旋转增量」：导入骨轴向会被 glTF importer 重估，按局部欧拉角复现会走样
    world_R = []
    for bone, deg in poses:
        ok = ps._pose2(arm, bone, deg, 0.0)
        world_R.append(world_rot(arm, bone) if ok else None)
    ps._clear(arm)
    glb_path = out.with_suffix(".glb")
    bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB",
                              export_skins=True, export_all_influences=True,
                              export_materials="NONE", use_selection=False)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb_path))
    arm2 = pick_arm()
    meshes2 = meshes_of(arm2)
    glb_poses = [(b, (world_R[i] if world_R[i] is not None else d))
                 for i, (b, d) in enumerate(poses)]
    glb_rows, glb_meta = measure(arm2, meshes2, glb_poses, world=True)
    for b_row, g_row in zip(blend_rows, glb_rows):
        g_row["deg"] = b_row["deg"]          # 世界旋转档没有角度值，回填原始度数

    def pack(rows, meta):
        return {"meta": meta, "poses": rows}

    data = {"asset": o["asset"], "blend": pack(blend_rows, blend_meta),
            "glb": pack(glb_rows, glb_meta),
            "counts": {"blend_verts": blend_meta["verts"], "glb_verts": glb_meta["verts"],
                       "blend_edges": blend_meta["edges"], "glb_edges": glb_meta["edges"]},
            "min_edges_mm": list(MIN_EDGES_MM)}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("GLB %s blend(v%d/e%d) glb(v%d/e%d) -> %s"
          % (o["asset"], blend_meta["verts"], blend_meta["edges"],
             glb_meta["verts"], glb_meta["edges"], out))
    for b_row, g_row in zip(blend_rows, glb_rows):
        if b_row.get("missing") or g_row.get("missing"):
            print("GLB %s%+.0f 缺骨（blend %s / glb %s）"
                  % (b_row["bone"], b_row["deg"], b_row.get("missing"), g_row.get("missing")))
            continue
        print("GLB %-17s%+4.0f  p999 blend %.2f → glb %.2f ｜ els %.3f → %.3f ｜ abs %.1f → %.1f mm"
              % (b_row["bone"], b_row["deg"],
                 b_row["min_edge_mm"]["2.0"]["p999"], g_row["min_edge_mm"]["2.0"]["p999"],
                 b_row["min_edge_mm"]["2.0"]["els"], g_row["min_edge_mm"]["2.0"]["els"],
                 b_row["min_edge_mm"]["2.0"]["abs_p999_mm"], g_row["min_edge_mm"]["2.0"]["abs_p999_mm"]))


if __name__ == "__main__":
    main()
