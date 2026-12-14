"""skirt_asset_fingerprint.py — 资产独立性指纹（Blender 侧，只读）

为什么不能直接拿 .blend 的整文件 sha 当几何指纹：Blender 保存会改无关元数据、对象顺序、
内部布局。真正要回答的是「这两件是不是同一份几何」——所以指纹落在**网格内容**上：
顶点坐标（固定精度、排序规范化）+ 面数 + 面积和 + 包围盒。

用法:
    blender -b <blend> --factory-startup -P skirt/skirt_asset_fingerprint.py -- \
        --objs cloth_long,cloth_top --legs leg_L,leg_R [--out /tmp/fp.json]

输出 JSON 字段：
    file_sha256          整文件哈希（同路径换件的粗筛）
    skeleton_signature   骨架体系指纹（与 PenGate 同一写法）
    meshes               逐对象的几何摘要
    mesh_fingerprint     参与判重的网格集合摘要（裙件 + 腿件）
    source_geometry_id   可选：派生来源声明（对象自定义属性），没有就 null → 判重只能到 UNKNOWN
"""
import hashlib
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from skirt_name_override import parse_argv  # noqa: E402

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OPTS, _TAG, _KV = parse_argv(ARGV, ("--objs", "--legs", "--out"))
ROUND = 5


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _h(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def skeleton_signature(arm):
    bn = sorted(b.name for b in arm.data.bones)
    inner = hashlib.sha1("\n".join(bn).encode()).hexdigest()[:16]
    skirt = [b for b in bn if b.startswith("SKIRT-") and b != "SKIRT-ROOT"]
    cols = len({b.split("-")[1] for b in skirt}) if skirt else 0
    layers = len({b.split("-")[2] for b in skirt}) if skirt else 0
    return {"signature": "%s|%s|SKIRT-%sx%s|sha1:%s" % (arm.name, len(bn), cols, layers, inner),
            "armature": arm.name, "bones": len(bn),
            "skirt_cols": cols, "skirt_layers": layers,
            "sorted_bone_name_sha1_16": inner}


def mesh_geometry(obj):
    """排序后的坐标 + 面数 + 面积和 + 包围盒 → 与对象顺序/保存布局无关。"""
    mw = obj.matrix_world
    coords = sorted(tuple(round(c, ROUND) for c in (mw @ v.co)) for v in obj.data.vertices)
    zs = [c[2] for c in coords]
    area = float(sum(p.area for p in obj.data.polygons))
    return {
        "vertex_count": len(obj.data.vertices),
        "face_count": len(obj.data.polygons),
        "positions_sha256": _h(coords),
        "area_mm2": round(area * 1e6, 2),
        "z_range": [round(min(zs), ROUND), round(max(zs), ROUND)] if zs else None,
        "transform_sha256": _h([round(x, ROUND) for row in mw for x in row]),
    }


def main():
    rel = os.path.relpath(bpy.data.filepath, "/home/user/dev/AI-3d-model-library")
    names = (OPTS["--objs"] or "").split(",") + (OPTS["--legs"] or "").split(",")
    names = [n for n in names if n in bpy.data.objects]
    arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
              key=lambda o: len(o.data.bones), default=None)
    meshes = {n: mesh_geometry(bpy.data.objects[n]) for n in names}
    src = None
    for n in names:
        src = bpy.data.objects[n].get("source_geometry_id") or src
    out = {
        "asset": rel,
        "file_sha256": sha256_file(bpy.data.filepath),
        "skeleton_signature": skeleton_signature(arm) if arm else None,
        "meshes": meshes,
        "mesh_fingerprint": _h(sorted(meshes.items())),
        "source_geometry_id": src,
        "note": ("mesh_fingerprint 只用于识别「完全相同 / 明显重复」；"
                 "判不出派生关系时必须是 UNKNOWN，由人复核，不能自动计入独立资产。"),
    }
    p = OPTS["--out"]
    if p:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print("FINGERPRINT " + json.dumps({"asset": rel, "mesh_fingerprint": out["mesh_fingerprint"],
                                       "file_sha256": out["file_sha256"][:16],
                                       "source_geometry_id": src}, ensure_ascii=False))
    print("FPJSON %s" % (p or "(stdout only)"))


main()
