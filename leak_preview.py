"""leak_preview.py — 动手修权重之前，先把「要改哪块」画出来

    blender -b x.blend -P _rigcheck/leak_preview.py -- --outdir <dir> [--tol 0.12] \
            [--pose "upper_arm_fk.L:y:-90"] [--views front,side] [--res 640x900]

为什么有（2026-12-07）：`bind_audit` 报「1,481 顶点越区、DEF-hand.L 1,355」，
但那只是数字——人不知道红的那块是发丝、袖口还是裙摆，也就没法在动手前判断该不该改。
本工具用同一判据给受影响顶点上色，先在**当前形态**里高亮（红＝将被收走），
再在内存里把权重收回最近的躯干/颈骨、同一姿态重渲（绿＝已归位），两图对照。
只读 blend，不写盘；要落盘修复走 `weight_rebind --fix`。

判据与 `misbind_audit --limb-only` 完全同源：主导骨 ∈ {hand,palm,f_*,thumb,forearm,
upper_arm,foot,toe,shin} 且顶点离该骨段 > tol。
"""
import bpy
import sys
import os
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shotlib as S                    # noqa: E402
import pose_util                       # noqa: E402
import riglib                          # noqa: E402
import weight_rebind as wr             # noqa: E402
from limb_geom import seg_dist         # noqa: E402
from weight_util import dominant, group_names  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, write_json  # noqa: E402

o = parse_kv_argv() if "--" in sys.argv else {}   # parse_kv_argv 要吃带 "--" 的整段 argv
TOL = float(o.get("tol", 0.12))
OUT = o.get("outdir", "/tmp/leakpreview")
RES = o.get("res", "640x900")
VIEWS = [v.strip() for v in o.get("views", "front,side").split(",") if v.strip()]
POSE = o.get("pose", "upper_arm_fk.L:y:-90")
K = max(1, int(o.get("reclaim-k", 3)))
APPLY = str(o.get("apply", "")).lower() in ("1", "true", "yes")
OUT_BLEND = o.get("out-blend") or ""
ensure_utf8_stdio()


def _pose(arm, spec):
    """单骨世界轴摆姿（与 pose_shot --axis-frame world 同口径；多骨链不在此列）。"""
    for item in spec.split("+"):
        n, ax, deg = item.strip().split(":")
        pb = arm.pose.bones.get(n)
        if pb is None:
            print("WARN 找不到骨", n, file=sys.stderr)
            continue
        pose_util.mute(pb)
        pose_util.set_world(pb, ax, deg)
    bpy.context.view_layer.update()


def _colors(me, flags, rgb):
    """按顶点布尔表刷顶点色（Workbench VERTEX 着色用）。"""
    attr = me.color_attributes.get("LeakPrev")
    if attr is None:
        attr = me.color_attributes.new("LeakPrev", "BYTE_COLOR", "POINT")
    base = (0.72, 0.72, 0.72, 1.0)
    for i, f in enumerate(flags):
        attr.data[i].color = rgb if f else base


def _scan(meshes, segs, limbs, tol):
    """找受影响顶点（与 misbind --limb-only 同判据）。改前改后都走它，读数才可比。"""
    hit, total = {}, 0
    for ob in meshes:
        co = riglib.rest_coords(ob)
        names = group_names(ob)
        dom = dominant(names, ob.data.vertices)
        flags = np.zeros(len(co), bool)
        for gi, nm in enumerate(names):
            if nm not in limbs:
                continue
            idx = np.nonzero(dom == gi)[0]
            if not len(idx):
                continue
            flags[idx[seg_dist(co[idx], *segs[nm]) > tol]] = True
        hit[ob.name] = flags
        total += int(flags.sum())
    by_bone = {}
    for ob in meshes:
        names = group_names(ob)
        dom = dominant(names, ob.data.vertices)
        for i in np.nonzero(hit[ob.name])[0]:
            by_bone[names[dom[i]]] = by_bone.get(names[dom[i]], 0) + 1
    return hit, by_bone, total


