# -*- coding: utf-8 -*-
"""anim_diag_suite.py — 部位归因动作套件：一档只驱动一个部位的 DOF，读数回落时能指认是谁

**为什么要有这个**：动作好不好看是主观的，但「哪一件坏了」可以做成可复算的表。
做法是每个诊断姿态只准驱动一个部位的一个自由度，同时把**其它部位的守恒量**一起读出来。
某档读数翻了，只看这一档驱动了谁、谁的守恒量翻了，责任就落到那个部位上。

**轴必须先校准**（§11.40 的教训：这件资产两腿沿 Y 分开、面朝 +X）
    HIP_FLEX   矢状前后摆 = 绕世界 **Y**（负角 = 向前）
    HIP_ABD    冠状外展   = 绕世界 **X**（正角 = L 腿向外）
    套件每次运行先打印 AXIS_CHECK：每个姿态末端骨的世界位移方向，方向不对就是标定错了。

**部位与守恒量**
    SKIRT   裙×腿 / 裙×躯干 / 裙壳自交 / 裙骨相对骨盆（刚性跟随时必须 0）
    LEG     靴筒拉伸（膝下）、leg_top_z、ROGUE（膝下被 DEF-pelvis 认领的顶点数，必须是 0）
    ARM     袖壳自交、腋下袖×躯干相交、袖山过渡带拉伸
    TORSO   腰口嵌合对数（恒 69）
    HEAD    发丝自交、领口×颈

用法：
    $RIGCHECK_BLENDER -b -P anim_diag_suite.py -- <rigged.glb> [--out DIR] [--render DIR]
"""
import bpy
import sys
import json
import math
import pathlib
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

LEGS = ("DEF-thigh.", "DEF-shin.", "DEF-foot.")
TORSO = ("DEF-pelvis", "DEF-spine", "DEF-chest", "DEF-neck")
SKIRT = "DEF-skirt"
ARM = ("DEF-upper_arm.", "DEF-forearm.", "DEF-hand.")
HAIR = ("DEF-hair", "DEF-braid")
SELF_TOL = 0.005


def load(path):
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    ao = [x for x in bpy.context.scene.objects if x.type == "ARMATURE"][0]
    gi = {g.index: g.name for g in o.vertex_groups}
    dom = []
    for v in o.data.vertices:
        best, bw = "", -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, best = g.weight, gi.get(g.group, "")
        dom.append(best)
    return o, ao, dom


def evald(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    ev.to_mesh_clear()
    return vs, tris


def hinge(ao, name, deg, axis):
    pb = ao.pose.bones.get(name)
    if not pb:
        return
    Mw = ao.matrix_world @ pb.matrix
    hw = Mw.to_translation()
    R = Matrix.Rotation(math.radians(deg), 4, Vector(axis))
    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ Mw)
    bpy.context.view_layer.update()


Y = (0, 1, 0)      # 矢状：前后摆
X = (1, 0, 0)      # 冠状：外展
Z = (0, 0, 1)      # 横断：扭转

