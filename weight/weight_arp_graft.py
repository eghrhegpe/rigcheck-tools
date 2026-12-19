"""weight_arp_graft.py — 把 ARP 的自动权重「接回」自建 24 骨骨架。

ARP 实测（100-AUTORIG_TRIALS.md §6）结论是：单关节超线边 586，是自建 24 骨（1,674）的 1/3，
但导出 339 个 joint、310 个空组、11 骨/顶点，Unity 单 mesh 256 上限直接爆。
所以真正要问的不是「ARP 好不好」，而是「ARP 的好权重能不能装进我们的骨架」。

做法：不动网格、不动 ARP 的权重值，只换它们挂在哪根骨上。
  * ARP 的每根形变骨按「骨线段最近」映射到自建 24 骨之一（不靠名字，靠位置，
    ARP 的 arm_stretch / forearm_twist / thigh_twist 自然并进对应肢体主骨）；
  * 同一顶点上被合并的多根 ARP 骨权重相加，再裁到 4 骨并归一化
    （glTF 只有 4 个 slot，与其让导出器静默截断，不如自己裁完再归一）；
  * 骨架换成自建 24 骨，删掉 ARP 的 339 joint 控制器。

用法：
  blender -b --python _rigcheck/arp_graft.py -- \
      --arp legacy/lian_graft/_arp_lian.blend \
      --base "永不枯萎的世界与终焉之花-莲/生成基础建模/莲-50k-最终绑定.blend" \
      --out-blend legacy/lian_graft/_graft_lian.blend --out-glb legacy/lian_graft/_graft_lian.glb [--dry]

口径：只比单关节（16 语义关节 ±45°）。复合姿态跨骨架不可比，见 §六结论 3。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from core import cli
import sys
import traceback

import bpy
from infrastructure.registry import limits as LIM
from mathutils import Vector

HERE_ARGS = _argv()


arg = cli.opt_in(HERE_ARGS)


def log(msg):
    print(f"GRAFT|{msg}")


def seg_seg_dist(p1, q1, p2, q2):
    """两条线段的最短距离（Ericson, Real-Time Collision Detection 5.1.9 的退化版）。

    骨与骨之间用「线段距离」而不是「中点到中点」：ARP 的 twist 骨就长在主骨轴线上，
    中点距离会把它们判给相邻骨；线段距离才能把共轴的骨稳定归到同一根主骨。
    """
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = d1.dot(d1), d2.dot(d2), d2.dot(r)
    eps = 1e-12
    if a <= eps and e <= eps:
        return r.length
    if a <= eps:
        s, t = 0.0, min(max(f / e, 0.0), 1.0)
    else:
        c = d1.dot(r)
        if e <= eps:
            t, s = 0.0, min(max(-c / a, 0.0), 1.0)
        else:
            b = d1.dot(d2)
            denom = a * e - b * b
            s = min(max((b * f - c * e) / denom, 0.0), 1.0) if denom > eps else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                t, s = 0.0, min(max(-c / a, 0.0), 1.0)
            elif t > 1.0:
                t, s = 1.0, min(max((b - c) / a, 0.0), 1.0)
    return ((p1 + d1 * s) - (p2 + d2 * t)).length


def bone_segments(arm):
    """骨名 → 世界空间 (head, tail)。"""
    mw = arm.matrix_world
    return {b.name: (mw @ b.head_local, mw @ b.tail_local) for b in arm.data.bones}


def append_armature(blend_path):
    """从交付 blend 里只取骨架对象，不带网格。"""
    with bpy.data.libraries.load(blend_path, link=False) as (src, dst):
        dst.objects = list(src.objects)
    arms = [o for o in dst.objects if o and o.type == "ARMATURE"]
    for ob in dst.objects:
        if ob and ob.type != "ARMATURE":
            bpy.data.objects.remove(ob, do_unlink=True)
    if not arms:
        print(f"{blend_path} 里没有骨架", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    # libraries.load 只把数据块建出来，不会 link 进当前场景——不 link 就设不了 active，
    # 也不会被导出（报「视图层不包含对象」）。
    for ob in arms:
        if not ob.users_collection:
            bpy.context.scene.collection.objects.link(ob)
    return arms[0]


def strip_non_mesh(keep_arms):
    """删掉 ARP 的控制器空物体 / 旧骨架 / 控制器形状小网格，只留网格 + 目标骨架。

    ARP 会给 100+ 根控制器挂 `cs_*` 自定义形状网格（每个 8–44 顶点）。它们不影响权重，
    但会混进 check_bind 的清单里刷出几十行 SKIP_NON_RIG，也让 .blend 不干净。
    判据和 arp_trial 选主网格一致：顶点数 < 1000。
    """
    for ob in list(bpy.data.objects):
        if ob.type in {"ARMATURE"} and ob not in keep_arms:
            bpy.data.objects.remove(ob, do_unlink=True)
        elif ob.type in {"EMPTY", "LIGHT", "CAMERA"}:
            bpy.data.objects.remove(ob, do_unlink=True)
        elif ob.type == "MESH" and len(ob.data.vertices) < 1000:
            log(f"drop_shape_mesh {ob.name} verts={len(ob.data.vertices)}")
            bpy.data.objects.remove(ob, do_unlink=True)


def build_alpha(arp_seg, self_seg, samples=9, floor=0.06):
    """ARP 骨 → 自建骨 的分配系数 α（Σ_S α = 1）。

    为什么不是「一根骨映射到一根骨」：ARP 的 spine_01 跨骨盆到腰、forearm_stretch 跨肘，
    整根判一个目标必然丢一段（试过：按骨段最近，head 被判给 Neck、toes 被判给 Foot）。
    这里把 ARP 骨段均匀采样 9 点，每点投给最近的自建骨，票数比例就是 α——
    spine_01 会自然按高度拆给 Hips/Spine，前臂的 stretch/twist 会拆给 UpperArm/ForeArm。
    """
    alpha = {}
    # 中轴骨：首尾都在 x≈0 的那几根（Root/Hips/Spine/Chest/Neck/Head）。
    # 采样点落在中线上时只在这几根里选，否则 root 这种「原点→骨盆」的长骨会被左右大腿
    # 抢走（实测 root.x 被投成 Thigh.L 0.33 + Shin.L 0.33，等于把全身根骨分给了左腿）。
    center = {n for n, (h, t) in self_seg.items() if abs(h.x) < 0.03 and abs(t.x) < 0.03}
    for name, (h, t) in arp_seg.items():
        votes = {}
        for i in range(samples):
            p = h.lerp(t, i / (samples - 1))
            pool = self_seg
            if center and abs(p.x) < 0.03:
                pool = {n: s for n, s in self_seg.items() if n in center}
            best = min(pool.items(), key=lambda kv: seg_seg_dist(p, p, kv[1][0], kv[1][1]))
            votes[best[0]] = votes.get(best[0], 0) + 1
        a = {k: v / samples for k, v in votes.items() if v / samples >= floor}
        total = sum(a.values())
        alpha[name] = {k: v / total for k, v in a.items()}
    return alpha


def remap_weights(ob, groups, alpha, cap=4):
    """把顶点组权重按 alpha 摊到目标骨名，逐顶点裁到 cap 骨并归一。

    不用 bpy.ops.object.vertex_group_*：那套算子按「活动组」操作，合并多组要循环几十次
    且每次刷新 depsgraph，75k 顶点上是分钟级；这里直接读 v.groups 一次算完。
    """
    src_name = {g.index: g.name for g in groups}
    per_vert = []
    dropped = 0
    for v in ob.data.vertices:
        acc = {}
        for g in v.groups:
            a = alpha.get(src_name.get(g.group))
            if not a or g.weight <= 1e-5:
                continue
            for dst, k in a.items():
                acc[dst] = acc.get(dst, 0.0) + g.weight * k
        if len(acc) > cap:
            dropped += 1
            acc = dict(sorted(acc.items(), key=lambda kv: -kv[1])[:cap])
        total = sum(acc.values())
        if total > 1e-9:
            acc = {k: w / total for k, w in acc.items()}
        per_vert.append(acc)

    ob.vertex_groups.clear()
    vgs = {}
    for acc in per_vert:                       # 只建真正用到的组
        for k in acc:
            if k not in vgs:
                vgs[k] = ob.vertex_groups.new(name=k)
    for i, acc in enumerate(per_vert):
        for k, w in acc.items():
            vgs[k].add([i], w, "REPLACE")

    hist = {}
    for acc in per_vert:
        hist[len(acc)] = hist.get(len(acc), 0) + 1
    log(f"mesh {ob.name} verts={len(per_vert)} groups={len(vgs)} "
        f"influences={dict(sorted(hist.items()))} capped={dropped}")
    return len(vgs), hist, dropped


def main():
    arp_blend = arg("--arp")
    base_blend = arg("--base")
    out_blend, out_glb = arg("--out-blend"), arg("--out-glb")
    dry = "--dry" in HERE_ARGS

    bpy.ops.wm.open_mainfile(filepath=arp_blend)
    arp_arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000]
    if not arp_arms:
        print("ARP blend 里没有骨架", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    arp_arm = arp_arms[0]
    log(f"arp_rig={arp_arm.name} bones={len(arp_arm.data.bones)} meshes={[m.name for m in meshes]}")

    # 只有真正带权重的组才需要映射：ARP 声明 339 joint，导出的 GLB 里带权的只有 29 根。
    # 不能只看「顶点组存在」——ARP 给 67 根骨都建了组，其中 105 个 c_* 控制器压根没跟上
    # match_to_rig（还留在 1.83 m 预设位），按位置映射时会以 2 m 的距离乱指。
    wsum, all_groups = {}, set()
    for ob in meshes:
        src = group_name_map(ob)
        all_groups |= {g.name for g in ob.vertex_groups}
        for v in ob.data.vertices:
            for g in v.groups:
                if g.weight > 1e-5:
                    n = src[g.group]
                    wsum[n] = wsum.get(n, 0.0) + g.weight
    used = {n for n, w in wsum.items() if w > 1e-3}
    arp_seg = {n: s for n, s in bone_segments(arp_arm).items() if n in used}
    log(f"groups={len(all_groups)} with_weight={len(used)}")
    log("weight_sum " + ", ".join(f"{k}={v:.0f}" for k, v in
                                  sorted(wsum.items(), key=lambda kv: -kv[1])[:12]))
    for s in (".l", ".r"):
        seg = arp_seg.get(f"arm_stretch{s}") or arp_seg.get(f"hand{s}")
        if seg:
            log(f"arp arm_stretch{s} head.x={seg[0].x:+.3f}")

    self_arm = append_armature(base_blend)
    self_seg = bone_segments(self_arm)
    log(f"self_rig={self_arm.name} bones={len(self_seg)}")
    for n in ("Hand.L", "Hand.R", "UpperArm.L", "UpperArm.R"):
        if n in self_seg:
            log(f"self {n} head.x={self_seg[n][0].x:+.3f}")

    if (arp_arm.matrix_world.to_translation() - self_arm.matrix_world.to_translation()).length > LIM.tol("frame"):
        log(f"WARN 骨架世界位移不一致 arp={tuple(round(x, 3) for x in arp_arm.matrix_world.to_translation())} "
            f"self={tuple(round(x, 3) for x in self_arm.matrix_world.to_translation())}")

    # 位置映射：ARP 骨段采样投票 → 每个 ARP 骨在自建骨上的分配系数 α
    alpha = build_alpha(arp_seg, self_seg)
    tally = {}
    for name, a in alpha.items():
        for k, v in a.items():
            tally[k] = tally.get(k, 0.0) + v
    log(f"mapping_ok={len(alpha)} targets={len(tally)}")
    log("tally " + ", ".join(f"{k}×{v:.1f}" for k, v in
                             sorted(tally.items(), key=lambda kv: -kv[1])))
    for n in sorted(alpha):
        log("  " + f"{n:22s} " + ", ".join(f"{k} {v:.2f}" for k, v in
                                           sorted(alpha[n].items(), key=lambda kv: -kv[1])))

    if dry:
        return

    strip_non_mesh([self_arm])

    for ob in meshes:
        for m in list(ob.modifiers):
            if m.type == "ARMATURE":
                ob.modifiers.remove(m)
        remap_weights(ob, list(ob.vertex_groups), alpha)
        mod = ob.modifiers.new("Armature", "ARMATURE")
        mod.object = self_arm
        ob.parent = self_arm
        # 父级用「物体矩阵」保持世界位置不变：ARP blend 里 Head/Top 带 0.46x/0.8x 物体缩放，
        # 直接 parent 会把缩放叠一次（§6 踩过的坑）。
        ob.matrix_parent_inverse = self_arm.matrix_world.inverted()

    bpy.context.view_layer.objects.active = self_arm
    if out_blend:
        bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(out_blend))
        log(f"saved {out_blend}")
    if out_glb:
        bpy.ops.export_scene.gltf(filepath=bpy.path.abspath(out_glb), export_format="GLB")
        log(f"exported {out_glb}")


try:
    main()
except Exception as e:
    print(traceback.format_exc(), flush=True)
    log(f"FATAL {type(e).__name__}: {e}")
    raise
