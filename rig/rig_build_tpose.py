"""T-pose 基座骨架生产（§二十.148）。

为什么必须是 T-pose：A-pose 下手臂与躯干互相遮挡，"某顶点归手臂还是躯干"本身有二义；
T-pose 基座是分件网格（arm_L_01 / arm_L_02 …），归属由分件名直接给出，无需距离猜。

口径：
  * 总长服从网格（分件顶点的轴向跨度 span）
  * 段间分配用医学比例（上臂:前臂:手 = 17.5 : 15.2 : 10.8），只取比例不取绝对值
  * L/R 强制镜像（R 由 L 镜像得到，不再单独拟合）
  * 掌 = 手长 × 5.75/10.8

用法:
  blender -b -P rig_build_tpose.py -- <in.blend> <out.blend> [--render <dir>]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json, math
from mathutils import Vector

from core.prebind import DROOP_OK, droop_deg, seg_point_dist
from infrastructure.registry import limits as LIM
from core.scene_boot import pick_largest_armature  # noqa: E402

RATIO = dict(uarm=17.5, fore=15.2, hand=10.8)
PALM_OF_HAND = 5.75 / 10.8
ARM_PARTS = ("arm_%s_01", "arm_%s_02")   # 01=皮肤臂 02=袖子，同一条手臂的两层


def pca_axis(pts):
    n = len(pts)
    c = sum(pts, Vector()) / n
    M = [[0.0] * 3 for _ in range(3)]
    for p in pts:
        d = p - c
        for a in range(3):
            for b in range(3):
                M[a][b] += d[a] * d[b] / n
    # 简化：主轴近似用 X/Y/Z 中方差最大者，再按主方向符号对齐
    var = [M[i][i] for i in range(3)]
    k = max(range(3), key=lambda i: var[i])
    u = Vector((0, 0, 0))
    u[k] = 1.0
    return c, u, var


def main():
    A = sys.argv[sys.argv.index("--") + 1:]
    src, dst = A[0], A[1]
    rdir = A[A.index("--render") + 1] if "--render" in A else None
    bpy.ops.wm.open_mainfile(filepath=src)
    rig = pick_largest_armature()
    from core.pose import require_tpose
    pz = require_tpose(rig, tag=src)
    print("POSE %s %s L=%s R=%s src=%s" % (pz["pose"], pz["note"], pz["angle_L"], pz["angle_R"], pz["src"]))
    if not pz["ok"]:
        print("POSE_BLOCKED: 输入非 T-pose，拒绝生产骨架（§二十.149）")
        sys.exit(4)
    mw = rig.matrix_world

    zs = []
    for o in bpy.data.objects:
        if o.type == "MESH":
            M = o.matrix_world
            zs += [(M @ v.co).z for v in o.data.vertices]
    H = max(zs) - min(zs)

    report = dict(H=round(H, 4), sides={}, ratio=RATIO)
    plan = {}
    for side, sx in (("L", 1.0), ("R", -1.0)):
        ons = [t % side for t in ARM_PARTS]
        objs = [bpy.data.objects.get(n) for n in ons]
        objs = [o for o in objs if o is not None and len(o.data.vertices)]
        if not objs:
            report["sides"][side] = dict(err="no_part:%s" % ons)
            continue
        on = "+".join(ons)
        pts = []
        for o in objs:
            M = o.matrix_world
            pts += [M @ v.co for v in o.data.vertices]
        c, u, var = pca_axis(pts)
        u = u * (1.0 if (c.x * sx) >= 0 else -1.0)
        proj = [(p - c).dot(u) for p in pts]
        lo, hi = min(proj), max(proj)
        span = hi - lo
        # 分件端点（离躯干最近 = 肩端）
        outer_is_hi = sx > 0
        shoulder = c + u * (lo if outer_is_hi else hi)
        tip = c + u * (hi if outer_is_hi else lo)
        S = RATIO["uarm"] + RATIO["fore"] + RATIO["hand"]
        L_u = span * RATIO["uarm"] / S
        L_f = span * RATIO["fore"] / S
        L_h = span * RATIO["hand"] / S
        p_elbow = shoulder + (tip - shoulder).normalized() * L_u
        p_wrist = p_elbow + (tip - shoulder).normalized() * L_f
        p_knuck = p_wrist + (tip - shoulder).normalized() * L_h
        plan[side] = dict(part=on, v=len(pts), span=round(span * 1000, 1),
                          shoulder=tuple(round(x, 4) for x in shoulder),
                          elbow=tuple(round(x, 4) for x in p_elbow),
                          wrist=tuple(round(x, 4) for x in p_wrist),
                          knuckle=tuple(round(x, 4) for x in p_knuck),
                          uarm=round(L_u * 1000, 1), fore=round(L_f * 1000, 1), hand=round(L_h * 1000, 1))

    # 强制镜像（R = L 关于 x=0 镜像），只在两侧都成功时
    if "L" in plan and "R" in plan:
        L = plan["L"]
        mir = lambda t: (-t[0], t[1], t[2])
        plan["R"].update(shoulder=mir(L["shoulder"]), elbow=mir(L["elbow"]),
                         wrist=mir(L["wrist"]), knuckle=mir(L["knuckle"]),
                         uarm=L["uarm"], fore=L["fore"], hand=L["hand"], mirrored=True)

    # 写骨骼
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb = rig.data.edit_bones
    for side in "LR":
        p = plan.get(side)
        if not p or "err" in p:
            continue
        nm = ["DEF-upper_arm." + side, "DEF-forearm." + side, "DEF-hand." + side, "DEF-f_middle.01." + side]
        pts = [p["shoulder"], p["elbow"], p["wrist"], p["knuckle"]]
        for i, n in enumerate(nm):
            e = eb.get(n)
            if e is None:
                continue
            e.head = Vector(pts[i])
            e.tail = Vector(pts[i + 1]) if i + 1 < len(pts) else Vector(pts[i]) + (Vector(pts[i]) - Vector(pts[i - 1])).normalized() * (p["hand"] * PALM_OF_HAND / 1000.0)
    bpy.ops.object.mode_set(mode="OBJECT")

    for side in "LR":
        p = plan.get(side)
        if not p or "err" in p:
            report["sides"][side] = p
            continue
        h = Vector(p["wrist"])
        # reach：手腕到该侧手臂分件最近顶点
        d = 1e9
        for onm in p["part"].split("+"):
            o = bpy.data.objects.get(onm)
            if o is None:
                continue
            M = o.matrix_world
            d = min(d, min(((M @ v.co) - h).length for v in o.data.vertices))
        d *= 1000
        p["reach_mm"] = round(d, 1)
        p["uarm_H"] = round(p["uarm"] / 1000 / H * 100, 2)
        p["fore_H"] = round(p["fore"] / 1000 / H * 100, 2)
        p["hand_H"] = round(p["hand"] / 1000 / H * 100, 2)
        p["palm"] = round(p["hand"] * PALM_OF_HAND, 1)
        p["palm_fore"] = round(p["hand"] * PALM_OF_HAND / p["fore"], 3)
        p["fore_uarm"] = round(p["fore"] / p["uarm"], 3)
        report["sides"][side] = p

    pb = prebind_guard(rig)
    print("PREBIND %s" % json.dumps(pb, ensure_ascii=False))
    if pb.get("verdict") == "FAIL":
        print("PREBIND_BLOCKED: 产出的骨架下垂角 %.1f° > %.0f°，手会贴躯干，拒绝落盘（§50）"
              % (pb.get("droop_deg", -1), DROOP_OK))
        sys.exit(5)

    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(dst))
    print("TB SAVED %s" % dst)
    print("TB REPORT %s" % json.dumps(report, ensure_ascii=False))

    if rdir:
        render(rdir, plan, H)


def prebind_guard(rig):
    """骨架出口自检（§50）：本生成器只造手臂+手，所以只判能判的那一半——臂下垂角。

    臂下垂角 > DROOP_OK 说明产出的不是 T 姿基座，下游绑定时手会贴着躯干，权重必串（批37/38/39）。
    有腿骨时顺带判手→腿骨距（本生成器不造腿，通常拿不到）。
    """
    B = {b.name: b for b in rig.data.bones}

    def pick(*keys):
        cand = [(n, b) for n, b in B.items() if any(k in n.lower() for k in keys)]
        cand.sort(key=lambda kv: (not kv[0].startswith("DEF-"), len(kv[0])))
        return cand[0][1] if cand else None

    def mm(b, which):
        v = getattr(b, which + "_local")
        return (v.x * 1000.0, v.y * 1000.0, v.z * 1000.0)

    ua = pick("upper_arm", "upperarm")
    thigh = pick("upleg", "thigh", "femur")
    hand = pick("hand.")
    if ua is None:
        return {"scope": "arms", "verdict": "UNDECIDED", "note": "no upper_arm bone"}
    d = round(droop_deg(mm(ua, "head"), mm(ua, "tail")), 1)
    rec = {"scope": "arms", "droop_deg": d, "droop_limit": DROOP_OK, "bone_gap_mm": None}
    if thigh is not None and hand is not None:
        rec["bone_gap_mm"] = round(seg_point_dist(mm(hand, "head"), mm(thigh, "head"), mm(thigh, "tail")), 1)
        rec["scope"] = "arms+legs"
    if d > DROOP_OK:
        rec["verdict"] = "FAIL"
    else:
        rec["verdict"] = "OK" if rec["bone_gap_mm"] is None or not LIM.over("rig_build_tpose", "bone_gap", rec["bone_gap_mm"]) else "WARN"
    return rec


def render(rdir, plan, H):
    os.makedirs(rdir, exist_ok=True)
    C_GRAY = (0.55, 0.57, 0.60)
    C_ARM = (0.20, 0.85, 0.45)
    C_SEG = [(1.0, 0.35, 0.05), (0.95, 0.85, 0.10), (0.65, 0.25, 0.95)]
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        me = o.data
        if "Col" in me.color_attributes:
            me.color_attributes.remove(me.color_attributes["Col"])
        at = me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
        base = C_ARM if (o.name.startswith("arm_") and (o.name.endswith("_01") or o.name.endswith("_02"))) else C_GRAY
        for i in range(len(me.vertices)):
            at.data[i].color = (base[0], base[1], base[2], 1.0)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "FLAT"; sh.color_type = "VERTEX"; sh.show_shadows = False
    sh.show_cavity = True; sh.cavity_type = "BOTH"
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = False; sc.world.color = (0.13, 0.13, 0.15)
    sc.render.resolution_x, sc.render.resolution_y = 1200, 1000
    cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd)
    sc.collection.objects.link(cam); sc.camera = cam; cd.type = "ORTHO"
    for nm, loc, tgt, o_sc in (("front", (0, 3.2, 0.5), (0, 0, 0.5), 1.15),
                               ("arm", (0.27, 1.6, 0.73), (0.27, 0.03, 0.73), 0.42)):
        cam.location = Vector(loc)
        cam.rotation_euler = (Vector(tgt) - Vector(loc)).normalized().to_track_quat("-Z", "Y").to_euler()
        cd.ortho_scale = o_sc
        sc.render.filepath = os.path.join(rdir, "tpose_%s.png" % nm)
        bpy.ops.render.render(write_still=True)
        print("TB RENDER %s" % sc.render.filepath)


if __name__ == "__main__":
    main()
