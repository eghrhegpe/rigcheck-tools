# -*- coding: utf-8 -*-
"""bone_cover.py — 骨到底被皮包住了没有：骨轴周围按方位分桶，数「有皮的方向占几成」

    blender -b asset.blend --python bone_cover.py -- [--bins 12] [--radius auto] [--out r.json] [--quiet]

为什么要有（docs/782）：`bone_inside.py` 的距离法在**这份资产上是假绿**。
它算 `sd = (v - 最近点)·法线`，再对 48 个壳取 min，于是「任意一片开口布把你算成内侧」
就通过——实测 `DEF-hand.L` 报 bare=-231.4mm → OK，而同样的手骨 50mm 内**一个顶点都没有**、
26 个方向里 **19 个打空**。开口曲面 + 局部翻面 + 大凹面，这三件事让「有符号距离」的符号失去意义。

射线法不依赖符号，只问一件事：**从这个点往四周看，是不是到处都是皮？**
但直接打 26 条射线太糙（0.31 和 0.35 这种读数分不清是缺一片还是稀疏）。
改成**方位分桶**：把骨轴周围切成 `--bins` 个扇区，统计每个扇区在半径 R 内有没有顶点。
  `cover`     有顶点的扇区 / 总扇区（=「这一圈皮占了几成」）
  `med_r_mm`  扇区内顶点到骨轴的距离中位数（=「皮离骨多远」）
  `n`         参与统计的顶点数（=「这一圈到底有没有几何」）

实测（丛雨，R=70mm）：`thigh.L` cover=1.00/n=1395 → 包住；`hand.L` cover=0.17/n=53 → 裸的；
`shin.L` cover=0.50 → 只包了内侧一半。三个读数与渲染图一致，这是距离法给不出的分辨率。

判据（半径按骨长自适应：R = clamp(len×0.6, 12mm, 110mm)；R 大于骨长会把邻指/手掌
算进这一圈，指骨就永远「露」——这是第一版的坑，实测指骨 cover 0.25 全是误判）：
  `EXPOSED` cover < 0.60           骨露在外面，摆几度就穿出去
  `PARTIAL` 0.60 ≤ cover < 0.90    半边有皮（开口袖、单面壳）
  `FAR`     cover ≥ 0.90 且 med_r > 150mm   一圈都有皮，但都在很远——骨在空腔中央
  `COVERED` 其余                   正常被包住
"""
import json
import sys
from pathlib import Path

try:
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import math
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import write_json, parse_kv_argv  # noqa: E402

COVER_REV = 2
BINS = 12
R_MIN_MM, R_MAX_MM, R_FACTOR = 12.0, 110.0, 0.6
EXPOSED_COVER = 0.60
PARTIAL_COVER = 0.90
COVER_FAR_MM = 150.0   # 覆盖判定：骨离自己顶点超过这个距离算「没盖住」
SAMPLE_T = (0.2, 0.5, 0.8)
MIN_LEN_MM = 40.0          # 短于此的骨（指骨、脚趾）顶点密度撑不满方位桶，不判
CHAIN_PREFIX = {"leg": ("thigh", "shin", "foot", "toe", "pelvis"),
                "arm": ("shoulder", "upper_arm", "forearm", "hand"),
                "hand": ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb"),
                "torso": ("spine", "chest", "neck", "head")}


def cover_verdict(cover, med_r_mm, exposed=EXPOSED_COVER, partial=PARTIAL_COVER, far_mm=COVER_FAR_MM):
    if cover < exposed:
        return "EXPOSED"
    if cover < partial:
        return "PARTIAL"
    if med_r_mm is not None and med_r_mm > far_mm:
        return "FAR"
    return "COVERED"


def auto_radius(bone_len_mm, lo=R_MIN_MM, hi=R_MAX_MM, factor=R_FACTOR):
    """半径按骨长自适应：指骨 8mm 不能和股骨 140mm 用同一个 70mm，否则手永远「包住」。"""
    return min(hi, max(lo, bone_len_mm * factor))


