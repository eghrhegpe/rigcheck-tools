"""weight_leak_preview.py — 动手修权重之前，先把「要改哪块」画出来，确认了再落盘

    blender -b x.blend -P _rigcheck/tools/weight/weight_leak_preview.py -- --outdir <dir> [--tol 0.12] \
            [--pose "upper_arm_fk.L:y:-90"] [--views front,side] [--res 640x900] \
            [--reclaim point|island] [--island-min 0.9] [--color verts|island] \
            [--apply --out-blend x.fixed.blend] [--out r.json]

为什么有（2026-12-07）：`bind_audit` 报「1,481 顶点越区、DEF-hand.L 1,355」，
但那只是数字——人不知道红的那块是发丝、袖口还是裙摆，也没法回答「到底哪几片网
需要重排权重」。所以三件事：

1. **顶点预览**：同一判据把受影响顶点刷红（当前形态）；内存收回后同姿态刷绿；
2. **岛级清单**：`--color island` 按连通分量整岛上色，打印稳定 ID（顶点数+z/x 范围，
   不随连通分量编号变），一眼看出「这 7 片是整岛全错、那片只是局部」；
3. **落盘**：`--apply --out-blend` 复位姿势、删预览色后另存副本，改后复检必须 0。

判据与 `misbind_audit --limb-only` 完全同源：主导骨 ∈ {hand,palm,f_*,thumb,forearm,
upper_arm,foot,toe,shin} 且顶点离该骨段 > tol。
"""
import tempfile
import bpy
import sys
import os
import colorsys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core import shotlib as S                    # noqa: E402
from core import pose_util                         # noqa: E402
from core.weight import group_index_map  # noqa: E402
import riglib                          # noqa: E402
from tools.weight import weight_rebind as wr               # noqa: E402
from core.limb_geom import seg_dist         # noqa: E402
from tools.weight.weight_util import dominant, group_names  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, write_json  # noqa: E402

o = parse_kv_argv() if "--" in sys.argv else {}   # parse_kv_argv 要吃带 "--" 的整段 argv
TOL = float(o.get("tol", 0.12))
OUT = o.get("outdir", os.path.join(tempfile.gettempdir(), "leakpreview"))
RES = o.get("res", "640x900")
VIEWS = [v.strip() for v in o.get("views", "front,side").split(",") if v.strip()]
POSE = o.get("pose", "upper_arm_fk.L:y:-90")
K = max(1, int(o.get("reclaim-k", 3)))
MODE = o.get("reclaim", "point")                 # point = 逐点 k 股；island = 整岛优先
MIN_ISL = float(o.get("island-min", 0.9))        # 岛内受影响比例 ≥ 此值 → 整岛重排
ONLY = [t for t in str(o.get("only", "")).split(",") if t.strip()]  # 只动这些岛（ID 前缀可）
ANCHOR = o.get("anchor", "centroid")             # 整岛归哪根骨：centroid=岛心；top=岛顶（发丝从头长）
COLOR_ISL = o.get("color", "verts") == "island"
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


def _paint(ob, colors):
    """整批刷顶点色（Workbench VERTEX 着色用）。colors 是 (nverts,4) float。"""
    me = ob.data
    attr = me.color_attributes.get("LeakPrev")
    if attr is None:
        attr = me.color_attributes.new("LeakPrev", "BYTE_COLOR", "POINT")
    for i in range(len(colors)):
        attr.data[i].color = tuple(float(x) for x in colors[i])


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


def _islands(meshes):
    return {ob.name: wr.vertex_islands(len(ob.data.vertices),
                                       [tuple(e.vertices) for e in ob.data.edges])
            for ob in meshes}


def _island_rows(meshes, isl, hit):
    """岛级清单：稳定 ID、顶点数、受影响数/比例、z/x 范围、主导骨前三。"""
    rows = []
    for ob in meshes:
        co = riglib.rest_coords(ob)
        names = group_names(ob)
        dom = dominant(names, ob.data.vertices)
        ids = isl[ob.name]
        for r in np.unique(ids):
            m = ids == r
            nv = int(m.sum())
            nf = int((hit[ob.name] & m).sum())
            if not nf or nv < 8:          # 8 顶点以下是毛刺碎片，单独计数不列
                continue
            bb = [(float(co[m][:, i].min() * 1000), float(co[m][:, i].max() * 1000))
                  for i in range(3)]
            bones = {}
            for i in np.nonzero(hit[ob.name] & m)[0]:
                bones[names[dom[i]]] = bones.get(names[dom[i]], 0) + 1
            rows.append({"mesh": ob.name, "root": int(r),
                         "id": wr.island_signature(nv, bb), "nv": nv, "flagged": nf,
                         "ratio": round(nf / nv, 3), "bbox_mm": [[round(a), round(b)] for a, b in bb],
                         "bones": dict(sorted(bones.items(), key=lambda t: -t[1])[:3])})
    rows.sort(key=lambda d: (-d["flagged"], -d["nv"]))
    return rows


