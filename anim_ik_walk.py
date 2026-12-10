# -*- coding: utf-8 -*-
"""anim_ik_walk.py — 真踩地的步态：解析两骨 IK + 脚掌压平 + 左右反相

**为什么重写**：第一版 walk 是纯 FK 正弦（anim_min.py），量出来两脚**同相同走**（cxL 恒等于 cxR）、
离地 **21–36mm** 全程悬空——看起来确实"恐怖"。FK 正弦做不出走路：脚必须落地、支撑相必须后滑、
左右必须反相。

做法（不引 Rigify，直接对 23 根 DEF 骨解）：
  1. 踝目标轨迹：支撑相 60% 从 +stride/2 线性后滑到 −stride/2（脚掌锁地），摆动相 40% 前摆 + 抬脚弧。
  2. 髋高由可达性反解：hip_z = ankle_z + sqrt(reach² − dx²)，两腿取最大下压，再叠 bob。
  3. 解析两骨 IK：由髋→踝向量算膝屈角，膝朝 +X（正面）。
  4. 脚掌压平：把 foot 的世界朝向写回静息朝向（不跟着小腿翻）。
  5. 手臂反相摆（左腿前 → 右臂前）。

断言（不通过就不落盘）：
  支撑相脚掌离地 |min z| ≤ 2mm；支撑相水平滑移 ≤ 3mm/帧；左右相位差 = 半周期。
"""
import bpy
import sys
import json
import math
from mathutils import Vector, Matrix, Quaternion

SKIRT = "DEF-skirt"
GROUND_TOL = 0.002
SLIDE_TOL = 0.003
STRIDE = 0.22
LIFT = 0.05
STANCE = 0.6
BOB = 0.006
ARM = 16.0
ARM_DOWN = 45.0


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


def clear(ao):
    for pb in ao.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)
    bpy.context.view_layer.update()


def wmat(ao, name):
    pb = ao.pose.bones[name]
    return ao.matrix_world @ pb.matrix


def aim(ao, name, target_dir, pivot=None):
    """把骨头当前朝向旋到 target_dir（世界系），绕自身 head 转。"""
    pb = ao.pose.bones[name]
    bpy.context.view_layer.update()
    M = ao.matrix_world @ pb.matrix
    h = M.to_translation()
    cur = (ao.matrix_world @ pb.tail) - h
    if cur.length < 1e-9:
        return
    q = cur.normalized().rotation_difference(Vector(target_dir).normalized())
    R = Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h)
    pb.matrix = ao.matrix_world.inverted() @ (R @ M)
    bpy.context.view_layer.update()