def main() -> int:
    arm = riglib.pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = riglib.mesh_children(arm)
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}
    limbs = {n for n in segs if wr.is_limb_end_bone(n)}
    targets = [n for n in segs if not wr.is_limb_end_bone(n)
               and n.startswith(("DEF-spine.00", "DEF-spine", "DEF-neck"))]

    # ── 找受影响顶点（与 misbind 同判据）──
    hit, by_bone, total = _scan(meshes, segs, limbs, TOL)
    print("LEAK tol=%.0fmm 受影响 %d 顶点" % (TOL * 1000, total))
    for n, c in sorted(by_bone.items(), key=lambda t: -t[1])[:5]:
        print("  %-22s %5d" % (n, c))

    # ── 渲染设置 ──
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.show_object_outline = True
    scene.render.film_transparent = False
    scene.world = bpy.data.worlds.new("leakw") if not scene.world else scene.world
    scene.world.color = (0.94, 0.94, 0.94)
    rw, rh = (int(x) for x in RES.lower().split("x"))
    scene.render.resolution_x, scene.render.resolution_y = rw, rh
    cam, cam_data, _ = S.ortho(scene, "leakcam")
    lo, hi = S.bbox([m for m in meshes if len(m.data.vertices) > 2000] or meshes, per_obj=4000)
    os.makedirs(OUT, exist_ok=True)

    try:
        riglib.fk_mode(arm)     # 摆 *_fk 控制前必须切 FK，否则 DEF 由 IK 驱动、姿势看不出
    except Exception as e:      # noqa: BLE001 —— 非 rigify 骨不需要切
        print("WARN fk_mode 跳过：%s" % e, file=sys.stderr)
    _pose(arm, POSE)
    scene.display.shading.color_type = "VERTEX"
    for ob in meshes:
        _colors(ob.data, hit[ob.name], (0.92, 0.14, 0.10, 1.0))
    for v in VIEWS:
        S.fit(cam, cam_data, lo, hi, view=v, mult=1.35, res=(rw, rh))
        scene.render.filepath = os.path.join(OUT, "preview_%s_before.png" % v)
        bpy.ops.render.render(write_still=True)
        print("SHOT", scene.render.filepath)

    # ── 内存里把权重收回到最近非肢端骨（k 股按距离^-4 混合），再渲一次 ──
    moved = 0
    for ob in meshes:
        gi = {g.name: g.index for g in ob.vertex_groups}
        names = group_names(ob)
        co = riglib.rest_coords(ob)
        flags = hit[ob.name]
        for i in np.nonzero(flags)[0]:
            v = ob.data.vertices[i]
            gs = [(g.group, g.weight) for g in v.groups]
            total_w = sum(w for g, w in gs if names[g] in limbs)
            for g, _ in gs:
                if names[g] in limbs:
                    ob.vertex_groups[g].remove([int(i)])
            for n, frac in wr.reclaim_weights(co[i], targets, segs, k=K):
                ob.vertex_groups[gi[n]].add([int(i)], max(total_w * frac, 1e-4), "REPLACE")
            moved += 1
    bpy.context.view_layer.update()
    hit2, _, total2 = _scan(meshes, segs, limbs, TOL)
    print("PREVIEW 已收回 %d 顶点（k=%d 分股，内存）→ LEAK after %d" % (moved, K, total2))

    for ob in meshes:
        _colors(ob.data, hit[ob.name], (0.12, 0.72, 0.30, 1.0))   # 绿＝已归位
    for v in VIEWS:
        S.fit(cam, cam_data, lo, hi, view=v, mult=1.35, res=(rw, rh))
        scene.render.filepath = os.path.join(OUT, "preview_%s_after.png" % v)
        bpy.ops.render.render(write_still=True)
        print("SHOT", scene.render.filepath)

    if o.get("out"):
        write_json(o["out"], {"tol_m": TOL, "verts": total, "verts_after": total2,
                             "reclaim_k": K, "by_bone": by_bone, "pose": POSE,
                             "res": [rw, rh], "apply": APPLY})

    if not APPLY:
        return 0

    # ── 落盘：先复位姿势、摘掉预览顶点色，再另存副本（不覆盖源件）──
    src = os.path.realpath(bpy.data.filepath)
    dst = OUT_BLEND or os.path.join(
        OUT, os.path.splitext(os.path.basename(src))[0] + ".fixed.blend")
    dst = os.path.realpath(dst)
    if dst == src:
        print("REFUSE 输出路径就是源件：%s" % dst, file=sys.stderr)
        return 3
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    riglib.clear_pose(arm, keep_mode=True)   # 保 rotation_mode，否则四元数键存盘即死（147 §五）
    for ob in meshes:
        attr = ob.data.color_attributes.get("LeakPrev")
        if attr is not None:
            ob.data.color_attributes.remove(attr)
    bpy.ops.wm.save_as_mainfile(filepath=dst)
    print("SAVED %s" % dst)
    print("LEAK after %d（%s）" % (total2, "PASS" if total2 == 0 else "FAIL 需人工复核"))
    return 0 if total2 == 0 else 4


if __name__ == "__main__":
    raise SystemExit(main())