def _pre_colors(ob, ids, flags, whole_roots):
    """整岛全错 → 每岛一个色相；局部越区 → 红点。灰=不动。"""
    n = len(ob.data.vertices)
    colors = np.tile(np.array([0.72, 0.72, 0.72, 1.0]), (n, 1))
    if COLOR_ISL and whole_roots:
        roots = sorted(whole_roots)
        pal = [colorsys.hsv_to_rgb((0.02 + 0.62 * i / max(1, len(roots))) % 1.0, 0.8, 0.95)
               for i in range(len(roots))]
        for k, r in enumerate(roots):
            colors[ids == r] = (*pal[k], 1.0)
    colors[flags] = (0.92, 0.14, 0.10, 1.0)
    return colors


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

    # ── 找受影响顶点（与 misbind 同判据）+ 岛级清单 ──
    hit, by_bone, total = _scan(meshes, segs, limbs, TOL)
    print("LEAK tol=%.0fmm 受影响 %d 顶点" % (TOL * 1000, total))
    for n, c in sorted(by_bone.items(), key=lambda t: -t[1])[:5]:
        print("  %-22s %5d" % (n, c))

    isl = _islands(meshes)
    rows = _island_rows(meshes, isl, hit)
    keep = {}
    for ob in meshes:
        ids = isl[ob.name]
        co = riglib.rest_coords(ob)
        ok = np.zeros(len(co), bool)
        for r in np.unique(ids):
            m = ids == r
            bb = [(float(co[m][:, i].min() * 1000), float(co[m][:, i].max() * 1000))
                  for i in range(3)]
            sig = wr.island_signature(int(m.sum()), bb)
            if not ONLY or any(sig.startswith(t) or t == str(int(r)) for t in ONLY):
                ok[m] = True
        keep[ob.name] = ok
    if ONLY:
        hit = {k: v & keep[k] for k, v in hit.items()}
        print("ONLY %s → 限定 %d 顶点"
              % (",".join(ONLY), sum(int(v.sum()) for v in hit.values())))
    whole = {ob.name: {r["root"] for r in rows
                       if r["mesh"] == ob.name and r["ratio"] >= MIN_ISL
                       and keep[ob.name][isl[ob.name] == r["root"]].any()} for ob in meshes}
    tot_isl = sum(len(np.unique(isl[ob.name])) for ob in meshes)
    sel_rows = [r for r in rows if r["ratio"] >= MIN_ISL
                and keep[r["mesh"]][isl[r["mesh"]] == r["root"]].any()]
    print("ISLANDS %d 岛 / 受影响 %d 片 / 本次整岛重排 %d 片（%d 顶点）"
          % (tot_isl, len(rows), len(sel_rows), sum(r["nv"] for r in sel_rows)))
    for r in rows[:8]:
        print("  ISL %-26s nv=%-5d flagged=%-4d %4.0f%%  %s"
              % (r["id"], r["nv"], r["flagged"], r["ratio"] * 100,
                 ", ".join("%s:%d" % t for t in r["bones"].items())))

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
        _paint(ob, _pre_colors(ob, isl[ob.name], hit[ob.name], whole[ob.name]))
    for v in VIEWS:
        S.fit(cam, cam_data, lo, hi, view=v, mult=1.35, res=(rw, rh))
        scene.render.filepath = os.path.join(OUT, "preview_%s_before.png" % v)
        bpy.ops.render.render(write_still=True)
        print("SHOT", scene.render.filepath)

    # ── 收回权重：point=逐点 k 股；island=整岛整片归到最近躯干/颈骨，其余走逐点 ──
    moved = 0
    whole_moved = {}
    for ob in meshes:
        gi = group_index_map(ob)
        names = group_names(ob)
        co = riglib.rest_coords(ob)
        flags = hit[ob.name]
        ids = isl[ob.name]
        plan = {}
        for r in whole[ob.name]:
            m = ids == r
            probe = co[m][int(np.argmax(co[m][:, 2]))] if ANCHOR == "top" else co[m].mean(axis=0)
            best = min(targets, key=lambda t: seg_dist(np.array([probe]), *segs[t])[0])
            plan[r] = best
            whole_moved[r] = int(m.sum())
        for i in np.nonzero(flags)[0]:
            root = int(ids[i])
            if MODE == "island" and root in plan:
                assign = [(plan[root], 1.0)]
            else:
                assign = wr.reclaim_weights(co[i], targets, segs, k=K)
            total_w = sum(g.weight for g in ob.data.vertices[i].groups
                          if names[g.group] in limbs)
            for g in list(ob.data.vertices[i].groups):
                if names[g.group] in limbs:
                    ob.vertex_groups[g.group].remove([int(i)])
            for n, frac in assign:
                ob.vertex_groups[gi[n]].add([int(i)], max(total_w * frac, 1e-4), "REPLACE")
            moved += 1
    bpy.context.view_layer.update()
    hit2, _, total2 = _scan(meshes, segs, limbs, TOL)
    print("PREVIEW 已收回 %d 顶点（%s/%s%s）→ LEAK after %d"
          % (moved, MODE, ANCHOR, "，整岛 %d 片" % len(whole_moved) if whole_moved else "", total2))

    for ob in meshes:
        colors = np.tile(np.array([0.72, 0.72, 0.72, 1.0]), (len(ob.data.vertices), 1))
        colors[hit[ob.name]] = (0.12, 0.72, 0.30, 1.0)   # 绿＝已归位
        for r in whole[ob.name]:
            colors[isl[ob.name] == r] = (0.12, 0.72, 0.30, 1.0)
        _paint(ob, colors)
    for v in VIEWS:
        S.fit(cam, cam_data, lo, hi, view=v, mult=1.35, res=(rw, rh))
        scene.render.filepath = os.path.join(OUT, "preview_%s_after.png" % v)
        bpy.ops.render.render(write_still=True)
        print("SHOT", scene.render.filepath)

    if o.get("out"):
        write_json(o["out"], {"tol_m": TOL, "verts": total, "verts_after": total2,
                              "reclaim_k": K, "mode": MODE, "island_min": MIN_ISL,
                              "islands": len(rows), "islands_total": tot_isl,
                              "whole_islands": [r["id"] for r in rows if r["ratio"] >= MIN_ISL],
                              "rows": rows, "by_bone": by_bone, "pose": POSE,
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
