# -*- coding: utf-8 -*-
"""asset_profile.py — 一件资产的「形态档案」：把每件独有的形状特征落成 JSON。

asset.json 已经记了 顶点/三角/材质/骨骼数/贴图 sha，但记不出「这件长什么样」：
428 个壳、壳有多大、是不是 T 姿、UV 岛多少、texel 密度散不散、哪几根骨超长。
这些数恰好决定后面该用哪种工具、阈值能卡在哪，所以单独落一份 sidecar。

    /home/user/bpyenv/bin/python asset_profile.py --blend x.blend --out x.profile.json
"""
import json
import os
import sys

import bpy
import numpy as np

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from paths_hash import sha256_file as sha256  # noqa: E402
from pose import pose_audit    # noqa: E402
from tools.uv import uv_probe  # noqa: E402
from mesh.mesh_topo import component_labels  # noqa: E402
from rigcheck_util import SUSPECT_BONE_SHARE  # noqa: E402  （跨半身骨判定线唯一来源）
from core.mesh_scan import mesh_edges  # noqa: E402

PROFILE_REV = 1


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))

    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons)]
    junk = [o.name for o in meshes
            if any(c.name == "glTF_not_exported" for c in o.users_collection)]
    real = [o for o in meshes if o.name not in junk]

    verts = sum(len(o.data.vertices) for o in real)
    polys = sum(len(o.data.polygons) for o in real)
    quads = sum(1 for o in real for p in o.data.polygons if len(p.vertices) == 4)
    tris = sum(1 for o in real for p in o.data.polygons if len(p.vertices) == 3)
    ngons = polys - quads - tris

    # 壳（连通域）分布：逐对象并查集，再汇总
    sizes = []
    for o in real:
        me = o.data
        lab = component_labels(len(me.vertices), mesh_edges(me))
        uniq, inv = np.unique(lab, return_inverse=True)
        sizes.extend(np.bincount(inv).tolist())
    sizes = np.array(sizes) if sizes else np.array([0])
    shells = {
        "count": int(len(sizes)),
        "median_verts": int(np.median(sizes)),
        "max_verts": int(sizes.max()),
        "max_share": round(float(sizes.max() / max(1, verts)), 4),
        "under_200": int((sizes < 200).sum()),
        "under_200_share": round(float((sizes < 200).mean()), 4),
    }

    # 姿态（有骨架才判）
    pose = {"class": None}
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is not None:
        try:
            m = pose_audit.measure_armature(arm)
            cls = pose_audit.classify(m.get("pitch_deg", 0.0), m.get("elbow_deg", 0.0),
                                      m.get("wrist_deg"))
            pose = {"class": cls,
                    "pitch_deg": round(float(m.get("pitch_deg", 0.0)), 1),
                    "elbow_deg": round(float(m.get("elbow_deg", 0.0)), 1),
                    "wrist_deg": None if m.get("wrist_deg") is None else round(float(m["wrist_deg"]), 1)}
        except Exception as e:      # 读不出就记原因，不瞎填
            pose = {"class": "UNREADABLE", "reason": str(e)[:80]}

    # 高度与长骨
    zs = [(o.matrix_world @ v.co).z for o in real for v in o.data.vertices]
    height = float(max(zs) - min(zs)) if zs else 0.0
    bones = {"deform": 0, "suspect": []}
    if arm is not None:
        dbs = [b for b in arm.data.bones if b.use_deform]
        bones["deform"] = len(dbs)
        if height > 0:
            bones["suspect"] = [[b.name, round(b.length / height, 2)]
                                for b in dbs if b.length / height > SUSPECT_BONE_SHARE]

    # UV
    uv = {"islands": 0, "cover": None, "overlap": None, "density_p95": None, "density_p99": None}
    if real and all(o.data.uv_layers for o in real):
        islands = 0
        ratios = []
        for o in real:
            uv_layer = o.data.uv_layers[0].data
            arr = np.empty(len(uv_layer) * 2); uv_layer.foreach_get("uv", arr)
            arr = arr.reshape(-1, 2)
            islands += uv_probe._islands(o.data, arr)
            for p in o.data.polygons:
                li = list(p.loop_indices)
                vs = [o.data.vertices[v].co for v in p.vertices]
                a3 = sum((vs[j] - vs[0]).cross(vs[j + 1] - vs[0]).length / 2
                         for j in range(1, len(vs) - 1))
                a2 = sum(abs((arr[li[j]][0] - arr[li[0]][0]) * (arr[li[j + 1]][1] - arr[li[0]][1])
                            - (arr[li[j + 1]][0] - arr[li[0]][0]) * (arr[li[j]][1] - arr[li[0]][1])) / 2
                         for j in range(1, len(li) - 1))
                if a3 > 1e-12 and a2 > 1e-12:
                    ratios.append((a2 / a3) ** 0.5)
        if ratios:
            r = np.array(ratios); r = r / np.median(r)
            uv["density_p95"], uv["density_p99"] = [round(float(x), 2)
                                                    for x in np.percentile(r, [95, 99])]
        cov, ov = uv_probe.raster_overlap(512)
        uv.update({"islands": int(islands), "cover": round(float(cov), 4),
                   "overlap": int(ov)})

    # 贴图
    imgs = []
    for im in bpy.data.images:
        if im.source == "FILE" or im.name.lower().endswith((".png", ".jpg")):
            imgs.append({"name": im.name, "res": [int(im.size[0]), int(im.size[1])],
                         "packed": bool(im.packed_file)})

    doc = {"profile_rev": PROFILE_REV, "blend": os.path.basename(a.blend),
           "sha256": sha256(a.blend),
           "geometry": {"vertices": verts, "polygons": polys, "quads": quads,
                        "tris": tris, "ngons": ngons,
                        "quad_share": round(quads / max(1, polys), 4),
                        "height_m": round(height, 4)},
           "topology": {"shells": shells, "objects": len(real), "junk_objects": junk},
           "pose": pose, "bones": bones, "uv": uv,
           "textures": {"count": len(imgs), "images": imgs[:8]}}
    out = a.out or os.path.splitext(a.blend)[0] + ".profile.json"
    write_json(out, doc, indent=1)
    print(f"PROFILE {os.path.basename(a.blend)} shells={shells['count']} "
          f"quad={doc['geometry']['quad_share']:.2f} pose={pose.get('class')} "
          f"uv_islands={uv['islands']} cover={uv['cover']} → {out}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
