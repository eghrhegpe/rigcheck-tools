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
  `FAR`     cover ≥ 0.90 且 med_r > min(150, 0.75×R)   一圈都有皮，但都在很远——骨在空腔中央
  `COVERED` 其余                   正常被包住

2026-12-19 修订（审查 P1）：
  · 轴向容差原来硬编码 ±50mm（比短骨本身还长）：12 个顶点全在骨起点后方 40mm 也能拿 100%
    覆盖。现在改成相对式 `margin = min(50mm, 0.25×骨长)`；
  · `FAR` 原来门限 150mm 而自动半径最大 110mm → 默认半径下永不可达。现在同时接受
    `0.75×R` 的半径相对门限（cover_verdict 传 radius_mm 时启用）；
  · 新增二维柱面覆盖场 `coverage_field()`：骨轴 × 方位角 C(s,θ)，逐轴向分片报 cover，
    直接指出「哪一段、哪个方向没被包住」（`slice_cover` / `slice_min_cover` 落盘）。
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
from bone_geom import axis_frame, world_seg, world_verts  # noqa: E402
from rigcheck_util import write_json, parse_kv_argv  # noqa: E402

COVER_REV = 2
BINS = 12
R_MIN_MM, R_MAX_MM, R_FACTOR = 12.0, 110.0, 0.6
EXPOSED_COVER = 0.60
PARTIAL_COVER = 0.90
COVER_FAR_MM = 150.0   # 覆盖判定：骨离自己顶点超过这个距离算「没盖住」
FAR_R_FRAC = 0.75      # 半径相对门限：med_r > 0.75×R 也算 FAR（否则默认 R≤110 时 150 永不可达）
AXIAL_MARGIN_FRAC = 0.25   # 轴向容差占骨长的比例（上限仍是旧的 50mm）
AXIAL_MARGIN_MAX_M = 0.05
# 2026-12-19 第二轮：轴向容差已相对化，指骨（20–35mm）可以判了——原来 40mm 把整类指骨跳过。
MIN_LEN_MM = 10.0          # 只有短于 10mm 的退化骨（方位桶撑不满）不判
CHAIN_PREFIX = {"leg": ("thigh", "shin", "foot", "toe", "pelvis"),
                "arm": ("shoulder", "upper_arm", "forearm", "hand"),
                "hand": ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb"),
                "torso": ("spine", "chest", "neck", "head")}


def cover_verdict(cover, med_r_mm, exposed=EXPOSED_COVER, partial=PARTIAL_COVER, far_mm=COVER_FAR_MM,
                  radius_mm=None):
    """半径给定时 FAR 门限取 min(far_mm, FAR_R_FRAC×radius_mm)，让 FAR 在默认半径下可达。"""
    if cover < exposed:
        return "EXPOSED"
    if cover < partial:
        return "PARTIAL"
    thr = far_mm if radius_mm is None else min(far_mm, FAR_R_FRAC * float(radius_mm))
    if med_r_mm is not None and med_r_mm > thr:
        return "FAR"
    return "COVERED"


def auto_radius(bone_len_mm, lo=R_MIN_MM, hi=R_MAX_MM, factor=R_FACTOR):
    """半径按骨长自适应：指骨 8mm 不能和股骨 140mm 用同一个 70mm，否则手永远「包住」。"""
    return min(hi, max(lo, bone_len_mm * factor))


def axial_margin(ln):
    """轴向容差（米）：相对骨长 25%，但不超过旧的 50mm——短骨不再被 ±50mm 吃掉。"""
    return min(AXIAL_MARGIN_MAX_M, AXIAL_MARGIN_FRAC * float(ln))


def _hit_bins(proj_sel, e1, e2, bins):
    """proj_sel: (n,3) 已投影到「垂直骨轴平面」的分量 → 每个方位桶是否有点（bool[bins]）。"""
    ang = np.arctan2(proj_sel @ e2, proj_sel @ e1)
    idx = ((ang + np.pi) / (2 * np.pi) * bins).astype(int) % bins
    hit = np.zeros(bins, bool)
    hit[idx] = True
    return hit


def _axis_proj(points, head, tail, radius_mm):
    """一次性投影：返回 (ax, e1, e2, ln, u, proj, r) 或 None（退化/无点）。"""
    h = np.asarray(head, float)
    t = np.asarray(tail, float)
    ax, e1, e2, ln = axis_frame(h, t)
    P = np.asarray(points, float)
    if ax is None or len(P) == 0:
        return None
    d = P - h
    u = d @ ax
    proj = d - np.outer(u, ax)
    r = np.linalg.norm(proj, axis=1)
    return e1, e2, ln, u, proj, r


