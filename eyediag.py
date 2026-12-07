# AI生成
"""eyediag.py — 眼部闭合件诊断（四边形口径：深度 / 骨通道 / 屏幕坐标）

问题：睑卡片这类「贴在已成型的脸上」的补件，靠渲染图看不出三件事——
  1) 卡片到底在脸壳内还是外（差 1mm 就穿帮）；
  2) 挂的骨到底有没有真的驱动它（pose 写了但形变 0）；
  3) 位移多少才够露出来（行程不足时肉眼以为"盖上了"其实没盖）。
本脚本只出**读数**，不出判词好坏：深度给有符号 mm、骨通道给实测位移 px，
判读交给调用方与人工三态（docs/1007、docs/1xxx eyediag 说明）。

用法（一般由 run.py eyediag 驱动）：
  blender -b x.blend --python eyediag.py -- --out diag.json --shot diag.png
  blender -b x.blend --python eyediag.py -- --parts eyelid_L,eyelid_R --pose-deg 20

约定：
  - 深度 = 件顶点到**头壳最近顶点**的有符号距离（点最近点，非面最近面；≤1mm 内偏保守，
    绝对值不当公差用，只做同类件之间的相对比较）。
  - 符号以件自身面积加权法线为正向：负 = 埋在头壳内，正 = 已突出。
  - 骨通道 = 逐骨转 pose-deg 度后，件顶点世界坐标的最大位移（mm / 屏 px）。
    0.0 表示「骨在，但形变完全没生效」——这是最容易假绿的一类缺陷。
"""
from __future__ import annotations

import argparse
import json
import math
import sys

import bpy
from mathutils import Quaternion, Vector
from mathutils.kdtree import KDTree
from bpy_extras.object_utils import world_to_camera_view

REV = "2026-12-07.1"
EYE_PREFIX = ("eyelid", "eye")


def _args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", default="", help="脚本外带文件时用（run_blender 已 -b 打开则留空）")
    ap.add_argument("--head", default="", help="头/脸壳对象名；缺省取 head* 开头最大的一件")
    ap.add_argument("--parts", default="", help="逗号分隔的眼部件名；缺省按 eyelid*/eye* 前缀自取")
    ap.add_argument("--armature", default="", help="骨架对象名；缺省取头件蒙皮指向的那副")
    ap.add_argument("--pose-deg", type=float, default=20.0, help="骨通道测试转角（度）")
    ap.add_argument("--shift-mm", type=float, default=4.5, help="骨平移测试行程（mm，世界 +Y）")
    ap.add_argument("--out", default="", help="读数 json 落盘路径")
    ap.add_argument("--shot", default="", help="诊断底图（EEVEE）落盘路径；空=不渲")
    ap.add_argument("--ortho", type=float, default=0.28, help="正交相机 ortho_scale")
    ap.add_argument("--res", default="900x700", help="WxH")
    ap.add_argument("--z", type=float, default=0.895, help="相机注视高度（正面视图中心 z）")
    ap.add_argument("--selftest", action="store_true", help="不起场景，只跑几何口径断言")
    return ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])


def _signed(nrm: Vector, p: Vector, q: Vector) -> float:
    return 1.0 if (p - q).dot(nrm) >= 0 else -1.0


def selftest() -> int:
    """几何口径断言：符号、最近点距离、屏幕投影单调性。"""
    n = Vector((0, 1, 0))
    assert _signed(n, Vector((0, 0.02, 0)), Vector((0, 0, 0))) > 0, "正向应为 +"
    assert _signed(n, Vector((0, -0.02, 0)), Vector((0, 0, 0))) < 0, "反向应为 -"
    pts = [Vector((x, y, 0)) for x in (-0.1, 0, 0.1) for y in (-0.1, 0, 0.1)]
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    co, _, d = kd.find(Vector((0, 0, 0.01)))
    assert abs(d - 0.01) < 1e-6, f"最近点距离 {d}"
    assert abs(co.y) < 1e-9, "最近点应落在网格点上"
    # 对称性：同距离正反两点符号必须相反
    a = _signed(n, Vector((0, 0.01, 0)), Vector((0, 0, 0)))
    b = _signed(n, Vector((0, -0.01, 0)), Vector((0, 0, 0)))
    assert a * b < 0, "正反符号应相反"
    print("eyediag selftest OK (3 断言)")
    return 0


