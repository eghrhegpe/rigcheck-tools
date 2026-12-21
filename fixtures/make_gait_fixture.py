# -*- coding: utf-8 -*-
"""生成最小程序化步态夹具（GLB）：骨架 + 带实际权重的分段网格。

用途：给 anim_ik_walk/run 提供可重复的真实 Blender 行为基线，不依赖任何外部资产。
生成的是 .glb（load_rig_scope 走 glTF 导入），而不是 .blend。

用法：
  blender -b --factory-startup --python-exit-code 1 -P fixtures/make_gait_fixture.py -- --out /tmp/gait.glb
"""
import argparse
import math
import os
import sys

import bpy


def _box(verts, faces, c, h):
    i0 = len(verts)
    for dx in (-1, 1):
        for dy in (-1, 1):
            for dz in (-1, 1):
                verts.append((c[0] + dx * h[0], c[1] + dy * h[1], c[2] + dz * h[2]))
    for q in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
              (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
        faces.append(tuple(i0 + x for x in q))


def build(out_path, fault="", leg_profile="equal", facing="pos_x", reverse_knee_mm=50.0):
    knee_z = 0.68 if leg_profile == "short_thigh" else 0.52
    fx = -1.0 if facing == "neg_x" else 1.0
    foot_off = 0.08 if fault == "slide" else 0.0
    # 反关节负控：小腿骨 head 相对大腿尾后偏 reverse_knee_mm（保持大腿/小腿骨长不变），
    # 正常权重与网格不动，让真实 IK/求值后的膝落在髋-踝连线后方。
    rev = fault == "reverse_knee"
    thigh_len, shin_len = 0.90 - knee_z, knee_z - 0.12
    rev_off = float(reverse_knee_mm) / 1000.0 if rev else 0.0
    if rev and not (0.0 <= rev_off < min(thigh_len, shin_len)):
        raise ValueError("reverse_knee_mm 必须在 [0, %g) 内" % (min(thigh_len, shin_len) * 1000.0))
    knee_x = -rev_off * fx if rev else 0.0
    shin_head_z = (0.90 - math.sqrt(thigh_len ** 2 - rev_off ** 2)) if rev else knee_z
    ankle_z = ((0.90 - math.sqrt(thigh_len ** 2 - rev_off ** 2)
                - math.sqrt(shin_len ** 2 - rev_off ** 2)) if rev else 0.12)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ad = bpy.data.armatures.new("gait_rig")
    rig = bpy.data.objects.new("gait_rig", ad)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb = ad.edit_bones

    def bone(name, head, tail, parent=None, deform=True):
        b = eb.new(name)
        b.head, b.tail, b.use_deform = head, tail, deform
        if parent is not None:
            b.parent = eb[parent]
        return b

    bone("DEF-pelvis", (0, 0, 0.90), (0, 0, 1.00))
    bone("DEF-spine", (0, 0, 1.00), (0, 0, 1.20), "DEF-pelvis")
    bone("DEF-chest", (0, 0, 1.20), (0, 0, 1.42), "DEF-spine")
    bone("DEF-neck", (0, 0, 1.42), (0, 0, 1.50), "DEF-chest")
    bone("DEF-head", (0, 0, 1.50), (0, 0, 1.70), "DEF-neck")
    for s, sy in (("L", 1.0), ("R", -1.0)):
        y = 0.12 * sy
        bone("DEF-thigh." + s, (0, y, 0.90), (0, y, knee_z), "DEF-pelvis")
        bone("DEF-shin." + s, (knee_x, y, shin_head_z), (0, y, ankle_z), "DEF-thigh." + s)
        bone("DEF-foot." + s, (foot_off * fx, y, ankle_z),
             ((0.14 + foot_off) * fx, y, ankle_z - 0.06), "DEF-shin." + s)
        bone("DEF-toe." + s, ((0.14 + foot_off) * fx, y, ankle_z - 0.06),
             ((0.22 + foot_off) * fx, y, ankle_z - 0.08), "DEF-foot." + s)
        ay = 0.22 * sy
        bone("DEF-upper_arm." + s, (0, ay, 1.38), (0, ay + 0.20 * sy, 1.38), "DEF-chest")
        bone("DEF-forearm." + s, (0, ay + 0.20 * sy, 1.38),
             (0, ay + 0.40 * sy, 1.38), "DEF-upper_arm." + s)
    bpy.ops.object.mode_set(mode="OBJECT")

    verts, faces, owner = [], [], []

    def part(bone_name, c, h):
        start = len(verts)
        _box(verts, faces, c, h)
        owner.extend([bone_name] * (len(verts) - start))

    part("DEF-pelvis", (0, 0, 0.95), (0.08, 0.15, 0.06))
    part("DEF-spine", (0, 0, 1.10), (0.09, 0.16, 0.09))
    part("DEF-chest", (0, 0, 1.31), (0.10, 0.17, 0.10))
    part("DEF-head", (0, 0, 1.60), (0.10, 0.10, 0.10))
    for s, sy in (("L", 1.0), ("R", -1.0)):
        y = 0.12 * sy
        thigh_c = 0.71 if leg_profile == "equal" else (0.90 + knee_z) / 2.0
        thigh_h = 0.18 if leg_profile == "equal" else (0.90 - knee_z) / 2.0 - 0.01
        shin_c = 0.32 if leg_profile == "equal" else (knee_z + 0.12) / 2.0
        shin_h = 0.19 if leg_profile == "equal" else (knee_z - 0.12) / 2.0 - 0.01
        part("DEF-thigh." + s, (0, y, thigh_c), (0.055, 0.055, thigh_h))
        part("DEF-shin." + s, (0, y, shin_c), (0.045, 0.045, shin_h))
        part("DEF-foot." + s, ((0.055 + foot_off) * fx, y, 0.055), (0.085, 0.05, 0.055))
        part("DEF-toe." + s, ((0.19 + foot_off) * fx, y, 0.035), (0.035, 0.045, 0.035))
        ay = 0.22 * sy
        part("DEF-upper_arm." + s, (0, ay + 0.10 * sy, 1.38), (0.04, 0.10, 0.04))
        part("DEF-forearm." + s, (0, ay + 0.30 * sy, 1.38), (0.035, 0.10, 0.035))

    weights = [{bn: 1.0} for bn in owner]

    def blend_column(y, rings, rx=0.03, ry=0.03):
        """连续分段柱：跨关节环用混合权重，供边长变化/拉伸基线使用。"""
        base = len(verts)
        for k, (z, wd) in enumerate(rings):
            for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                verts.append((dx * rx, y + dy * ry, z))
                weights.append(dict(wd))
        for k in range(len(rings) - 1):
            a = base + k * 4
            b = a + 4
            for j in range(4):
                faces.append((a + j, a + (j + 1) % 4, b + (j + 1) % 4, b + j))

    for s_, sy in (("L", 1.0), ("R", -1.0)):
        y = 0.12 * sy
        mid_w = {"DEF-thigh." + s_: 0.5, "DEF-shin." + s_: 0.5}
        low_w = ({"DEF-pelvis": 1.0} if fault == "stretch"
                 else {"DEF-shin." + s_: 1.0})
        rings = ([(0.90, {"DEF-thigh." + s_: 1.0}),
                  (0.70, {"DEF-thigh." + s_: 1.0}),
                  (0.52, mid_w),
                  (0.32, {"DEF-shin." + s_: 1.0}),
                  (0.12, low_w)] if leg_profile == "equal" else [
                     (0.90, {"DEF-thigh." + s_: 1.0}),
                     (0.5 * (0.90 + knee_z), {"DEF-thigh." + s_: 1.0}),
                     (knee_z, mid_w),
                     (0.5 * (knee_z + 0.12), {"DEF-shin." + s_: 1.0}),
                     (0.12, low_w)])
        blend_column(y, rings)
    # arms blended column (along y) is omitted; legs are the gait stretch baseline.
    me = bpy.data.meshes.new("gait_body")
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new("gait_body", me)
    bpy.context.collection.objects.link(ob)
    all_groups = sorted({k for wd in weights for k in wd})
    groups = {vname: ob.vertex_groups.new(name=vname) for vname in all_groups}
    for i, wd in enumerate(weights):
        for bn, wv in wd.items():
            groups[bn].add([i], wv, "REPLACE")
    ob.parent = rig
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = rig

    for o in bpy.context.scene.objects:
        o.select_set(True)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=out_path, export_format="GLB", use_selection=True,
                              export_animations=False, export_apply=False)
    print("GAIT_FIXTURE verts=%d faces=%d bones=%d knee_z=%.2f profile=%s facing=%s fault=%s out=%s" %
          (len(verts), len(faces), len(ad.bones), knee_z, leg_profile, facing,
           fault or "none", out_path))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--fault", choices=("", "stretch", "slide", "reverse_knee"), default="",
                    help="仅负控测试：stretch=膝部硬切权重；slide=脚骨偏离踝关节；"
                         "reverse_knee=小腿骨 head 后偏 50mm（骨长/权重不变）")
    ap.add_argument("--leg-profile", choices=("equal", "short_thigh"), default="equal",
                    help="体型变体：short_thigh 缩短大腿/加长小腿（总腿长不变）")
    ap.add_argument("--facing", choices=("pos_x", "neg_x"), default="pos_x",
                    help="朝向变体：neg_x 整角色面向 -X（验证前向/pole 与反关节拒判）")
    ap.add_argument("--reverse-knee-mm", type=float, default=50.0,
                    help="reverse_knee 负控的后偏量（默认 50mm；阈值边界用 4/6mm）")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    build(args.out, args.fault, args.leg_profile, args.facing, args.reverse_knee_mm)
