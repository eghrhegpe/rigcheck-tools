"""hair_cloth_ref.py — 发梢参考轨：同一低头动作下，刚性 / VRM 弹簧 / Cloth 三条轨迹

    blender -b --factory-startup -P hair_cloth_ref.py -- <blend> --mode rigid|spring|cloth \
        [--frames 200] [--out <json>] [--torso tripo_part_4]

为什么要 Cloth 这条：spring 参数（stiffness/drag/gravity）一直是拍的。
Cloth 是"衣物级"真解算（发根 pin、身体碰撞），可以当**物理参考轨**标定 spring 参数。
它不进交付——Cloth 出的是顶点缓存，引擎吃不了；只用来读"该滞后多少、回摆几次"。

口径：三条轨跑同一条 Head 0→45° 阶跃（帧 1–20 静止 settle，帧 30 到位，保持到末尾），
逐帧记录同一个发梢顶点（hairB 末段权重最大的最低顶点）的世界坐标。
"""
import json
import math
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def arg(name, default=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if name in argv:
        i = argv.index(name)
        return argv[i + 1] if i + 1 < len(argv) else default
    return default


def key_head(arm, deg, f0=1, f1=20, f2=30, fend=200):
    """帧 1–20 静止，帧 30 到 deg，保持到 fend。"""
    pb = arm.pose.bones["Head"]
    pb.rotation_mode = "XYZ"
    for f, v in ((f0, 0.0), (f1, 0.0), (f2, deg), (fend, deg)):
        pb.rotation_euler[0] = math.radians(v)
        pb.keyframe_insert("rotation_euler", index=0, frame=f)


def pick_tip(hair):
    """发梢顶点：**大碎片**（≥200 顶点，真发束）里 z 最低、且带 hairB 权重的那个。

    不能随便挑"hairB_04 权重最大的顶点"：发件是 813 个壳，其中大量 20 顶点的碎渣，
    挑到碎渣就量不到真实发梢（实测那片整片只有 20 顶点、无根，会自由落体）。
    """
    me = hair.data
    par = list(range(len(me.vertices)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for e in me.edges:
        a, b = find(e.vertices[0]), find(e.vertices[1])
        if a != b:
            par[a] = b
    comps = {}
    for i in range(len(me.vertices)):
        comps.setdefault(find(i), []).append(i)
    big = [v for v in comps.values() if len(v) >= 200]
    bn = {vg.name: vg.index for vg in hair.vertex_groups}
    hb = set(bn[n] for n in bn if n.startswith("hairB"))
    cand = []
    for idxs in big:
        for i in idxs:
            if any(g.group in hb for g in me.vertices[i].groups):
                cand.append(i)
    if not cand:
        cand = [i for idxs in big for i in idxs] or list(range(len(me.vertices)))
    return min(cand, key=lambda i: (hair.matrix_world @ me.vertices[i].co).z)
    names = {vg.name: vg.index for vg in hair.vertex_groups}
    want = [names[n] for n in names if n.startswith("hairB_0") and n.endswith("4")]
    if not want:
        want = [names[n] for n in names if n.startswith("hairB")]
    best, best_w = None, -1.0
    for v in hair.data.vertices:
        for g in v.groups:
            if g.group in want and g.weight > best_w:
                best, best_w = v.index, g.weight
    if best is None:
        best = min(range(len(hair.data.vertices)), key=lambda i: hair.data.vertices[i].co.z)
    return best


def main():
    src = sys.argv[sys.argv.index("--") + 1]
    mode = arg("--mode", "rigid")
    frames = int(arg("--frames", "200"))
    costume = arg("--torso", "tripo_part_4")
    out = arg("--out", "/tmp/lian/cloth_ref_%s.json" % mode)

    if mode in ("spring", "cloth"):
        import addon_utils
        addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=src)
    sc = bpy.context.scene
    arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    hair = bpy.data.objects["tripo_part_0"]
    tip = pick_tip(hair)
    print("REF mode=%s tip_vertex=%d frames=%d" % (mode, tip, frames))

    key_head(arm, 45.0, fend=frames)

    if mode == "spring":
        sb = arm.data.vrm_addon_extension.spring_bone1
        if not len(sb.springs):
            print("REF_FAIL blend 里没有 spring 链")
            return 2
        sb.enable_animation = True

    if mode == "cloth":
        # 发根 pin：按 Head 权重（发束 u<0.10 全 Head，斜坡到 0.22）——
        # 不能用"z 最高那圈"：发件是 813 个互不相连的壳，没被 pin 到的束会整条掉下来
        # （实测 tip 从 z 0.67 掉到 −22）。
        gi = hair.vertex_groups["Head"].index if "Head" in hair.vertex_groups else -1
        pin_ids = []
        for v in hair.data.vertices:
            for g in v.groups:
                if g.group == gi and g.weight >= 0.5:
                    pin_ids.append(v.index)
                    break
        # 兜底：发件是 813 个互不相连的壳，很多碎片根本没有 Head 权重顶点
        # （实测被跟踪的那片只有 20 顶点、0 个 pin，整片自由落体到 z −21）。
        # 每个连通块若一个 pin 都没有，就把它最靠上的顶点 pin 住。
        me0 = hair.data
        par = list(range(len(me0.vertices)))

        def _find(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x
        for e in me0.edges:
            a, b = _find(e.vertices[0]), _find(e.vertices[1])
            if a != b:
                par[a] = b
        comps = {}
        for i in range(len(me0.vertices)):
            comps.setdefault(_find(i), []).append(i)
        pinset = set(pin_ids)
        added = 0
        for root, idxs in comps.items():
            if any(i in pinset for i in idxs):
                continue
            top = max(idxs, key=lambda i: (hair.matrix_world @ me0.vertices[i].co).z)
            pinset.add(top)
            added += 1
        pin_ids = sorted(pinset)
        print("REF cloth comps=%d 补根=%d" % (len(comps), added))
        vg = hair.vertex_groups.new(name="PIN_ROOT")
        vg.add(pin_ids, 1.0, "REPLACE")
        print("REF cloth pin=%d/%d" % (len(pin_ids), len(hair.data.vertices)))

        cl = hair.modifiers.new("Cloth", "CLOTH")
        s = cl.settings
        s.quality = 5
        s.mass = 0.3
        s.air_damping = 1.0
        s.tension_stiffness = 15.0
        s.compression_stiffness = 15.0
        s.shear_stiffness = 5.0
        s.bending_stiffness = 0.5
        s.tension_damping = 5.0
        s.compression_damping = 5.0
        s.bending_damping = 0.5
        s.vertex_group_mass = "PIN_ROOT"
        s.pin_stiffness = 1.0
        cs = cl.collision_settings
        cs.use_collision = True
        cs.distance_min = 0.004
        cs.use_self_collision = False   # 先关：自碰撞让 8.6k 顶点×200 帧跑不完
        cs.collision_quality = 2
        # 身体件加碰撞
        for o in bpy.data.objects:
            if o.type != "MESH" or o.name == hair.name or o.name.startswith("mark_"):
                continue
            if not o.name.startswith(("tripo_part_3", "tripo_part_4", "tripo_part_16")):
                continue
            m = o.modifiers.new("Collision", "COLLISION")
            m.settings.damping = 0.5
            m.settings.thickness_outer = 0.002

    # 逐帧推进，记录发梢（评估后的网格）
    traj = []
    dg = bpy.context.evaluated_depsgraph_get()
    for f in range(1, frames + 1):
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        ev = hair.evaluated_get(dg)
        me = ev.to_mesh()
        p = hair.matrix_world @ me.vertices[tip].co
        traj.append([f, round(p.x, 5), round(p.y, 5), round(p.z, 5)])
        ev.to_mesh_clear()
        if f % 25 == 0:
            print("REF frame %d p=(%.3f,%.3f,%.3f)" % (f, p.x, p.y, p.z))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        json.dump({"mode": mode, "tip": tip, "traj": traj}, fh)
    print("REF_SAVED", out, len(traj))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
