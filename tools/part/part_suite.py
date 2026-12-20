# -*- coding: utf-8 -*-
"""part_suite.py — 按部位跑标准测试动作：固定顺序、自动隔离、出读数 + 出图素材。

    blender -b <bind.blend> --python _rigcheck/part_suite.py -- --out <dir> [--only legs,waist] [--no-render]

顺序 = 支撑链（髋 → 膝 → 踝 → 趾 → 腰 → 胸 → 肩 → 肘 → 腕 → 颈 → 头 → 裙），不按骨名。
隔离 = 读数全测（该部位有权的件，含被拖走的裙/袖），出图才隐藏（腿测藏上衣裙壳，裙测只留裙壳）。
出图选择 = 每个部位的最坏动作 + 全部 FAIL 动作；图+数据卡由 part_sheet.py 拼。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from core import pose_util    # noqa: E402
from riglib import clear_pose  # noqa: E402
from tools.weight.weight_blame_pick import pick_blame  # noqa: E402
from rigcheck_util import gate_mm as gate_of_height, write_json  # noqa: E402
from tools.viewer.shotlib import ortho_setup, shot, views, render  # 取景/出图唯一入口  # noqa: E402
from bpy_extras.object_utils import world_to_camera_view  # noqa: E402
from mathutils import Vector  # noqa: E402  （取景唯一入口：不手写相机欧拉）

ARM_NAME = "Koharu_Tripo_Refit_Rig"
GATE_FALLBACK = 10.47


def _opt(flag, default=None):
    a = sys.argv
    if flag in a:
        i = a.index(flag)
        return a[i + 1] if i + 1 < len(a) else default
    return default


def _S(n):
    return (n + ".L", n + ".R")


PARTS = [
    ("leg_hip", "髋", "抬腿 / 后踢 / 外展", _S("DEF-thigh"),
     [(60, "x"), (90, "x"), (45, "x"), (25, "y")], "side", [".017"]),
    ("leg_knee", "膝", "屈膝", _S("DEF-shin"), [(90, "x"), (120, "x")], "side", [".017"]),
    ("leg_ankle", "踝", "背屈 / 跖屈 / 内外翻", _S("DEF-foot"), [(30, "x"), (40, "x"), (20, "y")], "side", [".017"]),
    ("leg_toe", "趾", "弯折", _S("DEF-toe"), [(35, "x")], "side", [".017"]),
    ("waist", "腰", "前屈 / 侧屈 / 扭转", ["DEF-spine.001"], [(45, "x"), (30, "y"), (30, "z")], "side", ["__all"]),
    ("chest", "胸", "后伸 / 扭转", ["DEF-spine.004"], [(30, "x"), (30, "z")], "side", ["__all"]),
    ("shoulder", "肩", "侧举 / 前举 / 后摆", _S("DEF-upper_arm"), [(90, "y"), (45, "z"), (45, "x")], "front", ["__arm"]),
    ("elbow", "肘", "屈", _S("DEF-forearm"), [(120, "flex"), (90, "flex")], "front", ["__arm"]),
    ("wrist", "腕", "屈伸 / 侧偏", _S("DEF-hand"), [(45, "x"), (30, "y")], "front", ["__arm"]),
    ("neck", "颈", "转 / 侧", ["DEF-spine.005"], [(60, "z"), (30, "y")], "front", ["__all"]),
    ("head", "头", "点 / 转", ["DEF-spine.006"], [(30, "x"), (45, "z")], "front", ["__all"]),
    ("skirt", "裙", "前后摆 / 侧摆", ["DEF-skirt"], [(30, "x"), (25, "y")], "side", ["__only_017"]),
]


# 驱动骨 = 控制骨（动画师真正动的那些）；这里列的是 DEF 变形骨，测的时候换成控制骨驱动。
# 直接摆 DEF 会漏掉挂在 ORG-* 上的肩/胸/臂链（ORG 父是 tweak/control），读数会假性放大。
CTRL = {
    "DEF-thigh": "thigh_fk", "DEF-shin": "shin_fk", "DEF-foot": "foot_fk", "DEF-toe": "toe_fk",
    "DEF-spine.001": "spine_fk.002", "DEF-spine.004": "tweak_spine.004", "DEF-spine.005": "neck", "DEF-spine.006": "head",
    "DEF-shoulder": "shoulder", "DEF-upper_arm": "upper_arm_fk", "DEF-forearm": "forearm_fk", "DEF-hand": "hand_fk",
    "DEF-breast": "breast", "DEF-skirt": "DEF-skirt",
}


def flex_axis(arm, bone):
    """肘/膝屈曲轴 = 上段骨方向 × 下段骨方向。按世界 Z 摆实际是绕骨轴扭转（会把振袖拧成糖纸）。"""
    side = bone[-2:] if bone.endswith((".L", ".R")) else ""
    base = bone[:-2] if side else bone
    if not base.startswith("DEF-forearm"):
        return "z"
    ua = arm.data.bones.get("DEF-upper_arm" + side)
    fa = arm.data.bones.get("DEF-forearm" + side)
    if not (ua and fa):
        return "z"
    u = (ua.tail_local - ua.head_local).normalized()
    f = (fa.tail_local - fa.head_local).normalized()
    ax = u.cross(f)
    return tuple(ax.normalized()) if ax.length > 1e-6 else "z"


def drive_name(def_bone):
    """DEF 变形骨 → 控制骨（保留 .L/.R/.001 后缀）。"""
    base, suf = def_bone, ""
    for b in sorted(CTRL, key=len, reverse=True):
        if def_bone == b or def_bone.startswith(b + ".") or def_bone.startswith(b + "_"):
            base, suf = b, def_bone[len(b):]
            break
    return CTRL.get(base, def_bone) + suf


def find_arm():
    if ARM_NAME in bpy.data.objects:
        return bpy.data.objects[ARM_NAME]
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for b in a.data.bones if b.use_deform))


def meshes_of():
    return [o for o in bpy.data.objects if o.type == "MESH" and o.vertex_groups]


def rest_edges(ob):
    v = ob.data.vertices
    return [(e.vertices[0], e.vertices[1],
             (v[e.vertices[0]].co - v[e.vertices[1]].co).length) for e in ob.data.edges]


def cluster_meshes(arm, bones, meshes, thr=0.15, min_frac=0.03):
    out = []
    for ob in meshes:
        names = {vg.index: vg.name for vg in ob.vertex_groups}
        want = set(bones)
        n = 0
        for v in ob.data.vertices:
            s = sum(g.weight for g in v.groups if names.get(g.group) in want)
            if s >= thr:
                n += 1
        if ob.data.vertices and n / len(ob.data.vertices) >= min_frac:
            out.append(ob)
    return out


def bone_skin(arm):
    """每根 DEF 骨的世界蒙皮矩阵（含骨骼静止矩阵的逆），用于按顶点位置算真实位移。"""
    out = {}
    aw = arm.matrix_world
    awi = aw.inverted()
    for pb in arm.pose.bones:
        if not pb.name.startswith("DEF-"):
            continue
        out[pb.name] = aw @ pb.matrix @ pb.bone.matrix_local.inverted() @ awi
    return out


def read_w(ob):
    """每个顶点的 DEF 权重字典（按顶点序），用于给超线边定「责任骨」。"""
    gi = {g.index: g.name for g in ob.vertex_groups}
    return [{gi[x.group]: x.weight for x in v.groups if x.weight >= 1e-3 and x.group in gi}
            for v in ob.data.vertices]


def eval_delta(ob, rest, dg, gate, W=None, disp=None, rest_co=None):
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    vs = me.vertices
    sc = ob.matrix_world.to_scale()
    k = (abs(sc.x) + abs(sc.y) + abs(sc.z)) / 3.0
    ds = []
    blame, best = {}, None
    for a, b, r in rest:
        d = abs((vs[a].co - vs[b].co).length - r) * 1000.0 * k
        ds.append(d)
        if d > gate and W is not None:
            wa, wb = W[a], W[b]
            mid = ob.matrix_world @ ((rest_co[a] + rest_co[b]) * 0.5)
            posed = ob.matrix_world @ ((vs[a].co + vs[b].co) * 0.5)
            # 贡献 = 权重差 × 「这根骨把它拉到的位置」与「顶点实际位置」的距离
            # 用实际姿态做参照：裙骨一动不动、但邻点跟腰走，差值就是裙骨造成的（消融实测如此）
            d_eff = {}
            for kk in set(wa) | set(wb):
                m = (disp or {}).get(kk)
                if m is not None:
                    d_eff[kk] = (((m @ mid) - posed).length) * 1000.0
            got = pick_blame(wa, wb, d_eff)
            if got:
                key, dw, score = got
                blame[key] = blame.get(key, 0) + 1
                if best is None or score > best[0]:
                    best = (score, key, wa.get(key, 0.0), wb.get(key, 0.0), d, dw)
    ev.to_mesh_clear()
    if not ds:
        return 0.0, 0.0, 0, 0, {}, None
    ds.sort()
    return ds[-1], ds[min(len(ds) - 1, int(len(ds) * 0.99))], sum(1 for d in ds if d > gate), len(ds), blame, best


def edge_len(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    out = [(e.vertices[0], e.vertices[1]) for e in ob.data.edges]
    co = [v.co.copy() for v in me.vertices]
    ev.to_mesh_clear()
    return out, co


def zero_weights(ob, a, b, bones, wgt):
    """把 bones 在这些顶点上的权重清零并重归一。返回还原用的原始权重。"""
    names = {g.name: g for g in ob.vertex_groups}
    orig = ({k: v for k, v in wgt[a].items()}, {k: v for k, v in wgt[b].items()})
    for idx, od in ((a, orig[0]), (b, orig[1])):
        drop = [k for k in bones if k in od and k in names]
        rest = {x: v for x, v in od.items() if x not in bones}
        tot = sum(rest.values())
        for k in drop:
            names[k].remove([idx])
        if tot > 1e-9:
            for x, v in rest.items():
                if x in names:
                    names[x].add([idx], v / tot, "REPLACE")
    return orig


def restore_weights(ob, a, b, wgt_pair):
    names = {g.name: g for g in ob.vertex_groups}
    for idx, od in ((a, wgt_pair[0]), (b, wgt_pair[1])):
        for g in ob.vertex_groups:
            pass
        # 先清空该顶点所有 DEF 组，再按原样写回
        for g in names.values():
            g.remove([idx])
        for x, v in od.items():
            names[x].add([idx], v, "REPLACE")


def ablate_edge(ob, a, b, cands, wgt, base_d):
    """把候选骨在两端顶点上的权重清零（重新归一），量这条边降了多少 —— 真实责任骨。"""
    rest_r = (ob.data.vertices[a].co - ob.data.vertices[b].co).length * 1000.0
    res = []
    for k in cands:
        orig = zero_weights(ob, a, b, [k], wgt)
        bpy.context.view_layer.update()
        edges, co = edge_len(ob)
        d = abs((co[a] - co[b]).length * 1000.0 - rest_r)
        res.append((round(base_d - d, 2), k))   # 降幅越大 = 越接近真凶
        restore_weights(ob, a, b, orig)
        bpy.context.view_layer.update()
    return res


def ablate_joint(ob, a, b, bones, wgt, base_d):
    """同时清零几根骨：Top3 联合是否比单清第一名更接近修好。"""
    rest_r = (ob.data.vertices[a].co - ob.data.vertices[b].co).length * 1000.0
    orig = zero_weights(ob, a, b, bones, wgt)
    bpy.context.view_layer.update()
    edges, co = edge_len(ob)
    d = abs((co[a] - co[b]).length * 1000.0 - rest_r)
    restore_weights(ob, a, b, orig)
    bpy.context.view_layer.update()
    return round(base_d - d, 2)


def bbox_of(objs, dg):
    """世界空间 (lo, hi)：按摆后 evaluated 网格算，抬起的腿不会被 rest bbox 切掉。"""
    lo = [1e9, 1e9, 1e9]
    hi = [-1e9, -1e9, -1e9]
    for ob in objs:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        for v in me.vertices:
            w = ob.matrix_world @ v.co
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])
        ev.to_mesh_clear()
    return lo, hi





def bbox_robust(objs, dg, pct=2.0):
    """2/98 分位包围盒：Mask 遮罩后偶有零星远点，极值包围盒会把主体缩成一个点。"""
    import numpy as _np
    pts = []
    for ob in objs:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        pts.extend([tuple(ob.matrix_world @ v.co) for v in me.vertices])
        ev.to_mesh_clear()
    if not pts:
        return [0, 0, 0], [0, 0, 0]
    a = _np.asarray(pts, dtype=_np.float64)
    lo = list(_np.percentile(a, pct, axis=0))
    hi = list(_np.percentile(a, 100.0 - pct, axis=0))
    return lo, hi


ARM_KW = ("upper_arm", "forearm", "hand", "shoulder")


def arm_pieces(meshes, thr=0.02):
    """哪些件真的带手臂链权重（袖、手、袖根）；躯干/裙壳若只有零星 shoulder 权重也会被捞进来。"""
    keep = {}
    for ob in meshes:
        idx = {vg.index: vg.name for vg in ob.vertex_groups}
        hit = set()
        for v in ob.data.vertices:
            for g in v.groups:
                nm = idx.get(g.group, "")
                if g.weight >= thr and any(k in nm for k in ARM_KW):
                    hit.add(nm)
        keep[ob.name] = bool(hit)
    return keep




from core.geom import seg_dist as _seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）


def apply_arm_mask(objs, side="", vgname="PS_ARM_MASK", thr=0.02, arm=None, reach=0.16):
    """件内再按顶点级隔离：只留带手臂链权重的顶点（.017 是连通壳，件级过滤救不了裙摆）。
    用 Mask modifier + 顶点组实现，Workbench 渲染即生效。"""
    added = []
    for ob in objs:
        vg = ob.vertex_groups.get(vgname) or ob.vertex_groups.new(name=vgname)
        idx = {g.index: g.name for g in ob.vertex_groups if g.name != vgname}
        segs = []
        if arm is not None:
            for bn in arm.data.bones:
                if bn.name.startswith("DEF-") and any(k in bn.name for k in ARM_KW) and (not side or bn.name.endswith(side)):
                    segs.append((arm.matrix_world @ bn.head_local, arm.matrix_world @ bn.tail_local))
        keep = [v.index for v in ob.data.vertices
                if (any(g.weight >= thr and any(k in idx.get(g.group, "") for k in ARM_KW)
                        and (not side or idx.get(g.group, "").endswith(side)) for g in v.groups)
                    and (not segs or min(_seg_dist(ob.matrix_world @ v.co, a, b) for a, b in segs) <= reach))]
        vg.add(keep, 1.0, "REPLACE")
        md = ob.modifiers.new("PS_ARM_MASK", "MASK")
        md.vertex_group = vg.name
        md.invert_vertex_group = False
        added.append((ob, md))
    return added


def clear_arm_mask(added):
    for ob, md in added:
        if md.name in ob.modifiers:
            ob.modifiers.remove(md)
    for ob, _ in added:
        vg = ob.vertex_groups.get("PS_ARM_MASK")
        if vg is not None:
            ob.vertex_groups.remove(vg)




def shot_top(scene, cam, lo, hi, fp, margin=1.06):
    """顶视：肘/腕在水平面内折叠，只有从 +Z 俯视才看得清内侧塌陷。"""
    c = Vector([(lo[i] + hi[i]) * 0.5 for i in range(3)])
    span = max(hi[i] - lo[i] for i in range(3))
    cam.location = c + Vector((0.0, 0.0, span * 2.0))
    cam.rotation_euler = Vector((0.0, 0.0, -1.0)).to_track_quat("-Z", "Y").to_euler()
    cam.data.ortho_scale = span * margin / min(1.0, scene.render.resolution_x / scene.render.resolution_y)
    return render(scene, fp, guard=False)

def main():
    out = _opt("--out", "reports/part_suite")
    only = _opt("--only")
    only = set(only.split(",")) if only else None
    do_render = "--no-render" not in sys.argv
    os.makedirs(out, exist_ok=True)

    sc = bpy.context.scene
    arm = find_arm()
    meshes = meshes_of()
    rest = {ob.name: rest_edges(ob) for ob in meshes}
    wgt = {ob.name: read_w(ob) for ob in meshes}
    rest_co = {ob.name: [v.co.copy() for v in ob.data.vertices] for ob in meshes}
    h = max((ob.matrix_world @ v.co).z for ob in meshes for v in ob.data.vertices)
    gate = gate_of_height(h) if h > 0.5 else GATE_FALLBACK
    print(f"arm={arm.name} height≈{h:.4f} gate={gate:.2f}mm")

    pose_util.unmute_all()
    if arm.animation_data:
        arm.animation_data.action = None

    rows = []
    parts_meta = []
    for pi, (pid, label, desc, bones, motions, view, hide) in enumerate(PARTS, 1):
        if only and pid not in only:
            continue
        bones = [b for b in bones if b in arm.data.bones]
        drv = [drive_name(b) for b in bones]
        drv = [b for b in drv if b in arm.pose.bones]
        if not bones or len(drv) != len(bones):
            print("! %s 控制骨缺失：%s" % (pid, [b for b in [drive_name(x) for x in bones] if b not in arm.pose.bones]))
            continue
        cluster = meshes if (hide and hide[0] in ("__all", "__arm")) else cluster_meshes(arm, bones, meshes)
        # 空骨：被驱动的 DEF 骨在所有测量件里没有任何权重 ⇒ 这行测的是别的骨在动，判 N/A
        def _bone_weighted(defname):
            for ob in cluster:
                idx = {g.index: g.name for g in ob.vertex_groups}
                for v in ob.data.vertices:
                    if any(idx.get(g.group, "") == defname and g.weight >= 0.02 for g in v.groups):
                        return True
            return False
        empty = [b for b in bones if not _bone_weighted(b)]
        if empty:
            print("! %s 空骨 %s：该骨无任何权重顶点，判 N/A" % (pid, empty))
        part_rows = []
        for deg, axis in motions:
            for sign in (1, -1):
                for bone, db in zip(drv, bones):
                    ax1 = flex_axis(arm, db) if axis == "flex" else axis
                    side = bone[-2:] if bone.endswith((".L", ".R")) else ""
                    clear_pose(arm, keep_mode=True)
                    pb = arm.pose.bones[bone]
                    pose_util.set_world(pb, ax1, deg * sign)
                    bpy.context.view_layer.update()
                    dg = bpy.context.evaluated_depsgraph_get()
                    disp = bone_skin(arm)
                    delta = pb.tail - pb.bone.head_local - (Vector(pb.bone.tail_local) - Vector(pb.bone.head_local))
                    if axis == "flex":
                        dirn = "屈" if sign > 0 else "伸"
                    elif axis == "x":
                        dirn = "前" if delta.y < 0 else "后"
                    elif axis == "y":
                        dirn = "外" if ((side == ".L" and delta.x > 0) or (side == ".R" and delta.x < 0)) else "内"
                    else:
                        dirn = "左" if delta.x < 0 else "右"
                    mx_all, p99_all, over_all, worst = 0.0, 0.0, 0, "-"
                    per = {}
                    blame_all, best_all = {}, None
                    for ob in cluster:
                        mx, p99, ov, _, blame, best = eval_delta(ob, rest[ob.name], dg, gate, wgt[ob.name], disp,
                                                                 rest_co[ob.name])
                        for k2, v2 in blame.items():
                            blame_all[k2] = blame_all.get(k2, 0) + v2
                        if best is not None and (best_all is None or best[0] > best_all[0]):
                            best_all = best
                        per[ob.name[-4:]] = {"max": round(mx, 2), "p99": round(p99, 2), "over": ov}
                        if mx > mx_all:
                            mx_all, worst = mx, ob.name[-4:]
                        p99_all = max(p99_all, p99)
                        over_all += ov
                    if empty:
                        verdict = "N/A"
                    else:
                        verdict = "FAIL" if (p99_all > gate or mx_all > 2 * gate) else ("NEAR" if mx_all > gate else "PASS")
                    top3 = []
                    joint = None
                    if verdict not in ("PASS", "N/A") and worst != "-":
                        ob_w = next((o for o in cluster if o.name.endswith(worst)), None)
                        if ob_w is not None and len(wgt[ob_w.name]) > 0:
                            edges, co = edge_len(ob_w)
                            rest_r = {i: (ob_w.data.vertices[x].co - ob_w.data.vertices[y].co).length
                                      for i, (x, y) in enumerate(edges)}
                            base_d, ea, eb = 0.0, None, None
                            针对 = wgt[ob_w.name]
                            for i, (x, y) in enumerate(edges):
                                d = abs((co[x] - co[y]).length - rest_r[i]) * 1000.0
                                if d > base_d:
                                    base_d, ea, eb = d, x, y
                            cands = [k for k in set(针对[ea]) | set(针对[eb])
                                     if abs(针对[ea].get(k, 0.0) - 针对[eb].get(k, 0.0)) > 0.03]
                            if cands:
                                res = ablate_edge(ob_w, ea, eb, cands, 针对, base_d)
                                res.sort(reverse=True)
                                top3 = [[k, v] for v, k in res[:3]]
                                try:
                                    joint = ablate_joint(ob_w, ea, eb, [k for k, _v in top3], 针对, base_d) if top3 else 0.0
                                except Exception:
                                    joint = None
                                if os.environ.get("PS_DEBUG") and pid in os.environ["PS_DEBUG"].split(","):
                                    print("   ABL", pid, f"{axis}{deg*sign:+d}", ob_w.name[-5:], f"base={base_d:.1f}", res[:4])
                                if res and res[0][0] > 2.0:
                                    blame_ab = res[0][1]
                                else:
                                    blame_ab = None
                            else:
                                blame_ab = None
                        else:
                            blame_ab = None
                    else:
                        blame_ab = None
                    rec = {"part": pid, "part_idx": pi, "label": label, "motion": f"{axis.upper()}{deg}",
                           "dir": dirn, "bone": bone, "side": side or "-", "deg": deg * sign,
                           "axis": axis, "max_mm": round(mx_all, 2), "p99_mm": round(p99_all, 2),
                           "over": over_all, "worst": worst, "verdict": verdict,
                           "cluster_n": len(cluster), "per_piece": per,
                           "blame": (blame_ab or (max(blame_all, key=blame_all.get) if blame_all else "-")),
                           "blame_mode": ("ablate" if blame_ab else "heuristic"),
                           "blame_n": (max(blame_all.values()) if blame_all else 0),
                           "blame_pair": ([round(best_all[2], 2), round(best_all[3], 2)] if best_all else []),
                           "blame_dw": (round(best_all[5], 2) if best_all and len(best_all) > 5 else 0),
                           "blame_score": (round(best_all[0], 1) if best_all else 0),
                           "blame_top3": top3, "blame_joint_mm": joint,
                           "blame_pred_mm": (round(max(0.0, mx_all - joint), 1) if joint not in (None, 0.0) else None)}
                    part_rows.append(rec)
                    rows.append(rec)
                    print(f"{pi:02d} {pid:9s} {bone:18s} {dirn}{deg:<4} max={mx_all:6.2f} p99={p99_all:5.2f} over={over_all:<4} {verdict} ({worst})  blame={rec['blame']} Δ{rec['blame_dw']}")
        # 取景集合：该部位有权件 + 父骨有权件（按 hide 规则过滤），rest 包围盒 → 同一部位共用一框
        showset = set(cluster)
        p0 = arm.data.bones.get(bones[0])
        par = p0.parent if p0 else None
        while par is not None and not par.name.startswith("DEF-"):
            par = par.parent
        if par is not None:
            showset |= set(cluster_meshes(arm, [par.name], meshes))
        # 下游整条链的 DEF 都带上：测髋要看见踝与靴，否则框在脚踝处截断
        def _desc(bn, acc):
            for ch in arm.data.bones[bn].children:
                if ch.name.startswith("DEF-") and ch.name not in acc:
                    acc.add(ch.name)
                    _desc(ch.name, acc)
        chain = set(bones);
        for bn in bones:
            _desc(bn, chain)
        for cn in sorted(chain - set(bones)):
            showset |= set(cluster_meshes(arm, [cn], meshes))
        shown = []
        armw = arm_pieces(meshes) if (hide and hide[0] == "__arm") else None
        for ob in meshes:
            if hide and hide[0] == "__only_017":
                keep = ob.name.endswith(".017")
            elif hide and hide[0] == "__arm":
                keep = bool(armw.get(ob.name))
            elif hide and hide[0] == "__all":
                keep = True
            elif hide:
                keep = (ob in showset) and not any(ob.name.endswith(x) for x in hide)
            else:
                keep = True
            if keep:
                shown.append(ob)
        plo = [1e9] * 3
        phi = [-1e9] * 3
        for ob in shown:
            mw = ob.matrix_world
            for v in ob.data.vertices:
                w = mw @ v.co
                for i in range(3):
                    plo[i] = min(plo[i], w[i])
                    phi[i] = max(phi[i], w[i])
        parts_meta.append({"idx": pi, "part": pid, "label": label, "desc": desc, "bones": bones,
                           "view": view, "hide": hide, "cluster": [o.name for o in cluster],
                           "rows": part_rows, "shown": [o.name for o in shown], "lo": plo, "hi": phi,
                           "failed": sum(1 for r in part_rows if r["verdict"] == "FAIL")})

    # ---- 出图选择：每部位最坏一条 + 所有 FAIL ----
    from shot import shot_meta as _SM     # 抬头只要 sha/time，别让图册自己猜
    _src = bpy.data.filepath or ""
    write_json(os.path.join(out, 'part_suite.json'), {'gate_mm': round(gate, 2), 'height_m': round(h, 4), 'parts': parts_meta, 'asset': os.path.splitext(os.path.basename(_src))[0], 'source_sha8': _SM.sha8(_src) if _src else '', 'generated': _SM.when_string(), 'failed_total': sum((p['failed'] for p in parts_meta)), 'rows_total': len(rows)}, indent=1)

    if not do_render:
        pose_util.unmute_all()
        return

    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.render.resolution_x, sc.render.resolution_y = 520, 700
    sc.render.film_transparent = True

    # 取景：一个部位一框（该部位件集的 rest 包围盒，margin 1.18），同部位内所有动作同框

    panels = []
    for meta in parts_meta:
        picks = [r for r in meta["rows"] if r["verdict"] == "FAIL"]
        worst = max(meta["rows"], key=lambda r: r["max_mm"]) if meta["rows"] else None
        if worst and worst not in picks:
            picks.append(worst)
        shown_objs = [ob for ob in meshes if ob.name in meta["shown"]]
        is_arm = bool(meta["hide"] and meta["hide"][0] == "__arm")
        # 取景 = rest bbox ∪ 该部位所有入选动作用摆后 bbox，腿抬起不会出框
        lo0, hi0 = list(meta["lo"]), list(meta["hi"])
        for rec in picks:
            clear_pose(arm, keep_mode=True)
            pose_util.set_world(arm.pose.bones[rec["bone"]], (flex_axis(arm, rec["bone"]) if rec["axis"] == "flex" else rec["axis"]), rec["deg"])
            bpy.context.view_layer.update()
            bl, bh = bbox_of(shown_objs, bpy.context.evaluated_depsgraph_get())
            for i in range(3):
                lo0[i] = min(lo0[i], bl[i])
                hi0[i] = max(hi0[i], bh[i])
        clear_pose(arm, keep_mode=True)
        # 手臂页：左右臂各占一框（遮罩只留被测那侧的臂顶点），否则两臂横陈、主体缩成一条
        frames = {}
        if is_arm and picks:
            for rec in picks:
                mk = apply_arm_mask(shown_objs, rec["side"], arm=arm)
                clear_pose(arm, keep_mode=True)
                bpy.context.view_layer.update()
                rl, rh = bbox_robust(shown_objs, bpy.context.evaluated_depsgraph_get())
                axr = flex_axis(arm, rec["bone"]) if rec["axis"] == "flex" else rec["axis"]
                pose_util.set_world(arm.pose.bones[rec["bone"]], axr, rec["deg"])
                bpy.context.view_layer.update()
                bl, bh = bbox_robust(shown_objs, bpy.context.evaluated_depsgraph_get())
                lo1 = [min(rl[i], bl[i]) for i in range(3)]
                hi1 = [max(rh[i], bh[i]) for i in range(3)]
                frames[id(rec)] = (lo1, hi1)
                clear_arm_mask(mk)
            clear_pose(arm, keep_mode=True)
        cam = ortho_setup(sc, lo0, hi0, name="PS_CAM", margin=1.15)
        for rec in picks:
            clear_pose(arm, keep_mode=True)
            axr = flex_axis(arm, rec["bone"]) if rec["axis"] == "flex" else rec["axis"]
            pose_util.set_world(arm.pose.bones[rec["bone"]], axr, rec["deg"])
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            showset = set(cluster_meshes(arm, meta["bones"], meshes))
            pb0 = arm.data.bones.get(meta["bones"][0])
            par = pb0.parent if pb0 else None
            while par is not None and not par.name.startswith("DEF-"):
                par = par.parent
            if par is not None:
                showset |= set(cluster_meshes(arm, [par.name], meshes))
            arm_mask = apply_arm_mask(shown_objs, rec["side"], arm=arm) if is_arm else []
            if is_arm and arm_mask:
                bpy.context.view_layer.update()
                lo0, hi0 = bbox_robust(shown_objs, bpy.context.evaluated_depsgraph_get())
                sc.render.resolution_x, sc.render.resolution_y = 520, 520
                cam = ortho_setup(sc, lo0, hi0, name="PS_CAM", margin=1.08)
            elif not is_arm:
                sc.render.resolution_x, sc.render.resolution_y = 520, 700
            shown = []
            armw = arm_pieces(meshes) if (meta["hide"] and meta["hide"][0] == "__arm") else None
            for ob in meshes:
                if meta["hide"] and meta["hide"][0] == "__only_017":
                    keep = ob.name.endswith(".017")
                elif meta["hide"] and meta["hide"][0] == "__arm":
                    keep = bool(armw.get(ob.name))
                elif meta["hide"] and meta["hide"][0] == "__all":
                    keep = True
                elif meta["hide"]:
                    keep = (ob in showset) and not any(ob.name.endswith(x) for x in meta["hide"])
                else:
                    keep = True
                ob.hide_render = not keep
                if keep:
                    shown.append(ob)
            files, ovs = {}, {}
            # 脸朝 -Y（实测：相机在 -Y 拍到脸）；shotlib 的 left=-Y 是正脸，侧身取 +X
            kinds = (("left", "front"), ("front", "side")) + ((("top", "top"),) if is_arm else ())
            for kind, tag in kinds:
                fp = os.path.join(out, f"{meta['idx']:02d}_{meta['part']}_{rec['motion']}_{rec['dir']}_{rec['side']}{rec['deg']:+d}_{tag}.png")
                if kind == "top":
                    shot_top(sc, cam, lo0, hi0, fp)
                else:
                    shot(sc, cam, lo0, hi0, kind, fp)
                files[tag] = os.path.basename(fp)
                bpy.context.view_layer.update()
                ovs[tag] = {"lines": [], "ground": None}
                for bn in meta["bones"]:
                    pbb = arm.pose.bones.get(bn)
                    if pbb is None:
                        continue
                    hw = arm.matrix_world @ pbb.head
                    tw = arm.matrix_world @ pbb.tail
                    nh = world_to_camera_view(sc, cam, hw)
                    nt = world_to_camera_view(sc, cam, tw)
                    ovs[tag]["lines"].append([round(nh[0], 4), round(nh[1], 4),
                                               round(nt[0], 4), round(nt[1], 4)])
                bb = rec.get("blame", "-")
                if bb and bb != "-" and bb in arm.pose.bones:
                    pbb2 = arm.pose.bones[bb]
                    nh2 = world_to_camera_view(sc, cam, arm.matrix_world @ pbb2.head)
                    nt2 = world_to_camera_view(sc, cam, arm.matrix_world @ pbb2.tail)
                    ovs[tag]["blame"] = [round(nh2[0], 4), round(nh2[1], 4), round(nt2[0], 4), round(nt2[1], 4)]
                # 地面：z=0 上沿相机右轴取两点投影，正交且无 roll 时得到一条水平线
                right = cam.matrix_world.to_3x3() @ Vector((1, 0, 0))
                ctr = cam.matrix_world.translation
                g1 = world_to_camera_view(sc, cam, right * -2.0 + Vector((ctr.x, ctr.y, 0.0)))
                ovs[tag]["ground"] = round(g1[1], 4) if 0.0 <= g1[1] <= 1.0 else None
            clear_arm_mask(arm_mask)
            for ob in meshes:
                ob.hide_render = False
            panels.append({"meta_idx": meta["idx"], "part": meta["part"], "label": meta["label"],
                           "desc": meta["desc"], "view": meta["view"], "rec": rec, "files": files,
                           "overlay": ovs})
        del worst

    pose_util.unmute_all()
    clear_pose(arm, keep_mode=True)
    write_json(os.path.join(out, 'panels.json'), {'panels': panels, 'gate_mm': round(gate, 2), 'height_m': round(h, 4)}, indent=1)
    print(f"→ {out}: rows={len(rows)} failed={sum(p['failed'] for p in parts_meta)} panels={len(panels)}")


if __name__ == "__main__":
    main()
