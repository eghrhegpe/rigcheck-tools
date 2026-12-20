"""【已停用 §二十.149】A-pose 基座禁止使用。

本脚本只在 A-pose 网格上工作，而 A-pose 的手臂/躯干归属本身有二义，已判定不许再做基准。
保留文件仅为审计历史；入口直接 exit 4。T-pose 请用 rig_build_tpose.py。

原说明：把手臂链吸附到真实皮肤块上（§二十.146/147 修法第一版）。

不改变骨长口径之外的任何设定：只把 upper_arm / forearm / hand / f_middle.01 的
head 移到"手部连通块"的最近顶点，并把 tail 指向下一关节，使
  head→tail 与 head→child.head 一致，A0/A1/MASK 三种探针不再互相矛盾。

用法:
  blender -b -P rig_arm_build.py -- <in.blend> <out.blend> [--render <dir>]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json
if os.environ.get("ALLOW_APOSE") != "1":
    print("POSE_BLOCKED: rig_arm_build.py 属 A-pose 专用，已按 §二十.149 停用；T-pose 用 rig_build_tpose.py")
    sys.exit(4)
from core.domain import components, pick_hand_component, reach_mm
from core.prefilter import chain_metrics
from mathutils import Vector
from core.scene_boot import pick_largest_armature  # noqa: E402

JOINTS = ["DEF-upper_arm.%s", "DEF-forearm.%s", "DEF-hand.%s", "DEF-f_middle.01.%s"]


def main():
    A = sys.argv[sys.argv.index("--") + 1:]
    src, dst = A[0], A[1]
    rdir = A[A.index("--render") + 1] if "--render" in A else None
    bpy.ops.wm.open_mainfile(filepath=src)
    rig = pick_largest_armature()
    mw = rig.matrix_world
    body = max((o for o in bpy.data.objects if o.type == "MESH"
                and not o.name.startswith(("WGT-", "VIS-", "ORG-")) and "Metarig" not in o.name),
               key=lambda o: len(o.data.vertices))
    co = [body.matrix_world @ v.co for v in body.data.vertices]
    comps = components(body.data)
    H = max(c.z for c in co) - min(c.z for c in co)

    before = {s: chain_metrics(rig, s) for s in "LR"}
    report = dict(H=round(H, 4), sides={})

    # ---- 每侧选块 + 取吸附点 ----
    plan = {}
    for s in "LR":
        hb = rig.data.bones.get("DEF-hand." + s)
        fb = rig.data.bones.get("DEF-forearm." + s)
        mb = rig.data.bones.get("DEF-f_middle.01." + s)
        if not (hb and mb):
            plan[s] = None
            continue
        h = mw @ hb.head_local
        m1 = mw @ mb.head_local
        samples = [h.lerp(m1, t) for t in (0.0, .25, .5, .75, 1.0)]
        root, med, size = pick_hand_component(co, comps, samples)
        comp = comps[root]
        newp = {}
        for tpl in JOINTS:
            n = tpl % s
            b = rig.data.bones.get(n)
            if not b:
                continue
            p = mw @ b.head_local
            bi = min(comp, key=lambda i: (co[i] - p).length)
            newp[n] = (co[bi], (co[bi] - p).length * 1000)
        plan[s] = dict(comp_root=root, comp_size=size, comp_med_mm=round(med, 1), pts=newp)

    # ---- 写入 edit bones ----
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb = rig.data.edit_bones
    for s in "LR":
        p = plan.get(s)
        if not p:
            continue
        chain = [("DEF-upper_arm." + s), ("DEF-forearm." + s), ("DEF-hand." + s), ("DEF-f_middle.01." + s)]
        for i, n in enumerate(chain):
            if n not in p["pts"]:
                continue
            e = eb.get(n)
            if e is None:
                continue
            e.head = p["pts"][n][0]
            nxt = chain[i + 1] if i + 1 < len(chain) else None
            if nxt and nxt in p["pts"]:
                e.tail = p["pts"][nxt][0]
            else:
                # 末端：沿原方向保留 1/3 掌长，避免零长度
                d = (e.tail - e.head)
                e.tail = e.head + (d.normalized() * 0.015 if d.length > 1e-6 else Vector((0, 0, 0.015)))
    bpy.ops.object.mode_set(mode="OBJECT")

    after = {s: chain_metrics(rig, s) for s in "LR"}
    for s in "LR":
        r = dict(before={k: before[s].get(k) for k in ("palm", "fore", "uarm", "palm/fore", "fore/uarm", "sh/uarm")},
                 after={k: after[s].get(k) for k in ("palm", "fore", "uarm", "palm/fore", "fore/uarm", "sh/uarm")})
        if plan.get(s):
            r["comp"] = dict(root=plan[s]["comp_root"], size=plan[s]["comp_size"], med_mm=plan[s]["comp_med_mm"])
            r["move_mm"] = {k.replace("DEF-", "").replace("." + s, ""): round(v[1], 1) for k, v in plan[s]["pts"].items()}
            hb = rig.data.bones.get("DEF-hand." + s)
            mb = rig.data.bones.get("DEF-f_middle.01." + s)
            if hb and mb:
                seg = [(mw @ hb.head_local, mw @ mb.head_local)]
                r["reach_mm"] = round(reach_mm(co, plan[s]["comp_root"] and comps[plan[s]["comp_root"]], seg), 1)
        report["sides"][s] = r

    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(dst))
    print("RB SAVED %s" % dst)
    print("RB REPORT %s" % json.dumps(report, ensure_ascii=False))

    if rdir:
        render(rig, body, co, comps, plan, rdir)


def render(rig, body, co, comps, plan, rdir):
    """把新骨链与新域画在网格上。"""
    os.makedirs(rdir, exist_ok=True)
    C_GRAY = (0.58, 0.60, 0.63)
    C_ARM = (0.10, 0.90, 0.35)
    C_DOM = (1.00, 0.30, 0.05)
    mw = rig.matrix_world
    idx = set()
    for s in "LR":
        if not plan.get(s):
            continue
        for n, _ in plan[s]["pts"].items():
            b = rig.data.bones.get(n)
            if b:
                pass
    # 手臂块着色
    arm = set()
    for s in "LR":
        if plan.get(s):
            arm |= set(comps[plan[s]["comp_root"]])
    # 域 = 手部块 ∩ 圆柱（新关节下的 MASK-v2）
    from hand import hand_region as HR
    dom = set()
    for s in "LR":
        if not plan.get(s):
            continue
        hb = rig.data.bones.get("DEF-hand." + s)
        fb = rig.data.bones.get("DEF-forearm." + s)
        mb = rig.data.bones.get("DEF-f_middle.01." + s)
        if not (hb and fb and mb):
            continue
        h = mw @ hb.head_local
        ax = h - (mw @ fb.head_local)
        L = (mw @ mb.head_local - h).length
        fr = HR.palm_frame_v2(co, h, ax, L) if L > 1e-6 else None
        if fr:
            comp = set(comps[plan[s]["comp_root"]])
            for i in comp:
                d = co[i] - fr["origin"]
                tc = d.dot(fr["u"])
                if 0.15 * fr["Lpalm"] <= tc <= fr["Lpalm"] and (d - fr["u"] * tc).length <= 0.55 * fr["Lpalm"]:
                    dom.add(i)
    me = body.data
    if "Col" in me.color_attributes:
        me.color_attributes.remove(me.color_attributes["Col"])
    at = me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    for i in range(len(me.vertices)):
        c = C_DOM if i in dom else (C_ARM if i in arm else C_GRAY)
        at.data[i].color = (c[0], c[1], c[2], 1.0)
    for o in bpy.data.objects:
        if o.type == "MESH" and o is not body:
            if "Col" in o.data.color_attributes:
                o.data.color_attributes.remove(o.data.color_attributes["Col"])
            a = o.data.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
            for i in range(len(o.data.vertices)):
                a.data[i].color = (C_GRAY[0], C_GRAY[1], C_GRAY[2], 1.0)

    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "FLAT"
    sh.color_type = "VERTEX"
    sh.show_shadows = False
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = False
    sc.world.color = (0.14, 0.14, 0.16)
    sc.render.resolution_x, sc.render.resolution_y = 900, 1350
    cam_d = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("C", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam_d.type = "ORTHO"
    hb = rig.data.bones.get("DEF-hand.L")
    hpt = (mw @ hb.head_local) if hb else Vector((0, 0, 0.6))
    for nm, loc, tgt, o in (("front", (0, 3.0, .52), (0, 0, .52), 1.05),
                            ("hand", (hpt.x, hpt.y + 0.55, hpt.z + 0.02), (hpt.x, hpt.y, hpt.z), .22)):
        cam.location = Vector(loc)
        cam.rotation_euler = (Vector(tgt) - Vector(loc)).normalized().to_track_quat("-Z", "Y").to_euler()
        cam_d.ortho_scale = o
        sc.render.filepath = os.path.join(rdir, "rigfix_%s.png" % nm)
        bpy.ops.render.render(write_still=True)
        print("RB RENDER %s" % sc.render.filepath)


if __name__ == "__main__":
    main()