# 每档：只驱动一个部位的一个 DOF；watch 是「必须不动」的部位
POSES = [
    ("T",          [],                                                   "—"),
    ("HIP_FLEX15", [("DEF-thigh.L", -15, Y)],                            "SKIRT|TORSO|ARM|HEAD"),
    ("HIP_FLEX25", [("DEF-thigh.L", -25, Y)],                            "SKIRT|TORSO|ARM|HEAD"),
    ("HIP_FLEX35", [("DEF-thigh.L", -35, Y)],                            "SKIRT|TORSO|ARM|HEAD"),
    ("HIP_FLEX45", [("DEF-thigh.L", -45, Y)],                            "SKIRT|TORSO|ARM|HEAD"),
    ("HIP_ABD20",  [("DEF-thigh.L", 20, X)],                             "SKIRT|TORSO|ARM|HEAD"),
    ("KNEE_FLEX60", [("DEF-shin.L", 60, Y)],                             "SKIRT|TORSO|ARM|HEAD"),
    ("ANKLE_P20",  [("DEF-foot.L", 20, Y)],                              "SKIRT|TORSO|ARM|HEAD"),
    ("ARM_DOWN45", [("DEF-upper_arm.L", -45, X)],                        "SKIRT|TORSO|HEAD"),
    ("ARM_DOWN55", [("DEF-upper_arm.L", -55, X)],                        "SKIRT|TORSO|HEAD"),
    ("ARM_FWD30",  [("DEF-upper_arm.L", -30, Z)],                        "SKIRT|TORSO|HEAD"),
    ("ARM_FWD40",  [("DEF-upper_arm.L", -40, Z)],                        "SKIRT|TORSO|HEAD"),
    ("ARM_FWD50",  [("DEF-upper_arm.L", -50, Z)],                        "SKIRT|TORSO|HEAD"),
    ("ARM_FWD60",  [("DEF-upper_arm.L", -60, Z)],                        "SKIRT|TORSO|HEAD"),
    ("ELBOW60",    [("DEF-forearm.L", -60, Z)],                          "SKIRT|TORSO|HEAD|LEG"),
    ("ELBOW75",    [("DEF-forearm.L", -75, Z)],                          "SKIRT|TORSO|HEAD|LEG"),
    ("ELBOW90",    [("DEF-forearm.L", -90, Z)],                          "SKIRT|TORSO|HEAD|LEG"),
    ("SPINE_TW20", [("DEF-spine", 20, Z), ("DEF-chest", 20, Z)],         "LEG|ARM|HEAD"),
    ("SPINE_BEND15", [("DEF-spine", -15, Y)],                            "LEG|ARM|HEAD"),
    ("PELVIS_SH5", [("DEF-pelvis", 5, Y)],                               "ARM|HEAD|LEG"),
    ("HEAD_TURN45", [("DEF-neck", 45, Z)],                               "SKIRT|TORSO|ARM|LEG"),
]


def pairs(vs, fa, fb):
    if not fa or not fb:
        return 0
    ba = BVHTree.FromPolygons([tuple(v) for v in vs], fa, all_triangles=True)
    bb = BVHTree.FromPolygons([tuple(v) for v in vs], fb, all_triangles=True)
    return len(ba.overlap(bb))


