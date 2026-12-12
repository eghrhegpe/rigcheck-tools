# -*- coding: utf-8 -*-
"""绑定体检（ADR-009 §二十.69）：补齐 §二十.68 列出的五项外部口径。

对照来源（都是公版做法，不是自创）：
- 体重权重三数：每顶点权重和=1、影响数≤4、无未加权顶点；
- 形变验收：关节最大角度旋转，**区域体积下降 >5% 判不合格**；
- 导出前体检：断链约束（目标骨/对象缺失）、孤儿 DEF 骨、无对应骨的顶点组；
- 剪影：三视角投影比对，只做目检口径（数值版给占比，不做像素级判据）。

纯函数部分（weights_stats / volume_ratio / health_issues / mask_diff）不依赖 bpy，便于单测；
bpy 适配在默认导出函数里按需 import。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引


INF_MAX = 4            # 影响骨数上限
SUM_TOL = 1e-3         # 权重和容差
VOL_DROP = 0.05        # 体积下降阈值（5%）
MASK_DIFF = 0.02       # 剪影占格差异阈值（2%），只报不判死


def weights_stats(rows):
    """rows: [{sum: 权重和, n: 影响骨数}] → 三数体检结果。"""
    bad_sum = [r for r in rows if abs(r["sum"] - 1.0) > SUM_TOL]
    too_many = [r for r in rows if r["n"] > INF_MAX]
    unweighted = [r for r in rows if r["n"] == 0 or r["sum"] <= SUM_TOL]
    return {
        "n": len(rows),
        "max_influences": max((r["n"] for r in rows), default=0),
        "unweighted": len(unweighted),
        "sum_bad": len(bad_sum),
        "over_influence": len(too_many),
        "ok": not (unweighted or bad_sum or too_many),
    }


def volume_ratio(rest_box, pose_box):
    """两个**整体**包围盒 → (体积, 保留率)。box=(xmin,xmax,ymin,ymax,zmin,zmax)。

    注意：只适用于整体网格。拿肢体区域算会失真——膝弯 130° 时区域包围盒体积涨 4–5 倍，
    那不是体积暴涨，是包围盒跟着旋转放大了（实测 keep 5.298 / 4.381，纯噪声）。
    肢体段用 `spread_ratio`（旋转不变）。
    """
    def vol(b):
        return max(0.0, (b[1] - b[0]) * (b[3] - b[2]) * (b[5] - b[4]))
    v0, v1 = vol(rest_box), vol(pose_box)
    if v0 <= 0:
        return None, None
    return v1 / v0, (v0 - v1) / v0      # 保留率, 下降比例


def spread_ratio(rest_points, pose_points):
    """旋转不变的「体积代理」：点云到质心的 RMS 距离之比。

    刚性旋转/平移后比值不变；局部被捏扁/塌陷时比值下降。肢体段体积保留用它，
    包围盒体积只用于整体网格。
    """
    def rms(pts):
        n = len(pts)
        if n == 0:
            return 0.0
        cx = sum(p[0] for p in pts) / n
        cy = sum(p[1] for p in pts) / n
        cz = sum(p[2] for p in pts) / n
        return (sum((p[0] - cx) ** 2 + (p[1] - cy) ** 2 + (p[2] - cz) ** 2 for p in pts) / n) ** 0.5
    r0, r1 = rms(rest_points), rms(pose_points)
    if r0 <= 0:
        return None
    return r1 / r0


def health_issues(bones, constraint_refs, vgroup_names, used_group_names):
    """骨架体检。

    bones: 骨架骨名集合
    constraint_refs: [(owner_bone, target_obj_or_None, subtarget_or_empty)]
    vgroup_names: 网格顶点组名集合
    used_group_names: 至少被一个顶点用到（权重>0）的组名集合
    返回 {broken_constraints, orphan_def, stray_groups, ok}
    """
    broken = [(o, t, s) for (o, t, s) in constraint_refs if s and s not in bones]
    orphan = sorted(n for n in bones if n.startswith("DEF-") and n not in used_group_names)
    stray = sorted(n for n in vgroup_names if n not in bones and not is_aux_group(n))
    # 顶点组存在但从未被用：也算死权重。但控制骨（センター/グルーブ/両目/ＩＫ 等）
    # 本来就不带权重，按名字排除，否则一份干净的 MMD 模型会报 23 个假死组（ADR §二十.79）
    targets = {s for (_, _, s) in constraint_refs if s}
    dead_groups = sorted(n for n in vgroup_names
                         if n not in used_group_names
                         and not is_aux_group(n)
                         and not is_control_name(n)
                         and n not in targets)
    severe = [n for n in orphan if not is_secondary_name(n)]
    return {"broken_constraints": broken, "orphan_def": orphan, "orphan_def_severe": severe,
            "stray_groups": stray, "dead_groups": dead_groups,
            "ok": not (broken or severe or stray)}


def mask_diff(mask_a, mask_b):
    """两张遮挡掩码（0/1 列表）→ 差异占格比例。只用于三视角剪影视检。"""
    if len(mask_a) != len(mask_b):
        raise ValueError("掩码尺寸不一致")
    a = sum(1 for v in mask_a if v)
    b = sum(1 for v in mask_b if v)
    if a == 0 and b == 0:
        return 0.0
    xor = sum(1 for x, y in zip(mask_a, mask_b) if bool(x) != bool(y))
    union = sum(1 for x, y in zip(mask_a, mask_b) if x or y)
    return xor / union if union else 0.0


def silhouette_grid(points, size=64, axes=(0, 2)):
    """把顶点正交投影到 size×size 的占位网格（axes 指定两个世界轴）。"""
    if not points:
        return [0] * (size * size)
    xs = [p[axes[0]] for p in points]
    ys = [p[axes[1]] for p in points]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    sx = (size - 1) / (x1 - x0) if x1 > x0 else 0
    sy = (size - 1) / (y1 - y0) if y1 > y0 else 0
    g = [0] * (size * size)
    for x, y in zip(xs, ys):
        i = int((x - x0) * sx)
        j = int((y - y0) * sy)
        g[j * size + i] = 1
    return g


def region_box(points):
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    zs = [p[2] for p in points]
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


# ---------------- bpy 适配 ----------------

AUX_GROUP_PREFIXES = ("mmd_edge_scale", "mmd_vertex_order", "mmd_", "WGT-", "_aux", "aux_")
SECONDARY_RE = r"(brow|ear|chin|eye|face|hair|ribbon|skirt|cloth|acc|breast|chest|tail|wing|skirt)"
CONTROL_NAME_RE = r"(センター|グルーブ|両目|調整|ＩＫ|IK$|IK\.|親$|親\.|master|root|physics|dummy|コントロール)"


def is_aux_group(name):
    return name.startswith(AUX_GROUP_PREFIXES)


def is_secondary_name(name):
    """眉/耳/下巴/眼/发/裙/胸 这类次级骨：没权重属常见，直接报孤儿会把它们全算成断链。"""
    import re
    return bool(re.search(SECONDARY_RE, name, re.I))


def is_control_name(name):
    import re
    return bool(re.search(CONTROL_NAME_RE, name, re.I))


def mesh_weights(mesh, rig=None, skip=AUX_GROUP_PREFIXES):
    """读网格权重三数（可直接喂 weights_stats）。

    rig 给了就只统计「名字能对上 deform 骨」的组——否则 mmd_tools 这类导入器
    加的辅助组（mmd_edge_scale 恒 1.0、mmd_vertex_order 恒 0）会被算成第 5/6 个
    影响骨、并把权重和抬到 2.0–3.0，让一份干净的参考模型 100% 判 sum_bad。
    """
    rows = []
    bones = {b.name for b in rig.data.bones} if rig is not None else None
    for v in mesh.data.vertices:
        gs = []
        for g in v.groups:
            if g.weight <= 0:
                continue
            gn = mesh.vertex_groups[g.group].name
            if bones is not None and gn not in bones:
                continue
            if skip and gn.startswith(skip):
                continue
            gs.append(g)
        rows.append({"sum": sum(g.weight for g in gs), "n": len(gs)})
    return rows


def scan(rig, mesh):
    """单网格版扫描。**多网格资产必须用 `scan_all`**——按单网格算会把「只在别的部件上用到」的骨误判成孤儿。

    实测踩过：`congyu_tpose_p2_bind` 46 个部件，按最大网格扫出 24 根「结构性孤儿」，
    并到全文件却全都有权重（`DEF-foot.L` 在另 334 个顶点上有权），纯属口径假阳性。
    """
    return scan_all(rig, [mesh])


def scan_all(rig, meshes):
    """断链约束 / 孤儿 DEF / 无对应骨顶点组，按**全文件所有蒙皮网格的并集**算。"""
    bones = {b.name for b in rig.data.bones}
    refs = []
    for pb in rig.pose.bones:
        for c in pb.constraints:
            tgt = getattr(c, "target", None)
            refs.append((pb.name, tgt.name if tgt else None, getattr(c, "subtarget", "") or ""))
    used = set()
    for mesh in meshes:
        for v in mesh.data.vertices:
            for g in v.groups:
                if g.weight > 0:
                    used.add(mesh.vertex_groups[g.group].name)
    return health_issues(bones, refs, {g.name for g in mesh.vertex_groups}, used)


def limb_points(rig, mesh, bones, min_weight=0.5):
    """取权重主要落在给定骨组（可前缀）上的顶点世界坐标。"""
    gi = {g.name: g.index for g in mesh.vertex_groups}
    idx = {gi[n] for n in gi if any(n == b or n.startswith(b) for b in bones)}
    pts = []
    for v in mesh.data.vertices:
        w = sum(g.weight for g in v.groups if g.group in idx)
        if w >= min_weight:
            pts.append(tuple((mesh.matrix_world @ v.co)))
    return pts


def posed_points(mesh):
    """当前求值网格的顶点世界坐标（调用前先摆好姿势 + 更新 depsgraph）。"""
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = mesh.evaluated_get(dg)
    me = ev.to_mesh()
    pts = [tuple((mesh.matrix_world @ v.co)) for v in me.vertices]
    ev.to_mesh_clear()
    return pts


def silhouette_compare(points_rest, points_pose, size=64):
    """三视角（正/侧/背 → (0,2)/(1,2)/(0,2) 取反）占格差异。"""
    views = {"front": (0, 2), "side": (1, 2)}
    out = {}
    for name, axes in views.items():
        a = silhouette_grid(points_rest, size, axes)
        b = silhouette_grid(points_pose, size, axes)
        out[name] = round(mask_diff(a, b), 4)
    return out

# 资产先天不支持的 DEF：米特手（palm/f_/thumb/toe）、纯贴图脸（brow/lid/ear/nose/lip/jaw/chin/forehead/cheek/tongue/teeth）、
# 平胸/短发时无几何可形变的 breast/head。这些无权重属正常，按能力白名单豁免。
CAPABILITY_PREFIXES = (
    "DEF-f_", "DEF-thumb", "DEF-palm", "DEF-toe",
    "DEF-brow", "DEF-lid", "DEF-ear", "DEF-nose", "DEF-lip", "DEF-jaw",
    "DEF-chin", "DEF-forehead", "DEF-cheek", "DEF-tongue", "DEF-teeth",
    "DEF-breast", "DEF-head",
)
# 注意：`DEF-hand` 不在白名单里。手必须形变——小春两件手/前臂权重为 0，曾被
# 「DEF-hand 属于能力豁免」这条错误放过（45 根孤儿全被归成能力豁免），实测手指/手掌
# 可以豁免，手腕以下必须有权重。


def classify_orphans(orphan_names, whitelist=CAPABILITY_PREFIXES):
    """把无权重 DEF 分成「资产先天不支持」与「结构性缺失」两类。

    前者（手指/手掌/脚趾/面部/胸部）在合并手掌 + 贴图脸的资产里注定不形变，可豁免；
    后者（spine/thigh/shin/upper_arm/shoulder/foot/hair 等）说明权重没铺到该铺的骨，
    是必须修的真问题——白名单绝不能顺手放过它们。
    """
    cap, structural = [], []
    for n in orphan_names:
        (cap if any(n.startswith(p) for p in whitelist) else structural).append(n)
    return {"capability": sorted(cap), "structural": sorted(structural),
            "ok": not structural}

FK_PROP_RE = r"^(IK_FK|FK_IK|IKFK)(\..*)?$"


def is_fk_prop(name):
    """判断一个自定义属性是不是「IK/FK 切换开关」（rigify 里挂在肢体控制骨上，值 0=IK、1=FK）。"""
    import re
    return bool(re.match(FK_PROP_RE, name, re.I))


def find_fk_switches(rig):
    """收集 rig 与各 pose bone 上的 IK/FK 开关：[(owner_name, prop, value)]。"""
    out = []
    for owner_name, owner in _fk_owners(rig):
        for k in owner.keys():
            if is_fk_prop(k):
                out.append((owner_name, k, float(owner[k])))
    return out


def _fk_owners(rig):
    owners = [("<rig>", rig)]
    for pb in rig.pose.bones:
        owners.append((pb.name, pb))
    return owners


def force_fk(rig):
    """把全部 IK/FK 开关置 1（FK），返回可回滚的 [(owner_name, prop, old)]。

    为什么要前置：`IK_FK=0` 时 FK 骨的旋转被 IK 解覆盖，探针会读到「位移 0.0mm」，
    误判成「骨没接上/蒙皮死了」。§二十.66 那次全套误判就是这么来的。
    """
    tokens = []
    owners = dict(_fk_owners(rig))
    for owner_name, prop, val in find_fk_switches(rig):
        if abs(val - 1.0) > 1e-6:
            tokens.append((owner_name, prop, val))
            owners[owner_name][prop] = 1.0
    return tokens


def settle():
    """两次 frame_set + 更新视图层：改完约束/开关后必须这么求值，否则拿到旧 pose。

    §二十.72（静音事故）、§二十.77（113.78mm 伪影）、本轮（force_ik 后 r0 仍是 FK pose）
    是同一个病：改状态后只调一次 view_layer.update()。
    """
    import bpy
    sc = bpy.context.scene
    sc.frame_set(sc.frame_current)
    sc.frame_set(sc.frame_current)
    bpy.context.view_layer.update()


def force_ik(rig):
    """把全部 IK/FK 开关置 0（IK），返回可回滚的 [(owner_name, prop, old)]。

    跟手探针必须在 IK 模式下测：`IK_FK=1` 时 `foot_ik.L` 只摆控制器不动蒙皮，
    实测会读到「骨移 40.0 / 蒙皮 0.0 / ratio 0.0」，被误判成脚部死绑（26 件里 6 件）。
    """
    tokens = []
    owners = dict(_fk_owners(rig))
    for owner_name, prop, val in find_fk_switches(rig):
        if abs(val - 0.0) > 1e-6:
            tokens.append((owner_name, prop, val))
            owners[owner_name][prop] = 0.0
    return tokens


def restore_fk(rig, tokens):
    owners = dict(_fk_owners(rig))
    for owner_name, prop, old in tokens:
        owners[owner_name][prop] = old


def activity_probe(rig, meshes, bone, deg=40, frame=None, force=True, compare=False):
    """测「转这根骨会不会真的动蒙皮」，返回 dict。

    - 先读 IK/FK 开关；force=True 时置 FK 并在结束时回滚；
    - 用两次 frame_set + dg.update 取形变（一次会读到旧求值）；
    - 返回 base/posed/delta(mm)、fk_switches、forced、dead。
    """
    import bpy, math

    scene = bpy.context.scene
    if frame is not None:
        scene.frame_set(frame)
    scene.frame_set(scene.frame_current)
    bpy.context.view_layer.update()

    switches = find_fk_switches(rig)
    tokens = force_fk(rig) if force else []
    bpy.context.view_layer.update()

    pb = rig.pose.bones.get(bone)
    if pb is None:
        if tokens:
            restore_fk(rig, tokens)
        return {"bone": bone, "error": "no bone", "fk_switches": switches}

    mode = pb.rotation_mode
    old = (pb.location[:], pb.rotation_quaternion[:], pb.rotation_euler[:], pb.scale[:])

    def snap():
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        mx = 0.0
        for m in meshes:
            ev = m.evaluated_get(dg)
            me = ev.to_mesh()
            for i, v in enumerate(me.vertices):
                mx = max(mx, (v.co - m.data.vertices[i].co).length * 1000.0)
            ev.to_mesh_clear()
        return mx

    base = snap()
    pb.rotation_mode = 'QUATERNION'
    a = math.radians(deg / 2.0)
    pb.rotation_quaternion = (math.cos(a), math.sin(a), 0.0, 0.0)
    bpy.context.view_layer.update()
    posed = snap()

    pb.rotation_mode = mode
    pb.location, pb.rotation_quaternion, pb.rotation_euler, pb.scale = old
    if tokens:
        restore_fk(rig, tokens)
    bpy.context.view_layer.update()
    delta = abs(posed - base)
    out = {"bone": bone, "base": round(base, 1), "posed": round(posed, 1),
           "delta": round(delta, 1), "fk_switches": switches, "forced": len(tokens),
           "dead": delta < 2.0}
    if compare and switches and any(abs(v - 1.0) > 1e-6 for _, _, v in switches):
        # 再测一次「不强制 FK」，用来判断 IK 是否在掩盖真实运动
        out["ik_only"] = activity_probe(rig, meshes, bone, deg=deg, frame=frame, force=False, compare=False)
        ratio = out["delta"] / max(out["ik_only"]["delta"], 1e-6)
        out["masked_by_ik"] = ratio > 2.0
        out["ratio"] = round(min(ratio, 999.0), 2)
    return out


IK_SAMPLE_STEP = 5


def _ik_chains(rig):
    """收集启用中的 IK 约束及其链：[(约束所在骨, 目标世界点函数, 链骨列表)]。

    链骨列表从约束所在骨向上数 `chain_count` 根（含自身），用于算「链总长」。
    """
    import bpy

    out = []
    for pb in rig.pose.bones:
        for c in pb.constraints:
            if c.type != "IK" or not c.target:
                continue
            if getattr(c, "influence", 1.0) < 0.5:
                continue
            chain = [pb]
            n = int(getattr(c, "chain_count", 3) or 3)
            cur = pb
            for _ in range(n - 1):
                cur = cur.parent
                if cur is None:
                    break
                chain.append(cur)

            def target_point(c=c):
                tgt = c.target
                if c.subtarget and getattr(tgt, "pose", None) and c.subtarget in tgt.pose.bones:
                    # Blender 的 IK 把链尖对齐到目标骨的 head（不是 tail），用 tail 会多算一节骨长
                    return tgt.matrix_world @ tgt.pose.bones[c.subtarget].head
                return tgt.matrix_world.translation

            out.append((pb, target_point, chain))
    return out


def ik_reach_check(rig, frames=None, step=IK_SAMPLE_STEP, warn_ratio=1.05):
    """逐帧量「IK 链够不够得着目标」，返回每条约束的峰值缺口。

    口径：required = 链根 head 到目标 tail 的实际距离（逐帧随动画变）；
    available = 链上各骨 rest 长度之和。required > available 时链必须被拉长，
    缺口 mm 就是「动画要求超出骨架可达范围」的量。与 use_stretch 无关，
    因此 stretch 打开时肉眼看不到、但动画其实在硬拽。
    """
    import bpy, math

    scene = bpy.context.scene
    prev = scene.frame_current
    chains = _ik_chains(rig)
    if frames is None:
        a, b = scene.frame_start, scene.frame_end
        frames = list(range(a, b + 1, max(1, step))) or [a]

    out = []
    for pb, target_point, chain in chains:
        avail = sum(p.bone.length for p in chain) * 1000.0
        peak = {"required": 0.0, "gap": -1e9, "frame": prev, "ratio": 0.0}
        for fr in frames:
            scene.frame_set(fr)
            scene.frame_set(fr)
            bpy.context.view_layer.update()
            root_head = rig.matrix_world @ chain[-1].head
            req = (target_point() - root_head).length * 1000.0
            ratio = req / max(avail, 1e-6)
            gap = req - avail
            if ratio > peak["ratio"]:
                peak = {"required": round(req, 1), "gap": round(gap, 1),
                        "frame": fr, "ratio": round(ratio, 3)}
        out.append({"bone": pb.name, "chain": [p.name for p in chain],
                    "available_mm": round(avail, 1),
                    "required_mm": peak["required"], "gap_mm": peak["gap"],
                    "ratio": peak["ratio"], "frame": peak["frame"],
                    "ok": peak["ratio"] <= warn_ratio})
    scene.frame_set(prev)
    return out


def follow_probe(rig, mesh, target_bone, region_names, delta=0.04, axis=2, min_weight=0.2,
                 ensure_ik=True):
    """「跟手」探针：挪目标骨 delta 后，量蒙皮实际走了多少，并按**目标骨自身位移**折算。

    旧口径假定目标骨位移恒等于 40mm（局部轴 +delta），对 rigify 的 foot_ik 成立，
    对 MMD 的 `足ＩＫ`（受父级/DAMPED_TRACK 牵连）不成立——参照模型 p50 恰好 40、
    p90 却 95.7，p99 拉伸被放大成 1.301（ADR §二十.78 待改项）。
    这里 ratio = 蒙皮中位位移 / 目标骨 head 实际位移，任何骨架都能对齐口径。
    """
    import bpy, math

    tokens = force_ik(rig) if ensure_ik else []
    settle()
    pb = rig.pose.bones[target_bone]
    base = pb.location[:]
    rest = pb.head.copy()
    pidx = {i for i, v in enumerate(mesh.data.vertices)
            if any(mesh.vertex_groups[g.group].name in region_names and g.weight >= min_weight
                   for g in v.groups)}

    def snap():
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        ev = mesh.evaluated_get(dg)
        me = ev.to_mesh()
        out = [tuple(v.co) for v in me.vertices]
        ev.to_mesh_clear()
        return out

    r0 = snap()
    loc = list(base)
    loc[axis] += delta
    pb.location = loc
    settle()
    bone_move = (pb.head - rest).length * 1000.0
    p0 = snap()
    pb.location = base
    if tokens:
        restore_fk(rig, tokens)
    settle()

    dz = sorted(math.dist(r0[i], p0[i]) * 1000 for i in pidx) or [0.0]
    rr = []
    for e in mesh.data.edges:
        x, y = e.vertices
        if x in pidx and y in pidx:
            l0 = math.dist(r0[x], r0[y])
            if l0 > 1e-5:
                rr.append(math.dist(p0[x], p0[y]) / l0)
    rr.sort()
    p50 = dz[len(dz) // 2]
    return {"bone": target_bone, "bone_move_mm": round(bone_move, 1),
            "skin_p50_mm": round(p50, 1), "skin_p90_mm": round(dz[int(len(dz) * 0.9)], 1),
            "ratio": round(p50 / bone_move, 3) if bone_move > 1e-6 else 0.0,
            "stretch_p99": round(rr[int(len(rr) * 0.99)], 3) if rr else 0.0,
            "stretch_max": round(rr[-1], 3) if rr else 0.0,
            "verts": len(pidx), "edges": len(rr), "forced_ik": len(tokens)}


def rigid_follow_probe(rig, mesh, target_bone, region_names, delta=0.04, axis=2,
                       min_weight=0.2, ensure_ik=True):
    """跟手判据（v2）：整只脚应**刚性**跟着目标走，因此量「刚性拟合残差」而不是位移比。

    为什么要换：IK 只约束位置不约束朝向，挪目标 40mm 会让脚骨转，趾尖在 200mm 力臂上
    扫出 265mm（`lian_tri_atlas_animated` 实测 ratio 6.636）。位移比因此不可用；
    真正要看的是「脚这块蒙皮有没有被撕开/缩扁」——即 Kabsch 拟合后的残差。
    """
    import bpy, math

    tokens = force_ik(rig) if ensure_ik else []
    settle()
    pidx = [i for i, v in enumerate(mesh.data.vertices)
            if any(mesh.vertex_groups[g.group].name in region_names and g.weight >= min_weight
                   for g in v.groups)]

    def snap():
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        ev = mesh.evaluated_get(dg)
        me = ev.to_mesh()
        out = [tuple(v.co) for v in me.vertices]
        ev.to_mesh_clear()
        return out

    r0 = snap()
    pb = rig.pose.bones[target_bone]
    base = pb.location[:]
    loc = list(base)
    loc[axis] += delta
    pb.location = loc
    settle()
    p0 = snap()
    pb.location = base
    if tokens:
        restore_fk(rig, tokens)
    settle()

    import numpy as np
    a = np.array([r0[i] for i in pidx], dtype=np.float64)
    b = np.array([p0[i] for i in pidx], dtype=np.float64)
    if len(a) < 4:
        return {"bone": target_bone, "verts": len(a), "error": "region too small"}
    ca, cb = a.mean(0), b.mean(0)
    H = (a - ca).T @ (b - cb)
    u, s, vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    R = vt.T @ np.diag([1, 1, d]) @ u.T
    fit = (R @ (a - ca).T).T + cb
    resid = np.linalg.norm(b - fit, axis=1) * 1000.0
    ang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(R) - 1) / 2))))

    def q(p):
        v = np.percentile(resid, p)
        return round(float(v), 2)

    return {"bone": target_bone, "verts": int(len(a)), "forced_ik": len(tokens),
            "centroid_mm": [round(float(x), 1) for x in (cb - ca) * 1000],
            "rotation_deg": round(ang, 1),
            "resid_rms": round(float(np.sqrt((resid ** 2).mean())), 2),
            "resid_p95": q(95), "resid_p99": q(99), "resid_max": round(float(resid.max()), 2),
            "rigid": bool(q(99) <= 3.0)}