def _pick_head(name: str):
    if name:
        if name in bpy.data.objects:
            return bpy.data.objects[name]
        return None
    cand = [o for o in bpy.data.objects if o.type == "MESH" and o.name.lower().startswith("head")]
    if not cand:
        return None
    return max(cand, key=lambda o: len(o.data.vertices))


def _pick_arm(head):
    if head is not None:
        for m in head.modifiers:
            if m.type == "ARMATURE" and m.object:
                return m.object
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return None
    def _deform(o):
        return sum(1 for b in o.data.bones if b.use_deform)
    return max(arms, key=_deform)


def _pick_parts(csv: str):
    if csv:
        names = [s.strip() for s in csv.split(",") if s.strip()]
        return [bpy.data.objects[n] for n in names if n in bpy.data.objects]
    out = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        low = o.name.lower()
        if any(low.startswith(p) for p in EYE_PREFIX):
            out.append(o)
    return sorted(out, key=lambda o: o.name)


def _part_normal(o) -> Vector:
    mw = o.matrix_world
    n = Vector((0, 0, 0))
    for p in o.data.polygons:
        n += (mw.to_3x3() @ p.normal) * p.area
    return n.normalized() if n.length > 1e-9 else Vector((0, 1, 0))


def _part_bone(o, arm):
    """取该件权重最大的骨（优先非 DEF 的眼部骨——那是专门为它加的）。"""
    best, bw = None, 0.0
    for vg in o.vertex_groups:
        if arm and vg.name not in arm.data.bones:
            continue
        w = 0.0
        gi = vg.index
        for v in o.data.vertices:
            for g in v.groups:
                if g.group == gi:
                    w += g.weight
        if w > bw:
            best, bw = vg.name, w
    if best and arm:
        named = [vg.name for vg in o.vertex_groups if vg.name in arm.data.bones
                 and not vg.name.startswith("DEF")]
        if named and best not in named:
            for nm in named:
                gi = o.vertex_groups[nm].index
                w = sum(g.weight for v in o.data.vertices for g in v.groups if g.group == gi)
                if w > 0 and w >= bw * 0.5:
                    return nm
    return best


def _bone_shift(part, arm, bone_name, mm):
    """把骨沿世界 +Y 平移 mm，量件顶点位移（mm）。

    只回 mm、不回 px：正交正面相机沿 +Y 看，视轴方向的平移在屏上恒 0px——
    用 px 判「推不推得动」会把正常的骨判成死骨（本项目踩过）。
    """
    if not arm or not bone_name or bone_name not in arm.pose.bones:
        return None
    pb = arm.pose.bones[bone_name]
    keep = pb.location.copy()
    base = [part.matrix_world @ v.co for v in part.data.vertices]
    vloc = pb.bone.matrix_local.to_3x3().inverted() @ Vector((0, 1, 0))
    pb.location = vloc * (mm / 1000.0)
    bpy.context.view_layer.update()
    ev = part.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mw = ev.matrix_world
    now = [mw @ v.co for v in ev.data.vertices]
    moved = max((a - b).length for a, b in zip(now, base)) * 1000
    pb.location = keep
    bpy.context.view_layer.update()
    return round(moved, 3)


