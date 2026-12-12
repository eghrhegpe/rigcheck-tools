"""从未绑定 obj 直接建 T-pose 手臂链（§二十.153）。

输入：单个 obj，T-pose（双臂外展）。
做法（全部是测量，只有肘位置是注入）：
  1. 轴判定：竖轴=最大跨度，横轴=其余较大者（不写死索引，见 §二十.152）
  2. 手臂高度带：取 d∈[0.18,0.28] 顶点的竖直中位数 vc
  3. 沿横轴 d 剖面（限定 |v-vc|≤0.055）：躯干厚度 ~0.108H → 手臂 ~0.05H
     肩 = 厚度首次 ≤0.085H 的位置；腕 = 手臂段内厚度最小的位置（0.039H）
     指尖 = 最大 d
  4. 肘：网格上**没有**几何收窄特征，按医学比例 17.5:15.2 在"肩→腕"内分配
     —— 这一项是注入，必须在产物里标注
  5. reach = 手臂区顶点到骨折线的最大距离（mm）

用法: blender -b --factory-startup -P rig_from_obj.py -- <in.obj> [--render <dir>] [--save <out.blend>]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json, math
import os as _os, sys as _sys
from core.geom import seg_dist  # noqa: E402  （唯一实现：core/geom.py）
from mathutils import Vector

def main():
    A = sys.argv[sys.argv.index("--") + 1:]
    src = A[0]
    rdir = A[A.index("--render") + 1] if "--render" in A else None
    save = A[A.index("--save") + 1] if "--save" in A else None

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=src)
    objs = [o for o in bpy.data.objects if o.type == "MESH"]
    bpy.ops.object.select_all(action="SELECT")
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    o = [x for x in bpy.data.objects if x.type == "MESH"][0]
    M = o.matrix_world
    pts = [M @ v.co for v in o.data.vertices]
    spans = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
    up = max(range(3), key=lambda i: spans[i])
    rest = [i for i in range(3) if i != up]
    lat = max(rest, key=lambda i: spans[i])
    dep = [i for i in rest if i != lat][0]
    H = spans[up]
    lo = min(p[up] for p in pts)
    clat = (max(p[lat] for p in pts) + min(p[lat] for p in pts)) / 2
    cdep = (max(p[dep] for p in pts) + min(p[dep] for p in pts)) / 2

    D = [((p[lat] - clat) / H, (p[up] - lo) / H, (p[dep] - cdep) / H) for p in pts]
    armv = sorted(v for d, v, _ in D if 0.18 < abs(d) < 0.28)
    vc = armv[len(armv) // 2]

    W = 0.055
    from collections import defaultdict
    prof = defaultdict(lambda: [0, 9.0, -9.0, 9.0, -9.0])
    for d, v, dd in D:
        if d < 0 or abs(v - vc) > W:
            continue
        b = round(d / 0.005)
        e = prof[b]; e[0] += 1
        e[1] = min(e[1], v); e[2] = max(e[2], v)
        e[3] = min(e[3], dd); e[4] = max(e[4], dd)
    bins = sorted(prof)
    thick = {b: prof[b][2] - prof[b][1] for b in bins}

    shoulder = None
    for b in bins:
        if thick[b] <= 0.085 and all(thick.get(bb, 9) <= 0.085 for bb in (b + 1, b + 2, b + 3)):
            shoulder = b * 0.005
            break
    # 腕 = 手掌密度台阶之前的那一格（指尖区也很薄，不能用"最细"直接选，否则选到指尖）
    hand_start = None
    for b in bins:
        if b * 0.005 <= shoulder + 0.005:
            continue
        if prof[b][0] >= 100 and all(prof.get(bb, [0])[0] >= 100 for bb in (b + 1, b + 2, b + 3)):
            hand_start = b * 0.005
            break
    wrist = (hand_start - 0.005) if hand_start else None
    if wrist is None:
        arm_bins = [b for b in bins if b * 0.005 > shoulder and prof[b][0] >= 10]
        wrist = min(arm_bins, key=lambda b: thick[b]) * 0.005
    tip = max(abs(d) for d, _, _ in D)
    if wrist <= shoulder:
        wrist = shoulder + (tip - shoulder) * 0.62

    seg = wrist - shoulder
    elbow = shoulder + seg * (17.5 / (17.5 + 15.2))     # 注入项
    hand = tip - wrist

    # 臂轴拟合：v = a + b*d（对 d∈[shoulder, wrist] 的手臂顶点做最小二乘）
    sx = sy = sxx = sxy = 0.0
    nff = 0
    for d, v, dd in D:
        ad = abs(d)
        if ad < shoulder or ad > wrist:
            continue
        if abs(v - vc) > W:
            continue
        sx += ad; sy += v; sxx += ad * ad; sxy += ad * v; nff += 1
    bfit = 0.0; afit = vc
    if nff > 20:
        den = nff * sxx - sx * sx
        if abs(den) > 1e-12:
            bfit = (nff * sxy - sx * sy) / den
        afit = (sy - bfit * sx) / nff

    def P(d, side=1.0):
        v = Vector((0, 0, 0))
        v[lat] = clat + side * d * H
        v[up] = lo + (afit + bfit * d) * H
        v[dep] = cdep
        return v

    out = dict(source=os.path.basename(src), H=round(H, 4), verts=len(pts),
               axes=dict(up="xyz"[up], lat="xyz"[lat], dep="xyz"[dep]),
               arm_center_v=round(vc, 3),
               shoulder_d=round(shoulder, 4), elbow_d=round(elbow, 4),
               wrist_d=round(wrist, 4), tip_d=round(tip, 4),
               uarm_mm=round((elbow - shoulder) * H * 1000, 1),
               fore_mm=round((wrist - elbow) * H * 1000, 1),
               hand_mm=round(hand * H * 1000, 1),
               arm_total_mm=round((tip - shoulder) * H * 1000, 1),
               elbow_source="inject:17.5:15.2",
               axis_fit=dict(a=round(afit, 4), b=round(bfit, 4), n=nff))

    # 建骨
    arm = bpy.data.armatures.new("DEF_Rig")
    rig = bpy.data.objects.new("DEF_Rig", arm)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    names = []
    for side, s in (("L", 1.0), ("R", -1.0)):
        chain = [("upper_arm", shoulder, elbow), ("forearm", elbow, wrist), ("hand", wrist, tip)]
        prev = None
        for i, (nm, a, b) in enumerate(chain):
            bn = bpy.data.bones.new if False else None
            eb = arm.edit_bones.new("DEF-%s.%s" % (nm, side))
            eb.head = P(a, s); eb.tail = P(b, s)
            eb.use_deform = True
            if prev:
                eb.parent = prev; eb.use_connect = True
            prev = eb
            names.append(eb.name)
    bpy.ops.object.mode_set(mode="OBJECT")

    # reach：手臂区顶点到 nearest bone 段
    segs = []
    for b in rig.data.bones:
        h = rig.matrix_world @ b.head_local; t = rig.matrix_world @ b.tail_local
        segs.append((h, t))
    worst = 0.0; narm = 0
    for p in pts:
        d = abs((p[lat] - clat) / H); v = (p[up] - lo) / H
        if d <= shoulder + 0.01 or abs(v - vc) > 0.10:
            continue
        narm += 1
        worst = max(worst, min(seg_dist(p, h, t) for h, t in segs))
    out["reach_mm"] = round(worst * 1000, 1)
    out["arm_verts"] = narm
    out["mirrored"] = True   # R 由同一组 d 镜像生成
    print("OBJ " + json.dumps(out, ensure_ascii=False))

    if save:
        bpy.ops.wm.save_as_mainfile(filepath=save)

    if rdir:
        os.makedirs(rdir, exist_ok=True)
        sc = bpy.context.scene
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.display.shading.light = "FLAT"
        sc.display.shading.color_type = "OBJECT"
        o.color = (0.55, 0.6, 0.68, 1)
        sc.render.resolution_x = 900; sc.render.resolution_y = 620
        cd = bpy.data.cameras.new("c"); cd.type = "ORTHO"; cd.ortho_scale = spans[lat] * 1.25
        cam = bpy.data.objects.new("c", cd); sc.collection.objects.link(cam); sc.camera = cam
        c = Vector((( max(p.x for p in pts)+min(p.x for p in pts))/2,
                    (max(p.y for p in pts)+min(p.y for p in pts))/2,
                    (max(p.z for p in pts)+min(p.z for p in pts))/2))
        dv = Vector((0, 0, 1))
        cam.location = c + dv * spans[lat] * 2
        cam.rotation_mode = "QUATERNION"; cam.rotation_quaternion = dv.to_track_quat("Z", "Y")
        tag = os.path.splitext(os.path.basename(src))[0]
        sc.render.filepath = os.path.join(rdir, "fromobj_%s_top.png" % tag)
        bpy.ops.render.render(write_still=True)
        print("OBJ render " + sc.render.filepath)

if __name__ == "__main__":
    main()
