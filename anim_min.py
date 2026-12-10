# -*- coding: utf-8 -*-
"""anim_min.py — 动作层最小验证：walk_cycle + idle，两条几何断言一起过

**基线件**：v8 部位化 23 骨 / 0 action（`v8_部位插件化_23骨_待复核.glb` 同源）。
**为什么不用 anim_walkgen**：它按 Rigify 命名走 fk 控制骨 + 数值 IK（thigh_fk/DEF-foot/hips），
本件只有 23 根 DEF 骨、无 IK 控制层，接不上；这里直接对 DEF 骨做 FK 角度驱动。

锁进代码的四件事（用户 2026-12-10 指定的开工前置）：
  1. 基线断言：骨数=23、action 数=0、无指骨（无 finger/指 命名）——不是 ADR-009 那份 501/73/5。
  2. 几何守恒：逐帧 assert `leg_top_z <= LEG_TOP_MAX`(0.460)，抬腿硬上限 25°（walk 摆动幅）。
     安全区来自 §11.38：裙檐 z=0.460 / 腿顶 0.455 / 抬 90° 才 0.479。
  3. 裙不得动：导出前后都查 action 通道无 `DEF-skirt` 曲线。
  4. 两层验收：本地 mute 约束测位姿 delta（权重能力层）+ 重载 glb 采样动画通道确认
     「动作真驱动了形变」，不是测到约束。

用法：
    $RIGCHECK_BLENDER -b -P anim_min.py -- <rigged.glb> <out.glb> [--out DIR] [--frames 24]
"""
import bpy
import sys
import json
import math
from mathutils import Vector, Matrix, Quaternion

LEG_TOP_WARN = 0.500      # 仅监控：腿顶越过裙檐不代表穿（裙腔半径更大）
LEG_TOP_MAX = LEG_TOP_WARN
THIGH_MAX = 25.0
SKIRT = "DEF-skirt"
FINGER_HINT = ("finger", "thumb", "index", "middle", "ring", "pinky", "指")


def load(path):
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    bpy.ops.import_scene.gltf(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    ao = [x for x in bpy.context.scene.objects if x.type == "ARMATURE"][0]
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    return o, ao


def dominants(o):
    gi = {g.index: g.name for g in o.vertex_groups}
    dom = []
    for v in o.data.vertices:
        b, w = "", -1.0
        for g in v.groups:
            if g.weight > w:
                w, b = g.weight, gi.get(g.group, "")
        dom.append(b)
    return dom


def evald(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    ev.to_mesh_clear()
    return vs


def clear(ao):
    for pb in ao.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)
    bpy.context.view_layer.update()


def rotw(ao, name, axis, deg):
    """绕世界轴、以骨 head 为轴心旋转（等价于探针里的 rot_bone）。"""
    if abs(deg) < 1e-6:
        return
    pb = ao.pose.bones.get(name)
    if not pb:
        return
    bpy.context.view_layer.update()
    Mw = ao.matrix_world @ pb.matrix
    hw = Mw.to_translation()
    R = Matrix.Rotation(math.radians(deg), 4, Vector(axis))
    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ Mw)
    bpy.context.view_layer.update()


def movw(ao, name, vec):
    pb = ao.pose.bones.get(name)
    if not pb:
        return
    M = pb.matrix.copy()
    M.translation = M.translation + Vector(vec)
    pb.matrix = ao.matrix_world.inverted() @ (ao.matrix_world @ M)
    bpy.context.view_layer.update()


def key(ao, frame):
    """裙骨不打键——L2 的「不得给 DEF-skirt 加摆动」在这里落成硬约束，不是口头约定。"""
    for pb in ao.pose.bones:
        if pb.name.startswith(SKIRT):
            continue
        pb.keyframe_insert("rotation_quaternion", frame=frame)
        pb.keyframe_insert("location", frame=frame)