def self_pairs(vs, faces):
    if not faces:
        return 0
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], faces, all_triangles=True)
    n = 0
    for a, b in bvh.overlap(bvh):
        if a >= b:
            continue
        ta, tb = faces[a], faces[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > SELF_TOL:
            continue
        n += 1
    return n


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src = argv[0]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    render = argv[argv.index("--render") + 1] if "--render" in argv else None
    if render:
        pathlib.Path(render).mkdir(parents=True, exist_ok=True)
        cam = bpy.data.objects.get("DiagCam")
        if cam is None:
            cd = bpy.data.cameras.new("DiagCam")
            cam = bpy.data.objects.new("DiagCam", cd)
            bpy.context.scene.collection.objects.link(cam)
            cd.type = "ORTHO"
            cd.ortho_scale = 1.15
            cam.location = (3.0, 0.0, 0.55)      # 侧视（+X 是朝向，相机在 +X 看回来会糊；取 -Y 侧视）
            cam.location = (0.0, -3.0, 0.55)
            cam.rotation_euler = (math.radians(90), 0, 0)
            bpy.context.scene.camera = cam
        bpy.context.scene.render.engine = "BLENDER_WORKBENCH"
        bpy.context.scene.render.resolution_x = 480
        bpy.context.scene.render.resolution_y = 720
        bpy.context.scene.render.film_transparent = False

    def shot(tag, vs):
        # 渲染走的是 render depsgraph；modifier / armature 的 show_render 关掉时画面会退回静息姿
        for m in o.modifiers:
            m.show_render = True
        for a in [x for x in bpy.context.scene.objects if x.type == "ARMATURE"]:
            a.hide_render = False
        bpy.context.scene.render.filepath = str(pathlib.Path(render) / ("pose_%s.png" % tag))
        bpy.ops.render.render(write_still=True)
    o, ao, dom = load(src)
    rest = [v.co.copy() for v in o.data.vertices]
    me = o.data
    me.calc_loop_triangles()
    cnt = {}
    for t in me.loop_triangles:
        a, b, c = t.vertices
        for e in ((a, b), (b, c), (c, a)):
            k = (min(e), max(e))
            cnt[k] = cnt.get(k, 0) + 1
    Z_HIP = max(rest[i].z for i in range(len(rest)) if dom[i].startswith("DEF-thigh."))
    is_skirt = [d.startswith(SKIRT) for d in dom]
    is_leg = [d.startswith(LEGS) for d in dom]
    is_torso = [d.startswith(TORSO) for d in dom]
    is_arm = [d.startswith(ARM) for d in dom]
    is_hair = [d.startswith(HAIR) for d in dom]
    skirt_tear = [e for e, n in cnt.items() if n == 1 and all(is_skirt[i] for i in e)]
    L0 = {e: (rest[e[0]] - rest[e[1]]).length for e in skirt_tear}
    boot_v = [i for i in range(len(rest)) if is_leg[i] and rest[i].z < Z_HIP - 0.20]
    legs_v = [i for i in range(len(rest)) if is_leg[i]]
    # leg_top 要量「大腿顶面」而不是「髋端盖」：髋关节 3cm 内的点永远不动，会把曲线压平
    HIPJ = {s: rest[[i for i in range(len(rest)) if dom[i] == "DEF-thigh." + s][0]] for s in "LR"}
    legs_upper = [i for i in legs_v if all((rest[i] - HIPJ[s]).length > 0.03 for s in "LR")]
    # 余量口径：腿面高段点到裙面的最小距离——穿模前还剩几毫米，比「有没有穿」更能判上限
    thigh_hi = [i for i in legs_v if 0.30 < rest[i].z < 0.46]
    print("REST 膝下腿点 %d｜裙撕裂边 %d 条｜Z_HIP=%.3f" % (len(boot_v), len(skirt_tear), Z_HIP))

    # AXIS_CHECK：先量「每个姿态把末端推到世界的哪个方向」，方向不对就是轴标定错
    ENDMAP = {"DEF-thigh.L": "DEF-foot.L", "DEF-shin.L": "DEF-foot.L", "DEF-foot.L": "DEF-foot.L",
              "DEF-upper_arm.L": "DEF-hand.L", "DEF-forearm.L": "DEF-hand.L",
              "DEF-spine": "DEF-chest", "DEF-chest": "DEF-neck", "DEF-pelvis": "DEF-spine",
              "DEF-neck": "DEF-head"}
    for pb in ao.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    END0 = {b: (ao.matrix_world @ ao.pose.bones[b].matrix).to_translation().copy()
            for b in set(ENDMAP.values())}

    rows = []
    for tag, acts, watch in POSES:
        for pb in ao.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        bpy.context.view_layer.update()
        for name, deg, axis in acts:
            hinge(ao, name, deg, axis)
        vs, tris = evald(o)
        sf = [t for t in tris if all(is_skirt[i] for i in t)]
        lf = [t for t in tris if all(is_leg[i] for i in t)]
        tf = [t for t in tris if all(is_torso[i] for i in t)]
        af = [t for t in tris if all(is_arm[i] for i in t)]
        hf = [t for t in tris if all(is_hair[i] for i in t)]

        rec = {
            "pose": tag, "watch": watch,
            "skirt_leg": pairs(vs, sf, lf), "skirt_torso": pairs(vs, sf, tf),
            "skirt_self": self_pairs(vs, sf),
            "arm_self": self_pairs(vs, af), "arm_torso": pairs(vs, af, tf),
            "hair_self": self_pairs(vs, hf), "head_torso": pairs(vs, hf, tf),
            "leg_top_z": round(max(vs[i].z for i in legs_upper), 3),
            "sole_min": round(min(min(vs[i].z for i in legs_v if vs[i].y > 0),
                                  min(vs[i].z for i in legs_v if vs[i].y < 0)), 3),
            # 膝下被骨盆认领的点：§11.39 修掉 305 → 0，这一行是回归哨
            "rogue": sum(1 for i in boot_v if dom[i].startswith("DEF-pelvis")),
        }
        # 裙撕裂边拉伸（动作下裙壳的表现）
        dmax = 0.0
        for a, b in skirt_tear:
            dmax = max(dmax, abs((vs[a] - vs[b]).length - L0[(a, b)]))
        rec["skirt_tear_mm"] = round(dmax * 1000, 2)
        gap = 9.9
        # 只拿裙檐以上的裙面（腰口那一圈恒定 16.8mm，混进来会把余量压成常数）
        sf_low = [t for t in sf if sum(vs[i].z for i in t) / 3 < 0.49] or sf
        if sf_low:
            bS = BVHTree.FromPolygons([tuple(v) for v in vs], sf_low, all_triangles=True)
            for i in thigh_hi:
                loc, nor, idx, dist = bS.find_nearest(vs[i])
                if loc is not None:
                    gap = min(gap, dist)
        rec["leg_gap_UNPROVEN"] = round(gap * 1000, 2)   # 跨 20 档恒 16.83mm：量的是腰口那圈恒距，余量口径没成立，不进判据
        # 靴筒拉伸：膝下腿点相邻边（粗糙口径：只取撕裂边里的腿壳边）
        boot_edges = [e for e, n in cnt.items() if n == 1 and all(is_leg[i] and rest[i].z < Z_HIP - 0.20 for i in e)]
        bmax = 0.0
        for a, b in boot_edges:
            bmax = max(bmax, abs((vs[a] - vs[b]).length - (rest[a] - rest[b]).length))
        rec["boot_tear_mm"] = round(bmax * 1000, 2)
        rec["boot_tear_edges"] = len(boot_edges)
        if render:
            shot(tag, vs)
        rows.append(rec)
        print("DIAG " + json.dumps(rec, ensure_ascii=False))
        for name, deg, axis in acts:
            b = ENDMAP.get(name)
            if not b:
                continue
            d = (ao.matrix_world @ ao.pose.bones[b].matrix).to_translation() - END0[b]
            print("  AXIS_CHECK %-14s %-16s %+5.0f° → %s 位移 (x %+.0f, y %+.0f, z %+.0f)mm" % (
                tag, name, deg, b, d.x * 1000, d.y * 1000, d.z * 1000))
        if tag == "T":
            base = rec

    # 归因不靠人工 watch 表：逐项跟 T 比，翻了就按「该指标的物理归属」指认部位。
    # watch 表之所以废掉：SPINE_TW20 里我手写的是「裙不用看」，而腰口正是在那里翻的。
    TH = {"skirt_leg": 0, "skirt_torso": 0, "skirt_self": 1, "arm_self": 2, "arm_torso": 0,
          "hair_self": 5, "head_torso": 0, "leg_top_z": 0.005, "rogue": 0,
          "skirt_tear_mm": 0.5, "boot_tear_mm": 0.5, "sole_min": 0.002}
    OWN = {"skirt_leg": ("SKIRT×LEG", "裙面被腿顶穿/嵌进"), "skirt_torso": ("SKIRT×TORSO", "腰口嵌合对数变化（裙只挂骨盆）"),
           "skirt_self": ("SKIRT", "裙壳自交"), "skirt_tear_mm": ("SKIRT", "裙撕裂边被拉大"),
           "arm_self": ("ARM", "袖壳自交（袖山/肘环）"), "arm_torso": ("ARM×TORSO", "腋下袖壳扎进躯干"),
           "hair_self": ("HEAD/HAIR", "发丝自交"), "head_torso": ("HEAD/HAIR", "头发扫进躯干"),
           "leg_top_z": ("LEG", "腿顶面爬高（逼近裙腔上界）"), "rogue": ("LEG", "膝下顶点被骨盆认领"),
           "boot_tear_mm": ("LEG/BOOT", "靴筒撕裂边被拉大"), "sole_min": ("LEG/FOOT", "脚掌离地/入地")}
    print("---- DIFF vs T ----")
    for r in rows[1:]:
        hits = []
        for k, th in TH.items():
            d = r[k] - base[k]
            if k == "sole_min":
                if d < -th:
                    hits.append("%s %+.3f→%+.3f %s" % (OWN[k][0], base[k], r[k], OWN[k][1]))
                continue
            if abs(d) > th:
                hits.append("%s %s→%s %s" % (OWN[k][0], base[k], r[k], OWN[k][1]))
        print("DIFF %-14s %s" % (r["pose"], "｜".join(hits) if hits else "全项守恒"))

    if outdir:
        p = pathlib.Path(outdir)
        p.mkdir(parents=True, exist_ok=True)
        (p / "diag_suite.json").write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1))
        print("JSON", p / "diag_suite.json")


if __name__ == "__main__":
    main()
