# -*- coding: utf-8 -*-
"""rig_from_joints.py — 按外部关节坐标建 `DEF-*` 骨架（不猜比例）

与 `tools/rig/rig_geo.py` 的分工：geo_rig 用「按身高归一的固定比例」放骨，适合无参照的冷启动；
本工具吃一份**外部关节坐标**（人工绑定件的关节、扫描件、参照骨架），原样落到骨上，
用于回答「骨放对地方之后，项目绑权重链路能不能过闸」。
入口定位：外部关节坐标专用落骨（非 run.py skelbuild 公共 builder）；pmx_fit --emit-joints 的 roles 表请走 rig_stub --joints。

关节文件格式（世界坐标，单位米，Blender Z-up）：
  {"bones": [{"name": "DEF-spine", "head": [x,y,z], "tail": [x,y,z], "parent": null}, ...]}
父必须先于子出现；`.L/.R` 约定 L=+x（同 `rigcheck_util.side`）。

用法：
  blender -b <白模.blend> --python rig_from_joints.py -- --joints j.json --out y.blend
                                                [--mesh NAME] [--arm RIG-uj] [--json r.json]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from rigcheck_util import read_json  # noqa: E402

REV = 1


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--joints", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--mesh", default=None)
    p.add_argument("--arm", default="RIG-uj")
    p.add_argument("--json", default=None)
    return p.parse_args(argv)


def main():
    import bpy
    from mathutils import Vector

    a = parse_args()
    spec = read_json(a.joints)
    bones_spec = spec["bones"]

    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if a.mesh:
        mesh = bpy.data.objects[a.mesh]
    else:
        mesh = max(meshes, key=lambda o: len(o.data.vertices))

    arm_data = bpy.data.armatures.new(a.arm)
    arm = bpy.data.objects.new(a.arm, arm_data)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones
    made = []
    for b in bones_spec:
        e = eb.new(b["name"])
        e.head = Vector(b["head"])
        e.tail = Vector(b["tail"])
        if (e.tail - e.head).length < 1e-4:
            e.tail = e.head + Vector((0, 0, 1e-3))
        if b.get("parent"):
            e.parent = eb[b["parent"]]
            e.use_connect = False
        e.use_deform = True
        made.append(b["name"])
    bpy.ops.object.mode_set(mode="OBJECT")

    # 清旧骨架/旧组，挂新
    for m in list(mesh.modifiers):
        if m.type == "ARMATURE":
            mesh.modifiers.remove(m)
    for g in list(mesh.vertex_groups):
        mesh.vertex_groups.remove(g)
    for n in made:
        mesh.vertex_groups.new(name=n)
    mod = mesh.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    mesh.parent = arm
    mesh.matrix_parent_inverse = arm.matrix_world.inverted()

    rep = {"rev": REV, "armature": a.arm, "mesh": mesh.name, "bones": len(made),
           "verts": len(mesh.data.vertices), "joints": a.joints}
    print("RIGU", json.dumps(rep, ensure_ascii=False))
    bpy.ops.wm.save_as_mainfile(filepath=a.out)
    if a.json:
        write_json(Path(a.json), rep, indent=1)


if __name__ == "__main__":
    main()