def azimuth_profile(points, head, tail, radius_mm, bins=BINS, with_profile=False):
    """points: [(x,y,z)]（世界）→ (cover, med_r_mm, n)。

    只统计「沿骨轴 ∈ [-margin, len+margin] 且到轴 ≤ radius」的点，按方位角分桶；
    margin = axial_margin(len)。cover = 有顶点的桶 / bins：这就是「这一圈皮占了几成」。
    """
    empty = (0.0, None, 0, "." * bins) if with_profile else (0.0, None, 0)
    ap = _axis_proj(points, head, tail, radius_mm)
    if ap is None:
        return empty
    e1, e2, ln, u, proj, r = ap
    mg = axial_margin(ln)
    keep = (u > -mg) & (u < ln + mg) & (r <= radius_mm / 1000.0) & (r > 1e-6)
    if not keep.any():
        return empty
    hit = _hit_bins(proj[keep], e1, e2, bins)
    cov = float(hit.sum()) / bins
    med = float(np.median(r[keep]) * 1000.0)
    if with_profile:
        # 桶串：桶 0 = 方位角 -180°，按逆时针。中间连续几个 '.' = 那一侧整片没面。
        return cov, med, int(keep.sum()), "".join("#" if x else "." for x in hit)
    return cov, med, int(keep.sum())


def coverage_field(points, head, tail, radius_mm, bins=BINS, slices=3):
    """二维柱面覆盖场 C(s,θ)：把骨轴均分 `slices` 段，每段各算一次方位覆盖。

    返回 {"slice_cover": [每段 cover], "slice_min": 最小段 cover, "slice_prof": [每段桶串]}。
    用于定位「哪一段、哪个方向没被包住」——单一角度直方图把整根骨合在一起，看不见轴向分布。
    2026-12-19 第二轮：投影/方位角只算一次，切片只是按 u 取掩码（原来每片重算整套向量）。
    """
    n = max(1, int(slices))
    empty = {"slice_cover": [0.0] * n, "slice_min": 0.0, "slice_prof": ["." * bins] * n}
    ap = _axis_proj(points, head, tail, radius_mm)
    if ap is None:
        return empty
    e1, e2, ln, u, proj, r = ap
    mg = axial_margin(ln)
    inr = (r <= radius_mm / 1000.0) & (r > 1e-6)
    ang = np.arctan2(proj @ e2, proj @ e1)          # 一次算好，切片复用
    idx_all = ((ang + np.pi) / (2 * np.pi) * bins).astype(int) % bins
    covers, profs = [], []
    for i in range(n):
        lo = -mg + (ln + 2 * mg) * i / n
        hi = -mg + (ln + 2 * mg) * (i + 1) / n
        sel = (u > lo) & (u <= hi) & inr
        if not sel.any():
            covers.append(0.0)
            profs.append("." * bins)
            continue
        hit = np.zeros(bins, bool)
        hit[idx_all[sel]] = True
        covers.append(float(hit.sum()) / bins)
        profs.append("".join("#" if x else "." for x in hit))
    return {"slice_cover": [round(c, 2) for c in covers], "slice_min": min(covers), "slice_prof": profs}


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
    """收集可见网格顶点的世界坐标 (N,3)；keep_groups 给定时只取「主导骨落在该集合」的顶点（区间隔离）。"""
    parts = []
    for ob in meshes:
        co = world_verts(ob)             # 世界坐标，foreach_get 向量化（bone_geom 唯一实现）
        if keep_groups is None:
            parts.append(co)
            continue
        names = [g.name for g in ob.vertex_groups]
        keep_idx = []
        for v in ob.data.vertices:
            if not v.groups:
                continue
            top = max(v.groups, key=lambda g: g.weight)
            if names[top.group] in keep_groups:
                keep_idx.append(v.index)
        if keep_idx:
            parts.append(co[np.asarray(keep_idx, dtype=np.int64)])
    if not parts:
        return np.zeros((0, 3), dtype=float)
    return np.vstack(parts)


def _main(o):
    from riglib import is_hidden, mesh_children
    from bone_geom import pick_armature

    bins = int(o.get("bins", BINS))
    rfix = o.get("radius")
    quiet = "quiet" in o
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE")
        return 2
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
    if len(pts) == 0:
        print("NO_POINTS")
        return 2
    rows = []
    for b in arm.data.bones:
        if not b.use_deform:
            continue
        h, t = world_seg(arm, b)         # 骨端世界坐标（顶点也是世界坐标；bone_geom 唯一口径）
        if not in_scope(b.name, isolate):
            rows.append(dict(bone=b.name, len_mm=round(float(np.linalg.norm(t - h)) * 1000.0, 1),
                             radius_mm=None, cover=None, med_r_mm=None, n=0, prof="", verdict="SKIPPED"))
            continue
        ln_mm = float(np.linalg.norm(t - h)) * 1000.0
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
            v = cover_verdict(cov, med, radius_mm=R)
        fld = (coverage_field(pts, h, t, R, bins) if cov is not None
               else {"slice_cover": [], "slice_min": None, "slice_prof": []})
        rows.append(dict(bone=b.name, len_mm=round(ln_mm, 1), radius_mm=round(R, 1),
                         cover=None if cov is None else round(cov, 2),
                         med_r_mm=None if med is None else round(med, 1),
                         n=n, prof=prof,
                         slice_cover=fld["slice_cover"], slice_min=fld["slice_min"],
                         verdict=v))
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
    return 1 if ("strict" in o and bad) else 0     # 1=asset_fail（第三轮对齐 core.verdict.RC）


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main()))