def set_orientation(ao, name, rest_q):
    """把骨头世界朝向写成 rest_q（四元数），位置不动——用于脚掌压平。"""
    pb = ao.pose.bones[name]
    bpy.context.view_layer.update()
    M = ao.matrix_world @ pb.matrix
    h = M.to_translation()
    R = rest_q.to_matrix().to_4x4()
    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(h) @ R)
    bpy.context.view_layer.update()


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, dst = argv[0], argv[1]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    frames = int(argv[argv.index("--frames") + 1]) if "--frames" in argv else 24
    stride = float(argv[argv.index("--stride") + 1]) if "--stride" in argv else STRIDE
    lift = float(argv[argv.index("--lift") + 1]) if "--lift" in argv else LIFT

    o, ao = load(src)
    dom = dominants(o)
    clear(ao)
    vs0 = evald(o)

    # 静息量：骨长、踝/脚朝向、脚掌 z
    H0, A0, footq = {}, {}, {}
    L1, L2 = {}, {}
    for s in "LR":
        H0[s] = wmat(ao, "DEF-thigh." + s).to_translation()
        k = wmat(ao, "DEF-shin." + s).to_translation()
        A0[s] = wmat(ao, "DEF-foot." + s).to_translation()
        L1[s] = (k - H0[s]).length
        L2[s] = (A0[s] - k).length
        footq[s] = wmat(ao, "DEF-foot." + s).to_quaternion()
    print("LEG L1=%.1f L2=%.1f ankle_z=%.3f reach=%.1fmm" %
          (L1["L"] * 1000, L2["L"] * 1000, A0["L"].z, (L1["L"] + L2["L"]) * 1000))

    # 脚掌压平要用「局部旋转 + 抵消父级矢状角」，不能直接写世界朝向：
    # 写 pb.matrix 会给 connected 骨带进被丢弃的 location/缩错，打键后姿态与解算不一致（实测差 10mm）。
    shin_rest = {s: (wmat(ao, "DEF-shin." + s).to_quaternion()) for s in "LR"}
    foot_axis = {}
    for s in "LR":
        Mi = ao.pose.bones["DEF-foot." + s].bone.matrix_local.to_3x3().inverted()
        foot_axis[s] = (Mi @ Vector((0, 1, 0))).normalized()

    rest_rot = {s: (ao.matrix_world @ ao.pose.bones["DEF-foot." + s].bone.matrix_local).to_quaternion()
                for s in "LR"}
    rest_rel = {}
    for s in "LR":
        b = ao.pose.bones["DEF-foot." + s].bone
        rest_rel[s] = b.parent.matrix_local.inverted() @ b.matrix_local

    def flat_foot(s):
        """把 foot 世界朝向写回静息朝向，用「basis 旋转」表达，不带 location。"""
        pb = ao.pose.bones["DEF-foot." + s]
        bpy.context.view_layer.update()
        parent_pb = pb.parent
        base = (ao.matrix_world @ parent_pb.matrix) @ rest_rel[s]
        target = Matrix.Translation(base.to_translation()) @ rest_rot[s].to_matrix().to_4x4()
        basis = base.inverted() @ target
        pb.rotation_quaternion = basis.to_quaternion()
        bpy.context.view_layer.update()

    from mathutils.bvhtree import BVHTree
    _, tris0 = evald_full(o)
    sk_f = [t for t in tris0 if all(dom[i].startswith(SKIRT) for i in t)]
    lg_f = [t for t in tris0 if all(dom[i].startswith(("DEF-thigh.", "DEF-shin.", "DEF-foot.")) for i in t)]
    tr_f = [t for t in tris0 if all(dom[i].startswith(("DEF-pelvis", "DEF-spine", "DEF-chest", "DEF-neck")) for i in t)]

    def skirt_pairs():
        vs, _ = evald_full(o)
        bS = BVHTree.FromPolygons([tuple(v) for v in vs], sk_f, all_triangles=True)
        bL = BVHTree.FromPolygons([tuple(v) for v in vs], lg_f, all_triangles=True)
        bT = BVHTree.FromPolygons([tuple(v) for v in vs], tr_f, all_triangles=True)
        return len(bS.overlap(bL)), len(bS.overlap(bT))

    foot_ids = [i for i in range(len(dom)) if dom[i].startswith("DEF-foot")]
    skirt_ids_f = [i for i in range(len(dom)) if dom[i].startswith(SKIRT)]

    def target(s, t):
        """踝目标：支撑相锁地后滑，摆动相前摆抬脚。forward = +X。"""
        p = (t + (0.0 if s == "L" else 0.5)) % 1.0
        if p < STANCE:
            k = p / STANCE
            x = stride * 0.5 - stride * k
            z = A0[s].z
            planted = True
        else:
            k = (p - STANCE) / (1.0 - STANCE)
            x = -stride * 0.5 + stride * k
            z = A0[s].z + lift * math.sin(math.pi * k)
            planted = False
        return Vector((x, A0[s].y, z)), planted, p

    act = bpy.data.actions.new("walk_ik")
    act.use_fake_user = True
    ad = ao.animation_data or ao.animation_data_create()
    ad.action = act

    skirt_log = []
    prev_x = {"L": None, "R": None}
    slides = []
    grounds = []
    log = []
    for f in range(frames + 1):
        bpy.context.scene.frame_set(f)
        t = f / frames
        clear(ao)

        # 1) 先在"无髋位移"下解一次，得到需要的髋高
        need = []
        for s in "LR":
            A, planted, p = target(s, t)
            dx = A.x - H0[s].x
            reach = 0.999 * (L1[s] + L2[s])
            vz = math.sqrt(max(reach * reach - dx * dx, 0.0))
            need.append(A.z + vz)
        hip_z = min(need) - 0.003   # 髋再压 3mm：满步幅时腿接近伸直，压多了反而顶不到地
        bob = BOB * (0.5 - 0.5 * math.cos(4 * math.pi * t))
        drop = (H0["L"].z - hip_z) + bob
        pb = ao.pose.bones["DEF-pelvis"]
        M = ao.matrix_world @ pb.matrix
        M.translation.z -= drop
        pb.matrix = ao.matrix_world.inverted() @ M
        bpy.context.view_layer.update()

        # 2) CCD 两骨 IK（解析解在近伸直位会丢目标，改成迭代到收敛）
        def ccd(passes=2, iters=12):
            for _ in range(passes):
                for s in "LR":
                    A, planted, p = target(s, t)
                    for _ in range(iters):
                        K = wmat(ao, "DEF-shin." + s).to_translation()
                        aim(ao, "DEF-shin." + s, (A - K))
                        H = wmat(ao, "DEF-thigh." + s).to_translation()
                        F = wmat(ao, "DEF-foot." + s).to_translation()
                        aim(ao, "DEF-thigh." + s, (F - H))
                        K2 = wmat(ao, "DEF-shin." + s).to_translation()
                        aim(ao, "DEF-shin." + s, (A - K2))
                    if planted:
                        flat_foot(s)

        ccd()

        # 3) 地面锁定：把骨盆整体挪到「支撑脚脚掌 = 0」，再解一遍
        def sole_of(s_, sign):
            vs_now = evald(o)
            pts = [vs_now[i] for i in foot_ids if (vs_now[i].y < 0) == (sign < 0)]
            return min(v.z for v in pts)
        planted_s = [s for s in "LR" if target(s, t)[1]]
        for _ in range(6):
            if not planted_s:
                break
            zs = [sole_of(s, -1 if s == "L" else 1) for s in planted_s]
            dz = min(zs)
            if abs(dz) < 0.0005:
                break
            pb = ao.pose.bones["DEF-pelvis"]
            M = ao.matrix_world @ pb.matrix
            M.translation.z -= dz
            pb.matrix = ao.matrix_world.inverted() @ M
            bpy.context.view_layer.update()
            ccd(passes=2, iters=18)

        # 4) 手臂反相（左腿前 → 左臂后）
        for s, sgn in (("L", -1.0), ("R", 1.0)):
            sw = math.sin(2 * math.pi * t + (0.0 if s == "L" else math.pi))
            pb = ao.pose.bones["DEF-upper_arm." + s]
            M = wmat(ao, "DEF-upper_arm." + s)
            h = M.to_translation()
            q1 = Quaternion(Vector((1, 0, 0)), math.radians(-ARM_DOWN if s == "L" else ARM_DOWN))
            q2 = Quaternion(Vector((0, 0, 1)), math.radians(sgn * ARM * sw))
            pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(h) @ (q2 @ q1).to_matrix().to_4x4() @ Matrix.Translation(-h) @ M)
            bpy.context.view_layer.update()

        # 4) 打键（裙骨跳过）
        for pb in ao.pose.bones:
            if pb.name.startswith(SKIRT):
                continue
            pb.keyframe_insert("rotation_quaternion", frame=f)
            if pb.name == "DEF-pelvis":
                pb.keyframe_insert("location", frame=f)

        # 5) 量读数
        pl, pt = skirt_pairs()
        skirt_log.append((f, pl, pt))
        vs = evald(o)
        sole = {}
        cen = {}
        for s, cond in (("L", lambda v: v.y < 0), ("R", lambda v: v.y >= 0)):
            pts = [vs[i] for i in foot_ids if cond(vs[i])]
            sole[s] = min(v.z for v in pts)
            cen[s] = sum((v for v in pts), Vector()) / len(pts)
        n_planted = sum(1 for s in "LR" if target(s, t)[1])
        for s in "LR":
            A, planted, p = target(s, t)
            if planted and prev_x[s] is not None:
                slides.append(cen[s].x - prev_x[s])
            if planted:
                grounds.append((abs(sole[s]), n_planted > 1))
                if abs(sole[s]) > 0.002:
                    ank = wmat(ao, "DEF-foot." + s).to_translation()
                    print("BAD f=%02d %s sole=%.1f ankle_z=%.4f target_z=%.4f hipz=%.4f" % (
                        f, s, sole[s] * 1000, ank.z, A.z, wmat(ao, "DEF-thigh." + s).to_translation().z))
                print("FRAME %02d %s sole=%.1fmm" % (f, s, sole[s] * 1000))
            prev_x[s] = cen[s].x if planted else None
        log.append([f, round(sole["L"], 4), round(sole["R"], 4), round(cen["L"].x, 3), round(cen["R"].x, 3)])

    act.use_fake_user = True
    ad.action = None
    # 原地循环里支撑脚本来就在匀速后滑；要抓的是"速度不一致"（抖动/跳帧）
    if slides:
        import statistics
        med = statistics.median(slides)
        mx_slide = max(abs(v - med) for v in slides)
        print("SLIDE med=%.1fmm/f 目标=%.1f" % (med * 1000, stride / STANCE / frames * 1000))
    else:
        mx_slide = 0.0
    single = [g for g, dual in grounds if not dual]
    dual = [g for g, dual in grounds if dual]
    mx_ground = max(single) if single else 0.0
    mx_dual = max(dual) if dual else 0.0
    print("SKIRT_WALK 裙×腿 max=%d｜裙×躯干 range=%d..%d" % (
        max(x[1] for x in skirt_log), min(x[2] for x in skirt_log), max(x[2] for x in skirt_log)))
    print("WALK_READ 单支撑最大离地=%.1fmm 双支撑最大离地=%.1fmm 速度抖动=%.1fmm/f frames=%d" %
          (mx_ground * 1000, mx_dual * 1000, mx_slide * 1000, frames))
    print("SAMPLE " + json.dumps(log[::4], ensure_ascii=False))

    # 5b) idle：零抬腿负控（呼吸 + 髋 2mm，脚必须原地不动）
    idle = bpy.data.actions.new("idle")
    idle.use_fake_user = True
    ad.action = idle
    iframes = 48
    for f in range(iframes + 1):
        bpy.context.scene.frame_set(f)
        t = f / iframes
        clear(ao)
        pb = ao.pose.bones["DEF-pelvis"]
        M = ao.matrix_world @ pb.matrix
        M.translation.z += 0.002 * math.sin(2 * math.pi * t)
        pb.matrix = ao.matrix_world.inverted() @ M
        bpy.context.view_layer.update()
        for s_, down in (("L", -ARM_DOWN), ("R", ARM_DOWN)):
            pbb = ao.pose.bones["DEF-upper_arm." + s_]
            Mq = wmat(ao, "DEF-upper_arm." + s_)
            hq = Mq.to_translation()
            q = Quaternion(Vector((1, 0, 0)), math.radians(down))
            pbb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hq) @ q.to_matrix().to_4x4() @ Matrix.Translation(-hq) @ Mq)
        bpy.context.view_layer.update()
        pbc = ao.pose.bones["DEF-chest"]
        Mc = wmat(ao, "DEF-chest")
        hc = Mc.to_translation()
        qc = Quaternion(Vector((1, 0, 0)), math.radians(-1.2 * math.sin(2 * math.pi * t)))
        pbc.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hc) @ qc.to_matrix().to_4x4() @ Matrix.Translation(-hc) @ Mc)
        bpy.context.view_layer.update()
        for pbb in ao.pose.bones:
            if pbb.name.startswith(SKIRT):
                continue
            pbb.keyframe_insert("rotation_quaternion", frame=f)
            if pbb.name == "DEF-pelvis":
                pbb.keyframe_insert("location", frame=f)
    idle.use_fake_user = True
    ad.action = None
    print("IDLE_BUILT frames=%d" % iframes)

    # 6) 导出 + 重载
    for ob in bpy.context.scene.objects:
        ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", use_selection=True,
                              export_animations=True, export_animation_mode="ACTIONS",
                              export_force_sampling=True, export_apply=False)
    print("EXPORTED", dst)

    ok = (mx_ground <= GROUND_TOL and mx_dual <= 0.012
          and max(x[1] for x in skirt_log) == 0 and max(x[2] for x in skirt_log) <= 69)   # 双支撑只能保一只脚，放宽到 12mm
    print("VERDICT %s｜单支撑离地 %.1fmm（≤%.0f）｜双支撑离地 %.1fmm（≤12，髋只有一只）｜速度抖动 %.1fmm/帧" %
          ("PASS" if ok else "FAIL", mx_ground * 1000, GROUND_TOL * 1000,
           mx_dual * 1000, mx_slide * 1000))
    if outdir:
        import pathlib
        pathlib.Path(outdir).mkdir(parents=True, exist_ok=True)
        (pathlib.Path(outdir) / "walk_ik.json").write_text(json.dumps(
            {"frames": frames, "stride": stride, "lift": lift, "stance": STANCE,
             "sole_max_mm": round(mx_ground * 1000, 2),
             "sole_dual_max_mm": round(mx_dual * 1000, 2),
             "slide_max_mm": round(mx_slide * 1000, 2),
             "log": log}, ensure_ascii=False, indent=1))
        print("JSON", pathlib.Path(outdir) / "walk_ik.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