def azimuth_profile(points, head, tail, radius_mm, bins=BINS, with_profile=False):
    """points: [(x,y,z)]（世界）→ (cover, med_r_mm, n)。

    只统计「沿骨轴 ∈ [-0.05, len+0.05] 且到轴 ≤ radius」的点，按方位角分桶。
    cover = 有顶点的桶 / bins：这就是「这一圈皮占了几成」，不需要判定法线朝向。
    """
    h = np.asarray(head, float)
    t = np.asarray(tail, float)
    ax = t - h
    ln = float(np.linalg.norm(ax))
    if ln < 1e-9 or not points:
        return (0.0, None, 0, "." * bins) if with_profile else (0.0, None, 0)
    ax = ax / ln
    up = np.array([0.0, 0.0, 1.0]) if abs(ax[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(ax, up)
    e1 = e1 / (np.linalg.norm(e1) or 1.0)
    e2 = np.cross(ax, e1)
    P = np.asarray(points, float)
    d = P - h
    u = d @ ax
    proj = d - np.outer(u, ax)
    r = np.linalg.norm(proj, axis=1)
    keep = (u > -0.05) & (u < ln + 0.05) & (r <= radius_mm / 1000.0) & (r > 1e-6)
    if not keep.any():
        return (0.0, None, 0, "." * bins) if with_profile else (0.0, None, 0)
    ang = np.arctan2(proj[keep] @ e2, proj[keep] @ e1)
    idx = ((ang + np.pi) / (2 * np.pi) * bins).astype(int) % bins
    hit = np.zeros(bins, bool)
    hit[idx] = True
    cov = float(hit.sum()) / bins
    med = float(np.median(r[keep]) * 1000.0)
    if with_profile:
        # 桶串：桶 0 = 方位角 -180°，按逆时针。中间连续几个 '.' = 那一侧整片没面。
        return cov, med, int(keep.sum()), "".join("#" if x else "." for x in hit)
    return cov, med, int(keep.sum())


def chain_of(bone_name):
    """DEF-shin.L → ("leg","L")；用于 --isolate leg.L 只看该区间的皮。"""
    n = bone_name.replace("DEF-", "")
    for chain, prefixes in CHAIN_PREFIX.items():
        if any(n.startswith(p) for p in prefixes):
            return chain
    return None


def _isolate_keep(bone_name, isolate):
    """isolate 形如 leg.L / arm.R：返回该区间全部顶点组名（含 .001 变体）。"""
    want_chain, _, want_side = isolate.partition(".")
    keep = set()
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for g in ob.vertex_groups:
            c = chain_of(g.name)
            if c != want_chain:
                continue
            side = "L" if g.name.endswith(".L") or g.name.endswith(".L.001") else (
                "R" if g.name.endswith(".R") or g.name.endswith(".R.001") else "")
            if want_side and side != want_side:
                continue
            keep.add(g.name)
    return keep


def in_scope(bone_name, isolate):
    """isolate 给定时，只有该区间的骨参与判定；其余标 SKIPPED，不进 EXPOSED 计数。"""
    if not isolate:
        return True
    want_chain, _, want_side = isolate.partition(".")
    if chain_of(bone_name) != want_chain:
        return False
    if not want_side:
        return True
    side = "L" if (bone_name.endswith(".L") or bone_name.endswith(".L.001")) else (
        "R" if (bone_name.endswith(".R") or bone_name.endswith(".R.001")) else "")
    return side == want_side


def _points_of(meshes, keep_groups=None):
    """收集可见网格顶点；keep_groups 给定时只取「主导骨落在该集合」的顶点（区间隔离）。"""
    pts = []
    for ob in meshes:
        mw = ob.matrix_world
        names = [g.name for g in ob.vertex_groups]
        if keep_groups is None:
            pts += [tuple(mw @ v.co) for v in ob.data.vertices]
            continue
        for v in ob.data.vertices:
            if not v.groups:
                continue
            top = max(v.groups, key=lambda g: g.weight)
            if names[top.group] in keep_groups:
                pts.append(tuple(mw @ v.co))
    return pts


def _main(o):
    from riglib import is_hidden, mesh_children, pick_armature

    bins = int(o.get("bins", BINS))
    rfix = o.get("radius")
    quiet = "quiet" in o
    arm = pick_armature()
    cand = [m for m in mesh_children(arm) if not m.name.startswith("WGT-")]
    meshes = [m for m in cand if not is_hidden(m)]
    hidden_skipped = len(cand) - len(meshes)
    if not meshes:
        print("NO_MESH")
        return 2
    isolate = o.get("isolate")
    keep = _isolate_keep(None, isolate) if isolate else None
    pts = _points_of(meshes, keep)
    meta = {"hidden_skipped": hidden_skipped, "isolate": o.get("isolate"), "iso_pts": len(pts)}
    if not pts:
        print("NO_POINTS")
        return 2
    aw = arm.matrix_world
    rows = []
    for b in arm.data.bones:
        if not b.use_deform:
            continue
        if not in_scope(b.name, isolate):
            rows.append(dict(bone=b.name, len_mm=round((aw @ b.tail_local - aw @ b.head_local).length * 1000.0, 1),
                             radius_mm=None, cover=None, med_r_mm=None, n=0, prof="", verdict="SKIPPED"))
            continue
        h, t = aw @ b.head_local, aw @ b.tail_local
        ln_mm = (t - h).length * 1000.0
        R = float(rfix) if rfix else auto_radius(ln_mm)
        # 整根骨一次算：分段会让短段的桶空着，把「包住」误判成「露」
        if ln_mm < MIN_LEN_MM:
            # 2026-12-11：`prof` 原来只在上面的 else 分支绑定——短骨走到这里会
            # UnboundLocalError（整轮 cover 直接崩），或更糟：沿用上一根骨的 prof，
            # 输出一张「有剖面但属于别的骨」的假读数。统一在这里清空。
            cov, med, n, prof = None, None, 0, ""
            v = "THIN_BONE"
        else:
            cov, med, n, prof = azimuth_profile(pts, h, t, R, bins, with_profile=True)
            v = cover_verdict(cov, med)
        rows.append(dict(bone=b.name, len_mm=round(ln_mm, 1), radius_mm=round(R, 1),
                         cover=None if cov is None else round(cov, 2),
                         med_r_mm=None if med is None else round(med, 1),
                         n=n, prof=prof, verdict=v))
    return rows, quiet, o, meta


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    _r = _main(o)
    if not isinstance(_r, tuple):
        return _r
    rows, quiet, o, meta = _r
    bad = [r for r in rows if r["verdict"] == "EXPOSED"]
    part = [r for r in rows if r["verdict"] == "PARTIAL"]
    far = [r for r in rows if r["verdict"] == "FAR"]
    hand_bad = [r for r in bad if any(k in r["bone"] for k in ("hand", "palm"))]
    thin = [r for r in rows if r["verdict"] == "THIN_BONE"]
    skipped = [r for r in rows if r["verdict"] == "SKIPPED"]
    doc = {"tool_rev": COVER_REV, **meta,
           "bins": int(o.get("bins", BINS)),
           "n_deform": len(rows), "exposed": len(bad), "partial": len(part), "far": len(far),
           "exposed_hand": len(hand_bad), "thin_skipped": len(thin),
           "judged": len(rows) - len(thin) - len(skipped), "skipped": len(skipped), "bones": rows}
    if not quiet:
        order = sorted([r for r in rows if r["cover"] is not None], key=lambda r: (r["cover"], r["bone"]))
        for r in order:
            if r["verdict"] == "COVERED":
                continue                            # 只打有问题的，否则 73 行刷屏
            print(f"COVER {r['bone']:<20} cover={r['cover']:>4.2f} med_r={str(r['med_r_mm']):>7}mm "
                  f"n={r['n']:>5} R={r['radius_mm']:>5.1f} [{r['prof']}] → {r['verdict']}")
    print(f"COVER deform={len(rows)} judged={len(rows) - len(thin) - len(skipped)} EXPOSED={len(bad)} "
          f"PARTIAL={len(part)} FAR={len(far)} thin_skip={len(thin)} exposed_hand={len(hand_bad)} "
          f"hidden_skipped={meta['hidden_skipped']} isolate={meta['isolate'] or '-'} pts={meta['iso_pts']}")
    if o.get("out"):
        print(f"json → {write_json(o['out'], doc, indent=1)}")
    return 3 if ("strict" in o and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