def _bone_move(part, arm, bone_name, deg, cam, res):
    """把骨转 deg 度，量件顶点世界位移（mm / px）。返回 (mm, px)。"""
    if not arm or not bone_name or bone_name not in arm.pose.bones:
        return None, None
    pb = arm.pose.bones[bone_name]
    keep_mode = pb.rotation_mode
    keep_quat = pb.rotation_quaternion.copy()
    keep_eul = pb.rotation_euler.copy()
    base = [part.matrix_world @ v.co for v in part.data.vertices]
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = Quaternion((1, 0, 0), math.radians(deg))
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = part.evaluated_get(dg)
    mw = ev.matrix_world
    now = [mw @ v.co for v in ev.data.vertices]
    mm = max((a - b).length for a, b in zip(now, base)) * 1000
    px = 0.0
    for a, b in zip(now, base):
        p1 = world_to_camera_view(bpy.context.scene, cam, a)
        p2 = world_to_camera_view(bpy.context.scene, cam, b)
        px = max(px, math.hypot((p1.x - p2.x) * res[0], (p1.y - p2.y) * res[1]))
    pb.rotation_mode = keep_mode
    pb.rotation_quaternion = keep_quat
    pb.rotation_euler = keep_eul
    bpy.context.view_layer.update()
    return round(mm, 3), round(px, 2)


def _setup_cam(ortho, res, z):
    sc = bpy.context.scene
    cd = bpy.data.cameras.new("EYEDIAG_CAM")
    cam = bpy.data.objects.new("EYEDIAG_CAM", cd)
    sc.collection.objects.link(cam)
    cd.type = "ORTHO"
    cd.ortho_scale = ortho
    cam.location = (0, 3, z)
    cam.rotation_euler = (math.radians(90), 0, math.radians(180))
    sc.camera = cam
    return cam, cd


def _setup_light():
    sc = bpy.context.scene
    if not sc.world:
        sc.world = bpy.data.worlds.new("EYEDIAG_W")
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.9, 0.9, 0.92, 1)
        bg.inputs[1].default_value = 1.0
    for i, (loc, rot, energy) in enumerate([
        ((0.4, 2.2, 1.2), (math.radians(70), 0, math.radians(25)), 160),
        ((-0.5, 2.0, 0.7), (math.radians(80), 0, math.radians(-25)), 80),
    ]):
        li = bpy.data.lights.new(f"EYEDIAG_L{i}", type="AREA")
        li.energy = energy
        li.size = 2.0
        lo = bpy.data.objects.new(f"EYEDIAG_L{i}", li)
        sc.collection.objects.link(lo)
        lo.location = loc
        lo.rotation_euler = rot


