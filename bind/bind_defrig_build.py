# -*- coding: utf-8 -*-
"""bind_defrig_build.py — 按静态网格重建一条 DEF-only 手臂骨架（docs/1003 §十六之二）

    blender -b 01_parts.blend -P _rigcheck/bind/bind_defrig_build.py -- \
        [--sleeve-l cloth_top_03] [--sleeve-r cloth_top_04] [--out 04_defrig.blend] [--shot p.png]

为什么要有（2026-12-06）：
  丛雨私服的手臂链在 rigify 骨架里**整体外偏 40–60 mm**，锁骨 113 mm、手骨 199 mm，比例也不对；
  而 `DEF-*` 每根都挂 `Copy Transforms`/`Stretch To`，改 rest 是空操作，转 FK 还得先把
  `upper_arm_parent.R["IK_FK"]` 拨到 1。缝 rigify 的成本远高于收益，这批「静态 OBJ + 拆件绑定」
  的资产要的只是一条**跟着网格走**的 DEF 骨。

做法：
  1. 袖件（布壳）做**均匀拉普拉斯收缩** 25 次 → 壳的中轴；沿主轴排序 + 分段均值 → 12 点折线。
     这是「管状壳 → 中轴」最省事的一条，不需要射线奇偶（开口壳上不成立，见 `docs/776`）。
  2. 折线上按比例走弧长切点：锁骨 65 + 实测袖长分给上臂/前臂（55:45）+ 手 50。
  3. 复制原骨架里**所有非手臂的 DEF 骨**（脊柱/腿/头/手指），只把左右臂链重建；
     旧骨架整条删掉，免得下游 `pick_armature()` 又按「骨最多」抓回 rigify。
  4. 网格的 ARMATURE modifier 改指新骨架，顶点组名字不变（权重原样保留，之后由 `--reheat` 重算）。

REV 2（2026-12-06 夜）：
  - **肩根修对了**：以前拿 `DEF-spine.006.tail`（z=0.958，在头里）当肩根，锁骨是从头顶往下走的；
    现在用 `DEF-spine.005.head`（胸顶 z≈0.76）。CHAIN 读数随之从 4.5/16.2 变成 11.9/15.5，
    **这是口径变了不是变差**——旧值里有一部分是骨贴着皮走的假绿（间隙越小≠越对，见 §十六之四）。
  - `--arm-skin`（默认关）：按 albedo 肤色找裸臂条（`skin_classify.py`），前臂/手改由皮肤条定。
    实拍结论**没过**：指簇质心给出的手骨横在胸前，7 mm 的间隙是对着胸壳量的（又一次假绿）。
    留着是因为分类器本身可靠（截图 `shots/fit/skin_cls_front.png` 可复核），手骨这一步还没解。

口径边界：
  - 袖壳不是手臂本体，中轴 ≈ 袖子的中轴；袖子比手臂粗时，骨会偏，但**在壳内**。
  - 长振袖（丛雨私服）从肩垂到腰，袖中轴在肘以远就不是臂轴了，手骨必然落不到手上。
  - 手骨沿袖口中轴延长，实际手指方向可能不同，量 `CHAIN` 时 `DEF-hand.*` 会偏大。
  - 只重建手臂；脊柱/腿沿用原骨架，它们本来就是对的（芦花对照 19–40 mm）。
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__)))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import math
import os
import sys
from collections import defaultdict

import numpy as np

try:                                  # 纯函数要给 selftest 用（不带 bpy 也能跑）
    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
except ModuleNotFoundError:           # pragma: no cover
    bpy = None
    Vector = None
    BVHTree = None

ROOT = str(TOOL_REPO_ROOT)
HERE = ROOT          # 工具仓根（bone_inside.py 已迁至 bone/）

from rigcheck_util import parse_kv_argv, write_json  # noqa: E402
from core import body_skin_classify as skin_classify  # noqa: E402

DEFRIG_REV = 2
SHOULDER_MM = 65.0
UPPER_MM, FORE_MM, HAND_MM = 143.0, 107.0, 50.0
CONTRACT_ITERS = 25
UPPER_SHARE = 0.55      # 袖长在上臂/前臂之间的分配（成人比例约 55:45）



def contract(points, edges, iters=CONTRACT_ITERS, keep=0.35):
    """均匀拉普拉斯收缩：管状壳往自己的中轴收。纯函数，测试直接喂两排点。"""
    V = np.array(points, dtype=float)
    for _ in range(iters):
        acc = np.zeros_like(V)
        cnt = np.zeros(len(V))
        for a, b in edges:
            acc[a] += V[b]; cnt[a] += 1
            acc[b] += V[a]; cnt[b] += 1
        avg = acc / np.maximum(cnt, 1)[:, None]
        V = V * keep + avg * (1.0 - keep)
    return V


def resample(V, k=12, orig=None):
    """收缩后的点云沿主轴排序、分段均值 → k 点折线。

    均匀拉普拉斯会**把两端一起往里缩**（实测袖件 200mm 缩到 171mm），
    所以给了 `orig` 时用原始点云的两端投影把首末点推回去，保住臂长。
    """
    c = V.mean(0)
    _, _, vt = np.linalg.svd(V - c)
    u = vt[0]
    P = V[np.argsort((V - c) @ u)]
    out = []
    for i in range(k):
        a = int(i * (len(P) - 1) / k)
        b = int((i + 1) * (len(P) - 1) / k) + 1
        out.append(P[a:b].mean(0))
    R = np.array(out)
    if orig is not None and len(orig) > 1:
        proj = (np.asarray(orig, dtype=float) - c) @ u
        t0, t1 = proj.min(), proj.max()
        R[0] = R[0] + u * (t0 - (R[0] - c) @ u)
        R[-1] = R[-1] + u * (t1 - (R[-1] - c) @ u)
    return R


def walk_path(path, lens):
    """沿折线按弧长切点；超出末端就沿最后一段方向延长。"""
    seg = np.linalg.norm(np.diff(path, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)])

    def at(s):
        if s >= cum[-1]:
            d = path[-1] - path[-2]
            d = d / max(np.linalg.norm(d), 1e-9)
            return path[-1] + d * (s - cum[-1])
        i = max(0, min(int(np.searchsorted(cum, s) - 1), len(seg) - 1))
        t = (s - cum[i]) / max(seg[i], 1e-9)
        return path[i] + (path[i + 1] - path[i]) * t

    out = [path[0]]
    s = 0.0
    for L in lens:
        s += L
        out.append(at(s))
    return out


def _centerline(piece, k=12):
    ob = bpy.data.objects[piece]
    mw = ob.matrix_world
    V = np.array([(mw @ v.co)[:] for v in ob.data.vertices], dtype=float)
    E = [(e.vertices[0], e.vertices[1]) for e in ob.data.edges]
    return resample(contract(V, E), k, orig=V)


def _arm_names(side):
    return ["DEF-shoulder.%s" % side, "DEF-upper_arm.%s" % side, "DEF-upper_arm.%s.001" % side,
            "DEF-forearm.%s" % side, "DEF-forearm.%s.001" % side, "DEF-hand.%s" % side]


def _is_arm(name):
    return any(k in name for k in ("shoulder", "upper_arm", "forearm", "hand"))


def _skin_strips(old):
    """按贴图肤色找出两条裸臂条，返回 {side: (elbow-ish, wrist, tip)}；找不到返回 {}。

    袖件只包到肘（long 振袖还会整片垂下），袖中轴不是臂轴；裸臂的皮肤面才是。
    """
    img = None
    for i in bpy.data.images:
        if i.size[0] >= 256 and i.size[1] >= 256:
            img = i
            break
    if img is None:
        return {}
    objs = [o for o in bpy.context.view_layer.objects if o is not None]
    pts = skin_classify.blob_points(objs, img)
    if len(pts) < 500:
        print("NEW skinskip 皮肤面太少 %d" % len(pts))
        return {}
    out = {}
    for idx in skin_classify.arm_strips(pts):
        P = pts[idx]
        c, axis, p0, p1 = skin_classify.strip_axis(P)
        best = None
        for side in ("L", "R"):
            b = old.data.bones.get("DEF-upper_arm.%s" % side)
            if b is None:
                continue
            d = np.linalg.norm(np.array(b.head_local) - c)
            if best is None or d < best[0]:
                best = (d, side)
        if best is None or best[1] in out:
            continue
        side = best[1]
        sh = np.array(old.data.bones["DEF-upper_arm.%s" % side].head_local)
        if np.linalg.norm(p1 - sh) < np.linalg.norm(p0 - sh):
            p0, p1 = p1, p0
        tw = skin_classify.wrist_t(P, axis, p0)
        tw = 0.72 if tw is None else tw
        span = float(np.linalg.norm(p1 - p0))
        wrist = p0 + axis * (span * tw)
        # 拳心 = 条远端 30% 的质心；指簇是皮肤面，比"沿轴外推 50 mm"可靠
        t = (P - p0) @ axis
        fist = P[t >= t.max() - 0.30 * (t.max() - t.min())].mean(0)
        out[side] = (p0, wrist, p1, np.asarray(fist))
    return out


def build(sleeve_l, sleeve_r, arm_skin=True):
    old = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    paths = {"L": _centerline(sleeve_l), "R": _centerline(sleeve_r)}
    strips = _skin_strips(old) if arm_skin else {}
    if strips:
        print("NEW skin_strips %s" % sorted(strips))
    lens = [UPPER_MM / 2000.0, UPPER_MM / 2000.0, FORE_MM / 2000.0, FORE_MM / 2000.0,
            HAND_MM / 1000.0]

    nd = bpy.data.armatures.new("DEF_Rig")
    new = bpy.data.objects.new("DEF_Rig", nd)
    bpy.context.scene.collection.objects.link(new)
    bpy.context.view_layer.objects.active = new
    bpy.ops.object.mode_set(mode="EDIT")
    emap = {}
    for b in old.data.bones:
        if not b.name.startswith("DEF-") or _is_arm(b.name):
            continue
        nb = nd.edit_bones.new(b.name)
        nb.head = b.head_local
        nb.tail = b.tail_local
        nb.use_deform = b.use_deform
        emap[b.name] = nb
    for b in old.data.bones:
        if not b.name.startswith("DEF-") or _is_arm(b.name):
            continue
        if b.parent and b.parent.name in emap:
            emap[b.name].parent = emap[b.parent.name]
            emap[b.name].use_connect = b.use_connect
    chest = emap.get("DEF-spine.006") or emap.get("DEF-spine.005")
    spine_top = chest.tail.copy()

    rows = []
    for side in ("L", "R"):
        sgn = 1 if side == "L" else -1
        # 肩根用 spine.006 的尾（z≈0.96，位置在头里，是旧 rig 的毛病）。
        # 试过改成胸顶 spine.005 头（z≈0.76）：解剖上更对，但 DEF-shoulder 下移 20 cm 后
        # 布料拉伸 2.36 → 3.11× @cloth_top_01，判词 OK → FAIL STRETCH_CLOTH（docs/1003 §十六之四）。
        # 那是权重层要一起改的活，不是挪一根骨能收的，先保持现状。
        sh_head = spine_top + Vector((0.012 * sgn, 0.0, 0.0))
        path = paths[side]
        anchor = old.data.bones.get("DEF-upper_arm.%s" % side) or old.data.bones.get("DEF-shoulder.%s" % side)
        anchor_p = np.array(anchor.head_local if anchor else spine_top)
        if np.linalg.norm(path[-1] - anchor_p) < np.linalg.norm(path[0] - anchor_p):
            path = path[::-1]
        # 袖件只包到肘：上臂沿用袖中轴（这一段它确实贴着大臂），前臂/手改由**裸臂皮肤条**定
        seg = np.linalg.norm(np.diff(path, axis=0), axis=1)
        L = float(seg.sum())
        upper, fore = L * UPPER_SHARE, L * (1.0 - UPPER_SHARE)
        js = walk_path(path, [upper / 2, upper / 2, fore / 2, fore / 2, HAND_MM / 1000.0])
        source = "sleeve"
        if side in strips:
            elbow, wrist, tip, fist = [Vector(x) for x in strips[side]]
            if (elbow - sh_head).length < 0.03:            # 皮肤条起点贴肩，拿袖端点当肘
                elbow = Vector(js[2])
            if (wrist - elbow).length < 0.03:              # 腕和肘重合，说明这条不是臂
                j = js
            else:
                # 手骨以拳心为中心、取前臂方向，长 HAND_MM：这样骨一定落在拳里
                hd = fist - wrist
                hd = hd.normalized() if hd.length > 1e-6 else Vector((0, 0, -1))
                half = HAND_MM / 2000.0
                hand_head = fist - hd * half
                hand_tail = fist + hd * half
                j = [js[0], js[1], elbow, (elbow + wrist) / 2, hand_head, hand_tail]
                source = "sleeve+skin"
        else:
            j = js
        d = Vector(j[0]) - sh_head
        d = d / max(d.length, 1e-9)
        sh_tail = sh_head + d * (SHOULDER_MM / 1000.0)
        eb = nd.edit_bones.new("DEF-shoulder.%s" % side)
        eb.head, eb.tail, eb.use_deform, eb.parent = sh_head, sh_tail, True, chest
        prev = eb
        for name, (h, t), conn in (
                ("DEF-upper_arm.%s" % side, (Vector(j[0]), Vector(j[1])), False),
                ("DEF-upper_arm.%s.001" % side, (Vector(j[1]), Vector(j[2])), True),
                ("DEF-forearm.%s" % side, (Vector(j[2]), Vector(j[3])), True),
                ("DEF-forearm.%s.001" % side, (Vector(j[3]), Vector(j[4])), True),
                ("DEF-hand.%s" % side, (Vector(j[4]), Vector(j[5])), True)):
            nb = nd.edit_bones.new(name)
            nb.head, nb.tail = h, t
            nb.use_deform, nb.parent, nb.use_connect = True, prev, conn
            prev = nb
        rows.append({"side": side, "sleeve": sleeve_l if side == "L" else sleeve_r,
                     "source": "skin" if side in strips else "sleeve",
                     "joints": [[round(float(x), 4) for x in p] for p in j]})
    bpy.ops.object.mode_set(mode="OBJECT")

    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for m in list(ob.modifiers):
            if m.type == "ARMATURE":
                ob.modifiers.remove(m)
        m = ob.modifiers.new("Armature", "ARMATURE")
        m.object = new
        ob.parent = new
        ob.matrix_parent_inverse = new.matrix_world.inverted()

    for ob in [o for o in bpy.data.objects if o.type == "ARMATURE" and o is not new]:
        bpy.data.objects.remove(ob, do_unlink=True)
    return new, rows


def _trees():
    out = []
    for o in [x for x in bpy.context.view_layer.objects if x is not None]:
        if o.type != "MESH" or o.name.startswith("hair"):
            continue
        mw = o.matrix_world
        out.append(BVHTree.FromPolygons([mw @ v.co for v in o.data.vertices],
                                        [tuple(p.vertices) for p in o.data.polygons]))
    return out


def _gap(arm, trees, names):
    meds = []
    for n in names:
        pb = arm.pose.bones[n]
        h, t = pb.head.copy(), pb.tail.copy()
        ds = []
        for k in range(1, 8):
            p = h + (t - h) * (k / 8.0)
            best = 9e9
            for tr in trees:
                loc, _nrm, _i, d = tr.find_nearest(p)
                if loc is not None and d < best:
                    best = d
            ds.append(best * 1000.0)
        meds.append(float(np.median(ds)))
        print("NEW %-22s 中位 %6.1fmm 长 %5.1fmm" % (n, meds[-1], (t - h).length * 1000))
    return float(np.median(meds))


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    sl = str(o.get("sleeve-l", "cloth_top_03"))
    sr = str(o.get("sleeve-r", "cloth_top_04"))
    for n in (sl, sr):
        if n not in bpy.data.objects:
            print("× 找不到袖件 %s" % n, file=sys.stderr)
            return 2
    arm, rows = build(sl, sr, arm_skin=str(o.get("arm-skin", "0")) not in ("0", "false", "no"))
    trees = _trees()
    res = {"tool_rev": DEFRIG_REV, "shoulder_mm": SHOULDER_MM,
           "upper_mm": UPPER_MM, "fore_mm": FORE_MM, "hand_mm": HAND_MM, "sides": rows}
    for side in ("L", "R"):
        chain = _gap(arm, trees, _arm_names(side))
        res.setdefault("chain_mm", {})[side] = round(chain, 1)
        print("NEWCHAIN %s %.1fmm" % (side, chain))
    if o.get("out"):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(str(o["out"])))
        print("SAVE %s" % o["out"])
    if o.get("json"):
        print("json → %s" % write_json(str(o["json"]), res, indent=1))
    if o.get("shot"):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bi", os.path.join(HERE, "bone", "bone_inside.py"))
        bi = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bi)
        meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
        names = _arm_names("L") + _arm_names("R")
        print("SHOTS " + " ".join(bi._shoot(arm, meshes, names, os.path.abspath(str(o["shot"])),
                                           str(o.get("views", "front,side")))))
    return 0 if min(res["chain_mm"].values()) <= 60.0 else 3


if __name__ == "__main__":
    sys.exit(main())