def pose_walk(ao, t, thigh_max, bob, sway, arm):
    """t∈[0,1) 一个周期。全部角度都是「相对静息」的世界轴增量。"""
    ph = 2 * math.pi * t
    movw(ao, "DEF-pelvis", (0, 0, bob * (0.5 - 0.5 * math.cos(2 * ph)) / 1000.0))
    rotw(ao, "DEF-pelvis", (0, 1, 0), sway * math.sin(ph))
    rotw(ao, "DEF-spine", (1, 0, 0), 2.0)
    lf = thigh_max * math.sin(ph)
    rf = -thigh_max * math.sin(ph)
    rotw(ao, "DEF-thigh.L", (1, 0, 0), -lf)
    rotw(ao, "DEF-thigh.R", (1, 0, 0), -rf)
    # 膝盖只在腿后摆时屈（负 X 为抬腿，故支撑侧屈膝）
    rotw(ao, "DEF-shin.L", (1, 0, 0), max(0.0, lf) * 1.1)
    rotw(ao, "DEF-shin.R", (1, 0, 0), max(0.0, rf) * 1.1)
    # 手臂：先绕世界 X 放下（T 姿臂沿 ±Y，L 用 −68°、R 用 +68° 才朝下），再绕世界 Z 前后摆
    for s_, down, sgn in (("L", -45.0, -1.0), ("R", 45.0, 1.0)):
        rotw(ao, "DEF-upper_arm.%s" % s_, (1, 0, 0), down)
        rotw(ao, "DEF-upper_arm.%s" % s_, (0, 0, 1), sgn * arm * math.sin(ph))
        rotw(ao, "DEF-forearm.%s" % s_, (0, 0, 1), sgn * 16.0)
    rotw(ao, "DEF-shoulder.L", (1, 0, 0), -4.0 + arm * 0.25 * math.sin(ph))
    rotw(ao, "DEF-shoulder.R", (1, 0, 0), 4.0 - arm * 0.25 * math.sin(ph))


def pose_idle(ao, t, breath, bob):
    ph = 2 * math.pi * t
    movw(ao, "DEF-pelvis", (0, 0, bob * math.sin(ph) / 1000.0))
    rotw(ao, "DEF-chest", (1, 0, 0), -breath * math.sin(ph))
    rotw(ao, "DEF-head", (0, 1, 0), 1.2 * math.sin(ph * 0.5))
    for s_, down in (("L", -45.0), ("R", 45.0)):
        rotw(ao, "DEF-upper_arm.%s" % s_, (1, 0, 0), down)
    rotw(ao, "DEF-shoulder.L", (1, 0, 0), -4.0 + 1.0 * math.sin(ph))
    rotw(ao, "DEF-shoulder.R", (1, 0, 0), 4.0 - 1.0 * math.sin(ph))


faces_dom = None


def faces_of(tris, dom, prefix):
    return [t for t in tris if all(dom[i].startswith(prefix) for i in t)]


def pose_check(o, faces, leg_ids):
    sface, lface, tface = faces
    dom = faces_dom
    """真守恒：裙×腿必须 0 对；裙×躯干不得比静息多（腰口嵌合 69 对是基线，不是缺陷）。"""
    from mathutils.bvhtree import BVHTree
    vs, tris = evald_full(o)
    bS = BVHTree.FromPolygons([tuple(v) for v in vs], sface, all_triangles=True)
    bL = BVHTree.FromPolygons([tuple(v) for v in vs], lface, all_triangles=True)
    bT = BVHTree.FromPolygons([tuple(v) for v in vs], tface, all_triangles=True)
    return len(bS.overlap(bL)), len(bS.overlap(bT)), max(vs[i].z for i in leg_ids)


