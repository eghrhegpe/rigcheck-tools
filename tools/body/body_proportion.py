# -*- coding: utf-8 -*-
"""body_proportion.py — 体型比例标尺（头宽 / 肩宽 / 臂段 / 骨关节位置）

**为什么有它**：2026-12-10 排查「抬臂像只有半截在动」，根因是骨布局把肩关节放在
|y|=155mm（臂长 0.37），折合 1.96 头宽——真肩在身体轮廓内 105mm 处。当时这三个数
（头宽、身体肩宽、骨关节位置）是临时脚本量的，量完就散，谁都不复算。

本工具把口径固定成一处，输出全部以 **头宽(颅骨带) = 1.00** 为单位，便于跨版本/
跨角色比较，也便于判断「是不是被配件带大了一圈」（耳罩/发量会把最宽处抬高，
所以头宽同时给「全宽」与「颅骨带」两个口径）。

用法（统一入口 `run.py` 亦可）：
    $RIGCHECK_BLENDER -b -P body_proportion.py -- <model.obj|glb> [--out DIR] [--render]
    输出：JSON 到 stdout（BODY_PROP {..}），--render 时另出 head_front/top/side + arm_landmark

读数含义：
  head_all     含发/耳罩的最宽处（z 扫描的 Y 峰值）
  head_skull   z 0.92–0.96 颅骨带均宽（发量与耳罩在这带变薄）
  shoulder_body z 0.60–0.72 上胸宽（躯干轮廓，不含袖）
  shoulder_line |y|>0.084（袖壳起点）到躯干的整体肩线宽
  joint_*_hw   骨关节跨距 / 头宽，判断「关节是否落在身体上」
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import sys
import json
import bmesh
from mathutils import Vector

# 口径常量（跨资产通用，不放比例表里猜）
BODY_BAND = (0.60, 0.72)       # 上胸带：躯干轮廓
SKULL_BAND = (0.92, 0.96)      # 颅骨带：发薄、无耳罩
ARM_ZBAND = (0.68, 0.86)       # 臂带：z 范围
SLEEVE_START = 0.084           # 袖壳起点 |y|（v8 实测 0.085）


def _load(path):
    for o in list(bpy.data.objects):
        if o.type == "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    if path.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        bpy.ops.wm.obj_import(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return o


def _verts(o):
    return [o.matrix_world @ v.co for v in o.data.vertices]


def measure(o):
    vs = _verts(o)
    zs = [v.z for v in vs]
    H = max(zs) - min(zs)
    z0 = min(zs)
    out = {"H": round(H, 4), "n": len(vs)}

    def yw(zlo, zhi):
        s = [v for v in vs if zlo < v.z < zhi]
        return (max(v.y for v in s) - min(v.y for v in s)) if s else 0.0

    # 头宽：z 扫描取峰值；颅骨带取均值
    peak, peak_z = 0.0, 0.0
    for i in range(0, 20):
        a = z0 + H - 0.16 + i * 0.008
        w = yw(a, a + 0.01)
        if w > peak:
            peak, peak_z = w, a
    out["head_all"] = round(peak * 1000, 1)
    out["head_all_z"] = round(peak_z - z0, 3)
    s = [v for v in vs if z0 + SKULL_BAND[0] * H < v.z < z0 + SKULL_BAND[1] * H]
    out["head_skull"] = round((max(v.y for v in s) - min(v.y for v in s)) * 1000, 1) if s else 0.0
    hw = out["head_skull"] / 1000.0 or (peak or 1.0)

    # 身体肩宽 / 肩线
    out["shoulder_body"] = round(yw(z0 + BODY_BAND[0] * H, z0 + BODY_BAND[1] * H) * 1000, 1)
    # 袖壳起点：逐 1cm 切片 z 跨度，从躯干侧（|y|<0.06）的跨度跌到 60% 以下处
    def dz_at(lo):
        g = [v for v in vs if z0 + ARM_ZBAND[0] * H < v.z < z0 + ARM_ZBAND[1] * H and lo < abs(v.y) < lo + 0.01]
        return (max(v.z for v in g) - min(v.z for v in g)) if g else 0.0
    torso_dz = max(dz_at(k * 0.01) for k in range(0, 7))
    root = 0.0
    for k in range(6, 20):
        if dz_at(k * 0.01) < 0.6 * torso_dz:
            root = k * 0.01
            break
    out["arm_root"] = round(root * 1000, 1)

    # 臂切片（每 1cm），用于判袖口/肘/手
    slices = []
    for k in range(0, 45):
        lo = k * 0.01
        g = [v for v in vs if z0 + ARM_ZBAND[0] * H < v.z < z0 + ARM_ZBAND[1] * H and lo < abs(v.y) < lo + 0.01]
        if g:
            slices.append({"y": round(lo, 2), "n": len(g),
                           "dz": round((max(v.z for v in g) - min(v.z for v in g)) * 1000, 1),
                           "dx": round((max(v.x for v in g) - min(v.x for v in g)) * 1000, 1)})
    out["arm_slices"] = slices

    # 头宽归一化（两个口径都给，便于判断配件影响）
    for key in ("shoulder_body", "arm_root"):
        out[key + "_hw"] = round(out[key] / 1000.0 / hw, 2)
    out["head_all_hw"] = round(out["head_all"] / 1000.0 / hw, 2)
    return out


def joint_report(o, bones):
    """骨关节跨距 / 头宽（bones: [(name, head_y), ...]）"""
    m = measure(o)
    hw = m["head_skull"] / 1000.0 or 1.0
    rows = []
    for nm, y in bones:
        rows.append({"bone": nm, "y_mm": round(abs(y) * 1000, 1),
                     "span_mm": round(abs(y) * 2000, 1),
                     "hw": round(abs(y) * 2 / hw, 2)})
    return rows


def _render(o, outdir, extra=None):
    import math
    sc = bpy.context.scene
    for c in [x for x in sc.objects if x.type == "CAMERA"]:
        bpy.data.objects.remove(c, do_unlink=True)
    cd = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("C", cd)
    sc.collection.objects.link(cam)
    cd.type = "ORTHO"
    sc.camera = cam
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light, sh.color_type = "STUDIO", "SINGLE"
    sh.single_color = (0.72, 0.73, 0.76)
    sh.show_shadows, sh.show_cavity, sh.cavity_type = False, True, "BOTH"
    sc.world = bpy.data.worlds.new("W")
    sc.world.color = (0.96, 0.96, 0.97)
    sc.render.resolution_x = 700
    sc.render.resolution_y = 700
    for nm, (loc, rot, scale) in (extra or {}).items():
        cam.location = Vector(loc)
        cam.rotation_euler = rot
        cd.ortho_scale = scale
        sc.render.filepath = "%s/%s.png" % (outdir, nm)
        bpy.ops.render.render(write_still=True)
        print("R", nm)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    path = argv[0]
    outdir = None
    do_render = "--render" in argv
    if "--out" in argv:
        outdir = argv[argv.index("--out") + 1]
    o = _load(path)
    m = measure(o)
    print("BODY_PROP " + json.dumps(m, ensure_ascii=False))
    if do_render and outdir:
        import math
        H = m["H"]
        _render(o, outdir, {
            "head_front": ((2.4, 0, 0.905), (math.radians(90), 0, math.radians(90)), 0.26),
            "head_top": ((0, 0, 2.4), (0, 0, math.radians(90)), 0.26),
            "head_side": ((0, 2.4, 0.905), (math.radians(90), 0, math.radians(180)), 0.26),
        })


if __name__ == "__main__":
    main()