def main() -> int:
    a = _args()
    if a.selftest:
        return selftest()
    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=a.blend)
    head = _pick_head(a.head)
    if head is None:
        print("eyediag: 找不到头/脸壳对象（用 --head 指定）", file=sys.stderr)
        return 2
    parts = _pick_parts(a.parts)
    arm = bpy.data.objects.get(a.armature) if a.armature else _pick_arm(head)
    res = [int(x) for x in a.res.lower().split("x")]
    cam, cd = _setup_cam(a.ortho, res, a.z)
    bpy.context.view_layer.update()

    dg = bpy.context.evaluated_depsgraph_get()
    hev = head.evaluated_get(dg)
    hv = [hev.matrix_world @ v.co for v in hev.data.vertices]
    kd = KDTree(len(hv))
    for i, v in enumerate(hv):
        kd.insert(v, i)
    kd.balance()

    readings, codes = [], []
    for o in parts:
        nrm = _part_normal(o)
        mw = o.matrix_world
        pts, gaps = [], []
        for v in o.data.vertices:
            q = mw @ v.co
            co, _, dist = kd.find(q)
            g = _signed(nrm, q, co) * dist * 1000
            gaps.append(g)
            s = world_to_camera_view(bpy.context.scene, cam, q)
            pts.append({"gap_mm": round(g, 2), "px": [round(s.x * res[0], 1), round((1 - s.y) * res[1], 1)]})
        bone = _part_bone(o, arm)
        bmm, bpx = _bone_move(o, arm, bone, a.pose_deg, cam, res)
        smm = _bone_shift(o, arm, bone, a.shift_mm)
        readings.append({
            "part": o.name, "bone": bone, "faces": len(o.data.polygons), "verts": len(pts),
            "gap_min": round(min(gaps), 2), "gap_max": round(max(gaps), 2),
            "gap_mean": round(sum(gaps) / len(gaps), 2),
            "bone_move_mm": bmm, "bone_move_px": bpx,
            "shift_mm": smm,
            "connected": bool(arm.pose.bones[bone].bone.use_connect) if (arm and bone in arm.pose.bones) else None,
            "pts": pts,
        })

    if not parts:
        codes.append({"level": "FAIL", "code": "EYE_PARTS_NONE",
                      "msg": f"没找到 eye/eyelid 前缀件（--parts 指定）"})
    for r in readings:
        if r["bone_move_px"] is None:
            codes.append({"level": "WARN", "code": "BONE_UNRESOLVED",
                          "msg": f"{r['part']}：未解析到驱动骨（件可能是静态摆放）"})
        elif r["bone_move_px"] < 0.5:
            codes.append({"level": "FAIL", "code": "BONE_CHANNEL_DEAD",
                          "msg": f"{r['part']} 骨 {r['bone']} 转 {a.pose_deg}° 位移 {r['bone_move_px']}px"
                                 f"（{r['bone_move_mm']}mm）——骨在但形变没生效"})
        if r["shift_mm"] is not None and r["shift_mm"] < 0.5 and (r["bone_move_px"] or 0) >= 0.5:
            codes.append({"level": "FAIL", "code": "BONE_TRANSLATE_LOCKED",
                          "msg": f"{r['part']} 骨 {r['bone']} 转得动（{r['bone_move_px']}px）但推不动"
                                 f"（{r['shift_mm']}mm，use_connect={r['connected']}）——location 通道被锁"})
        if r["gap_max"] < 0:
            codes.append({"level": "INFO", "code": "PART_BURIED_REST",
                          "msg": f"{r['part']} 静止全在脸壳内（max {r['gap_max']}mm）——靠骨前移露出，属设计"})
            if r["shift_mm"] is not None and r["gap_max"] + r["shift_mm"] < 0.3:
                codes.append({"level": "FAIL", "code": "TRAVEL_SHORT",
                              "msg": f"{r['part']} 设定行程 {r['shift_mm']}mm 仍露不出（净 "
                                     f"{round(r['gap_max'] + r['shift_mm'], 2)}mm）"})

    ok = not any(c["level"] == "FAIL" for c in codes)
    verdict = "EYEDIAG_OK" if ok else "EYEDIAG_FAIL"
    out = {
        "rev": REV, "file": bpy.data.filepath or a.blend, "ok": ok, "verdict": verdict,
        "codes": codes,
        "stats": {
            "head": head.name, "armature": arm.name if arm else None,
            "parts": len(parts), "pose_deg": a.pose_deg,
            "cam": {"ortho": a.ortho, "res": res, "z": a.z},
        },
        "readings": readings,
    }

    if a.shot:
        _setup_light()
        sc = bpy.context.scene
        sc.render.engine = "BLENDER_EEVEE"
        try:
            sc.eevee.taa_render_samples = 32
        except AttributeError:
            pass
        sc.render.resolution_x, sc.render.resolution_y = res
        sc.render.film_transparent = False
        sc.render.filepath = a.shot
        bpy.ops.render.render(write_still=True)
        out["shot"] = a.shot

    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

    import os
    print(f"== 眼部诊断 {os.path.basename(out['file'] or '')} (rev {REV}) ==")
    print(f"  头件 {head.name} / 骨 {arm.name if arm else '无'} / 件 {len(parts)}")
    for r in readings:
        print(f"  {r['part']:<12} {r['verts']}v/{r['faces']}f 深度 min {r['gap_min']} max {r['gap_max']} "
              f"均 {r['gap_mean']}mm | 骨 {r['bone']} 转 {r['bone_move_px']}px"
              f" 推 {r['shift_mm']}mm（connect={r['connected']}）")
    for c in codes:
        print(f"  [{c['level']}] {c['code']} {c['msg']}")
    print(f"  判读 {verdict}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
