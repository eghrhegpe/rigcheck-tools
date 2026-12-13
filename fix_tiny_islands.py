"""fix_tiny_islands.py — 一次性修复：单面碎屑岛 + 零面积面（第一刀）

    blender -b x.blend -P _rigcheck/fix_tiny_islands.py -- --out y.blend [--dry]

口径（docs/1137 §六）：
  1) 单面孤岛：island 面数 == 1 且面积 < 1.0 mm² → context="FACES" 删除；
  2) 零面积面：f.calc_area() < 1e-10 → context="FACES" 删除（不动邻接非零面、不并点）；
  3) 清游离边：not e.link_faces 的边 → context="EDGES"；
  不调用 Merge by Distance，不动法线、不改材质槽、不碰权重。

这是显式修复动作，**不进 asset_contract 的门禁路径**；门禁只报红。
"""
import argparse
import json
import sys

import os

import bmesh
import bpy

# Blender 的 -P 不会把脚本目录放进 sys.path，直跑时 core/ 会 import 不到
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import actiongate_blender


def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="另存路径（源件不改）")
    ap.add_argument("--dry", action="store_true", help="只算不删")
    ap.add_argument("--tiny-area", type=float, default=1.0, help="单面岛面积线 mm²")
    ap.add_argument("--zero-area", type=float, default=1e-10, help="零面积面线 m²")
    ap.add_argument("--json", default="")
    ap.add_argument("--drop-loose-verts", action="store_true",
                    help="清游离边/孤立顶点（默认关：只删面，拓扑最小改动；前置清洗流水线显式开）")
    ap.add_argument("--drop-empty", action="store_true",
                    help="整件 100%% 零面积（尺寸 0 的贴片）或无面后清空时，连对象一起删（默认保留并报出）")
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return ap.parse_args(argv)


def island_faces(bm):
    seen = set()
    out = []
    for f0 in bm.faces:
        if f0.index in seen:
            continue
        stack, faces = [f0], []
        seen.add(f0.index)
        while stack:
            f = stack.pop()
            faces.append(f)
            for e in f.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index)
                        stack.append(nf)
        out.append(faces)
    return out


def main():
    a = parse()
    stats = {"objects": 0, "tiny_islands_deleted": 0, "tiny_faces_deleted": 0,
             "zero_faces_deleted": 0, "loose_edges_deleted": 0, "loose_verts_deleted": 0,
             "drop_loose_verts": a.drop_loose_verts, "details": []}
    for o in bpy.data.objects:
        if o.type != "MESH" or not o.data.vertices or o.name.startswith("WGT-"):
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.faces.ensure_lookup_table()

        total_faces = len(bm.faces)
        all_zero = total_faces > 0 and all(f.calc_area() < a.zero_area for f in bm.faces)
        if all_zero:
            stats["all_degenerate"] = stats.get("all_degenerate", 0) + 1
            stats["details"].append({"obj": o.name, "all_degenerate": True, "faces": total_faces})
            if a.drop_empty:
                stats.setdefault("dropped_objects", []).append(o.name)
                bm.free()
                if not a.dry:
                    bpy.data.objects.remove(o, do_unlink=True)
                continue
            bm.free()
            continue

        tiny = [fs for fs in island_faces(bm)
                if len(fs) == 1 and sum(f.calc_area() for f in fs) * 1e6 < a.tiny_area]
        zero = [f for f in bm.faces if f.calc_area() < a.zero_area]
        n_tiny_faces = sum(len(fs) for fs in tiny)

        if not a.dry:
            # 接线（2026-12-13 试点）：领域判据仍在本脚本（单面孤岛 + 面积阈值），
            # 「准不准删 / 怎么落盘」交给 actiongate + Blender 事务层。
            # 失败不提交：guarded_delete_faces 在副本上做，拒绝时原 bm 一个面都不动。
            drop_faces = [f for fs in tiny for f in fs] + [f for f in zero if f.is_valid]
            if drop_faces:
                bm.faces.index_update()
                new_bm, why, _info = actiongate_blender.guarded_delete_faces(
                    bm, [f.index for f in drop_faces], note=o.name)
                if new_bm is None:
                    stats.setdefault("guard_rejected", []).append(
                        {"obj": o.name, "reason": why})
                else:
                    bm.free()
                    bm = new_bm
            if a.drop_loose_verts:
                loose = [e for e in bm.edges if e.is_valid and not e.link_faces]
                if loose:
                    bmesh.ops.delete(bm, geom=loose, context="EDGES")
                    stats["loose_edges_deleted"] += len(loose)
                free_v = [v for v in bm.verts if v.is_valid and not v.link_edges and not v.link_faces]
                if free_v:
                    bmesh.ops.delete(bm, geom=free_v, context="VERTS")
                    stats["loose_verts_deleted"] = stats.get("loose_verts_deleted", 0) + len(free_v)
            bm.to_mesh(o.data)
            o.data.update()

        stats["objects"] += 1
        stats["tiny_islands_deleted"] += len(tiny)
        stats["tiny_faces_deleted"] += n_tiny_faces
        stats["zero_faces_deleted"] += len(zero)
        if tiny or zero:
            stats["details"].append({"obj": o.name, "tiny_islands": len(tiny),
                                     "tiny_faces": n_tiny_faces, "zero_faces": len(zero)})
        bm.free()

    if not a.dry:
        bpy.ops.wm.save_as_mainfile(filepath=a.out, copy=True)
    print("FIX %s 件=%d 单面岛=%d（面 %d）零面积面=%d 游离边=%d 游离顶点=%d"
          % ("DRY" if a.dry else "SAVED → " + a.out, stats["objects"],
             stats["tiny_islands_deleted"], stats["tiny_faces_deleted"],
             stats["zero_faces_deleted"], stats["loose_edges_deleted"],
             stats.get("loose_verts_deleted", 0)))
    for d in stats["details"][:10]:
        print("  %-28s 单面岛 %s / 零面积面 %s%s"
              % (d["obj"], d.get("tiny_islands", "-"), d.get("zero_faces", "-"),
                 "（整件退化）" if d.get("all_degenerate") else ""))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=1)
    print("__FIX_RC__=0")
    raise SystemExit(0)


if __name__ == "__main__":
    main()