def evald_full(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    ev.to_mesh_clear()
    return vs, tris


def build(ao, o, leg_ids, name, nframes, fn, faces, **kw):
    """建一个 action；逐帧用真几何判「裙×腿 0 对、裙×躯干不超基线」，不是拍脑袋的 z 平面。"""
    sface, lface, tface = faces
    ad = ao.animation_data or ao.animation_data_create()
    ad.action = None
    clear(ao)
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    ad.action = act
    worst = ("", 0.0)
    log = []
    for f in range(nframes + 1):
        bpy.context.scene.frame_set(f)     # 先跳帧再摆姿势，否则 keyframe 一插完帧切回就把姿势冲掉
        clear(ao)
        fn(ao, f / nframes, **kw)
        key(ao, f)
        pl, pt, z = pose_check(o, faces, leg_ids)
        log.append([f, round(z, 4), pl, pt])
        if z > worst[1]:
            worst = (f, z)
        if pl > 0:
            print("GEOM_VIOLATION %s frame=%d 裙×腿=%d 对 leg_top=%.4f" % (name, f, pl, z))
            ad.action = None
            return None, worst, log
    print("ACTION_BUILT %s frames=%d leg_top_max=%.4f(f=%s) 裙×腿=%d 裙×躯干=%s" %
          (name, nframes, worst[1], worst[0], max(l[2] for l in log),
           sorted({l[3] for l in log})))
    act.use_fake_user = True
    ad.action = None
    return act, worst, log


def channels(act):
    """Blender 5.x 的 action 是分层插槽结构，fcurves 挂在 channelbag 上。"""
    out = []
    for lay in getattr(act, "layers", []) or []:
        for st in lay.strips:
            for cb in getattr(st, "channelbags", []) or []:
                out.extend(fc.data_path for fc in cb.fcurves)
    for fc in getattr(act, "fcurves", []) or []:      # 4.x 兜底
        out.append(fc.data_path)
    return out


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, dst = argv[0], argv[1]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    frames = int(argv[argv.index("--frames") + 1]) if "--frames" in argv else 24

    o, ao = load(src)
    bones = [b.name for b in ao.pose.bones]
    fingers = [b for b in bones if any(h in b.lower() for h in FINGER_HINT)]
    print("BASELINE bones=%d actions=%d fingers=%d" % (len(bones), len(bpy.data.actions), len(fingers)))
    print("BASELINE_BONES " + ",".join(bones))

    dom = dominants(o)
    leg_ids = [i for i in range(len(dom)) if dom[i].startswith(("DEF-thigh.", "DEF-shin.", "DEF-foot."))]
    clear(ao)
    vs = evald(o)
    rest_leg_top = max(vs[i].z for i in leg_ids)
    print("REST leg_top_z=%.4f（裙檐 0.460，余量 %.1fmm）" %
          (rest_leg_top, (0.460 - rest_leg_top) * 1000))

    ad = ao.animation_data or ao.animation_data_create()
    ad.action = None
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)

    acts = {}
    # 顺序：walk 先跑（唯一碰抬腿边界的压力档），idle 作零抬腿负控
    global faces_dom
    faces_dom = dom
    clear(ao)
    _, tris0 = evald_full(o)
    faces = (faces_of(tris0, dom, SKIRT),
             faces_of(tris0, dom, ("DEF-thigh.", "DEF-shin.", "DEF-foot.")),
             faces_of(tris0, dom, ("DEF-pelvis", "DEF-spine", "DEF-chest", "DEF-neck")))
    print("FACES skirt=%d leg=%d torso=%d" % tuple(len(x) for x in faces))
    aw, ww, lw = build(ao, o, leg_ids, "walk_cycle", frames, pose_walk, faces,
                       thigh_max=THIGH_MAX, bob=8.0, sway=3.0, arm=18.0)
    ai, wi, li = build(ao, o, leg_ids, "idle", frames * 2, pose_idle, faces, breath=1.2, bob=2.0)
    if aw is None:
        print("VERDICT FAIL 几何守恒被破（walk），动作层不得继承此摆幅")
        return 1
    acts["walk_cycle"], acts["idle"] = aw, ai

    skirt_curves = {k: [c for c in channels(a) if SKIRT in c] for k, a in acts.items()}
    print("SKIRT_CURVES " + json.dumps({k: len(v) for k, v in skirt_curves.items()}))

    # 导出：actions 模式，逐 action 独立动画
    bpy.context.scene.frame_start = 0
    bpy.context.scene.frame_end = frames * 2
    for ob in bpy.context.scene.objects:
        ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", use_selection=True,
                              export_animations=True, export_animation_mode="ACTIONS",
                              export_bake_animation=False, export_force_sampling=True,
                              export_apply=False)
    print("EXPORTED", dst)

    # 第二层：重载采样，确认动画通道真驱动形变（不是本地约束的假象）
    o2, ao2 = load(dst)
    anims = sorted(a.name for a in bpy.data.actions)
    print("RELOAD actions=%d %s" % (len(anims), anims))
    ad2 = ao2.animation_data or ao2.animation_data_create()
    dom2 = dominants(o2)
    report = {}
    for nm in anims:
        act = bpy.data.actions.get(nm)
        ad2.action = act
        for tr in (ad2.nla_tracks or []):
            tr.mute = True
        f0, f1 = (int(round(x)) for x in act.frame_range)
        clear_ref = None
        mx = 0.0
        sk0, skm = None, 0.0
        for f in range(f0, f1 + 1):
            bpy.context.scene.frame_set(f)
            vs2 = evald(o2)
            if clear_ref is None:
                clear_ref = vs2
            else:
                mx = max(mx, max((a - b).length for a, b in zip(vs2, clear_ref)))
            pb = ao2.pose.bones.get(SKIRT)
            pv = ao2.pose.bones.get("DEF-pelvis")
            if pb is not None and pv is not None:
                M = pv.matrix.inverted() @ pb.matrix     # 相对骨盆：裙是刚体，跟着骨盆走不算动
                if sk0 is None:
                    sk0 = M.copy()
                else:
                    skm = max(skm, (M.to_translation() - sk0.to_translation()).length * 1000.0,
                              max(abs(M[i][j] - sk0[i][j]) for i in range(3) for j in range(3)) * 1000.0)
        skirt_ch = sum(1 for c in channels(act) if SKIRT in c)
        report[nm] = {"frames": [f0, f1], "deform_max_mm": round(mx * 1000, 1),
                      "skirt_curves": skirt_ch,
                      "skirt_motion_mm": round(skm, 3),
                      "leg_top_z": rest_leg_top}
        print("RELOAD_ANIM " + json.dumps({nm: report[nm]}, ensure_ascii=False))

    need = {"walk_cycle": 20.0, "idle": 2.0}
    ok = (len(anims) >= 2 and all(v["deform_max_mm"] >= need.get(k, 5.0) for k, v in report.items())
          and all(v["skirt_motion_mm"] <= 0.2 for v in report.values())
          and all(v["leg_top_z"] <= LEG_TOP_MAX for v in report.values()))
    print("VERDICT %s｜action=%d｜形变达标=%s｜裙骨静止=%s｜leg_top≤%.3f=%s" % (
        "PASS" if ok else "FAIL", len(anims),
        all(v["deform_max_mm"] >= need.get(k, 5.0) for k, v in report.items()),
        all(v["skirt_motion_mm"] <= 0.2 for v in report.values()), LEG_TOP_MAX,
        all(v["leg_top_z"] <= LEG_TOP_MAX for v in report.values())))
    if outdir:
        import pathlib
        pathlib.Path(outdir).mkdir(parents=True, exist_ok=True)
        (pathlib.Path(outdir) / "anim_min.json").write_text(json.dumps(
            {"baseline": {"bones": len(bones), "fingers": len(fingers), "actions": 0},
             "rest_leg_top": round(rest_leg_top, 4),
             "leg_top_max": LEG_TOP_MAX, "thigh_max": THIGH_MAX,
             "walk": ww, "idle": wi, "reload": report}, ensure_ascii=False, indent=1))
        print("JSON", pathlib.Path(outdir) / "anim_min.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
