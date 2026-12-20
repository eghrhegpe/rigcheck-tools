# -*- coding: utf-8 -*-
"""core/buried_sheet.py — G1 开放片埋入/闭壳采样与件面索引的共享实现（纯 numpy，单源）。

从 tools/gate/g1gate.py 下沉：domain 层的 mesh_selfint_true_depth 需要同一套
`_shell_boundary_band` / `_mesh_parts` / `buried_sheet_rows`，不再反向导入 tools.gate。
"""
from __future__ import annotations

UNIT_MM = 1000.0      # 模型单位 = 米（四版 diag 1330 mm 实测印证）


def emit_row(checks, code, level, detail, action="", exec="OK", evidence=None):
    """level 在入口就归一到三态：JSON/判词/下游 manifest 都只该见到 PASS｜PASS_WITH_LIMITS｜BLOCKED。
    例外：未知等级是编程错误，宁可当场炸，不要静默降级成提醒。

    2026-12-13 加 exec：检查抛异常却判 PASS，等于「没验证」冒充「验过了」。
    不变式写在**这一个函数里**——散在各分支的 if 迟早会漏一处，这里漏不了。

    2026-12-15 加 evidence：BLOCKED 判词的 action 写着「按 evidence 的 face_a/face_b 定位」，
    但 SELF_INTERSECT 分支从没把 `SI.check_file` 已经算出来的 evidence 递出来（实测 v2 有
    6,731 处穿模、JSON 里一个坐标都没有），照着判词找位置的人只能空手。
    """
    level = {"OK": "PASS", "WARN": "PASS_WITH_LIMITS"}.get(level, level)
    if level not in ("PASS", "PASS_WITH_LIMITS", "BLOCKED"):
        raise ValueError(f"[g1gate] 未知判定等级 {level!r}（{code}）：只许 PASS / PASS_WITH_LIMITS / BLOCKED")
    if exec not in ("OK", "UNVERIFIED", "SKIPPED"):
        raise ValueError(f"[g1gate] 未知执行状态 {exec!r}（{code}）：只许 OK / UNVERIFIED / SKIPPED")
    if exec == "UNVERIFIED" and level == "PASS":
        raise ValueError(f"[g1gate] {code}: 检查未验证（{exec}）却判 PASS —— 未验证不得冒充通过")
    row = {"code": code, "level": level, "detail": detail, "action": action, "exec": exec}
    if evidence:
        row["evidence"] = evidence
    checks.append(row)


BURIED_MIN_FRAC = 0.05      # 低于此算擦边穿透，不单独列行

BURIED_MAX_SAMPLES = 600    # 每对件按面积均匀抽样的三角形上限（真实件可达万面）

BURIED_RECHECK_MIN_FRAC = 0.03  # 诊断范围，不是门禁阈值

BURIED_RECHECK_MAX_PAIRS = 8

BURIED_RECHECK_MAX_WORK = 24_000_000  # 每模型实际送入绕数的点×目标三角形数预算

BURIED_TARGET_MAX_TRIANGLES = 2_000

BURIED_TARGET_MAX_BROAD_WORK = 250_000



def _shell_boundary_band(vertices):
    """Radius of the scale-relative tie-break for G1 occupancy."""
    import numpy as np
    return float(np.linalg.norm(np.ptp(vertices, axis=0))) * 1e-7



def _points_in_closed_shell(points, tris, *, reserve=None):
    """Strict interior of a consistently oriented closed shell; surface contact is not burial.

    reserve(cost)：可选预算回调，只在样点真正进入绕数计算前上报「样点数 × 目标三角形数」。
    """
    import numpy as np
    from core.si_geom import closest_dists, winding_numbers

    vertices = tris.reshape(-1, 3)
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    band = _shell_boundary_band(vertices)
    # An enclosing shell's box is a necessary condition. Do not nudge a sample
    # to one arbitrarily chosen side of its wall.
    near_box = ((points >= lo) & (points <= hi)).all(axis=1)
    inside = np.zeros(len(points), dtype=bool)
    if near_box.any():
        if reserve is not None:
            reserve(int(near_box.sum()) * len(tris))
        indices = np.arange(len(vertices)).reshape(-1, 3)
        inside[near_box] = np.abs(winding_numbers(points[near_box], vertices, indices)) > 0.5
        if inside.any():
            dist, _, _, _ = closest_dists(points[inside], vertices, indices)
            inside[inside] = dist > band
    return inside



class _PartFaceIndex:
    """Lazily bucket polygon references by the first valid vertex's component."""

    def __init__(self, faces):
        self.faces = faces
        self.by_part = None

    def for_part(self, component, nverts, vc):
        if self.by_part is None:
            buckets = {}
            for face in self.faces:
                first = next((v for v in face if 0 < v <= nverts), None)
                if first is not None:
                    buckets.setdefault(vc[first - 1], []).append(face)
            self.by_part = buckets
        return self.by_part.get(component, ())



def _mesh_parts(pa, faces):
    """Reuse the component map from the primary geometry pass."""
    import numpy as np
    vc = pa.get("vertex_comp") or []
    coords = pa.get("coords") or []
    parts = pa.get("parts") or []
    bins = {}
    for vi, ci in enumerate(vc):
        if 0 <= vi < len(coords):
            bins.setdefault(ci, []).append(vi)
    pts = {ci: np.array([coords[v] for v in vs], dtype=float) for ci, vs in bins.items()}
    return coords, vc, parts, _PartFaceIndex(faces), pts



def _part_tris(faces, coords, vc, ci):
    """件 → (M,3,3) 三角顶点数组。"""
    import numpy as np
    out = []
    n = len(coords)
    selected = faces.for_part(ci, n, vc) if isinstance(faces, _PartFaceIndex) else faces
    for fv in selected:
        vs = [v - 1 for v in fv if 0 < v <= n]
        if not vs or vc[vs[0]] != ci:
            continue
        for k in range(1, len(vs) - 1):
            out.append((coords[vs[0]], coords[vs[k]], coords[vs[k + 1]]))
    return np.array(out, dtype=float) if out else None



def _subdivide(tris, depth):
    """三角形 4 分裂 depth 次 → 面积均分，用于把「质心要么全内要么全外」的量化误差压下去。

    不做这一步，2 面片的读数只有 0/50/100 三档（实测：横穿盒的片读成 50%，真值 33%）。
    """
    import numpy as np
    for _ in range(max(0, int(depth))):
        a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        tris = np.concatenate([
            np.stack([a, ab, ca], axis=1),
            np.stack([ab, b, bc], axis=1),
            np.stack([ca, bc, c], axis=1),
            np.stack([ab, bc, ca], axis=1),
        ])
    return tris



def _buried_sheet_samples(triangles):
    """Return geometry-ordered sample centroids and their relative area weights."""
    import numpy as np

    # Reject exact zero-area input before midpoint rounding can create
    # spurious area. Do not introduce a minimum size for real triangles.
    x = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    triangles = triangles[(x != 0).any(axis=1)]
    if not len(triangles):
        return np.empty((0, 3)), np.empty(0), 0.0

    depth = 0
    while (len(triangles) << (2 * depth)) < BURIED_MAX_SAMPLES and depth < 4:
        depth += 1
    tris = _subdivide(triangles, depth)
    area = 0.5 * np.linalg.norm(
        np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)
    valid = area > 0
    tris, area = tris[valid], area[valid]
    centers = tris.mean(axis=1)
    total_area = float(area.sum())
    if len(area) <= BURIED_MAX_SAMPLES:
        return centers, area, total_area

    # Geometry order rather than OBJ face order; canonical vertices break tied centers.
    vertex_order = np.lexsort((tris[:, :, 2], tris[:, :, 1], tris[:, :, 0]), axis=1)
    canonical = np.take_along_axis(tris, vertex_order[:, :, None], axis=1).reshape(-1, 9)
    order = np.lexsort((*canonical.T[::-1], area, centers[:, 2], centers[:, 1], centers[:, 0]))
    cumulative = np.cumsum(area[order])
    total = cumulative[-1]
    steps = (np.arange(BURIED_MAX_SAMPLES) + 0.5) * (total / BURIED_MAX_SAMPLES)
    selected = np.searchsorted(cumulative, steps)
    # Every stratum represents the same area. Unit weights make hit / sample count
    # independent of model scale, including exactly 30/600 and 180/600.
    return centers[order[selected]], np.ones(BURIED_MAX_SAMPLES, dtype=np.int64), total_area



def buried_sheet_rows(mesh_parts, checks, *, on_positive=None, recheck_candidates=None):
    """开放片穿进闭合件体内（含「两端都在体外、中段埋在体内」的夹墙）。

    缺口来源：自交只抓「面互相穿过」的接触对，闭合件内部的夹墙没有接触面；内含壳要求
    整件被包住，插一半的片它不管。本行按**面积占比**说这件事——片状件有多大比例的面积
    侵入发生在闭合件内，这是可测量的事实，不是「看起来像」。

    判法：开放件 j × 闭合件 i（bbox 相交）→ j 的三角形按面积抽 ≤600 个质心 → 用绕数
    判定向一致的闭壳内外 → Σ(体内面积)/Σ(抽样面积)。≥5% 才出行，≥30% 视为显著（需目检取舍：
    袖子/发片少量穿进躯干是正常的，成片的夹墙不是）。
    """
    try:
        coords, vc, parts, faces, pts = mesh_parts
        if not vc or not coords or len(parts) < 2:
            return []
        def is_closed(ci):
            p = parts[ci]
            return p.get("boundary_edges") == 0 and bool(
                p.get("volume") or p.get("flip_edges") or p.get("nonmanifold_edges"))

        def bbox_ok(b):
            return bool(b) and len(b) == 6

        def overlap(b1, b2):
            return all(b1[k] < b2[k + 1] and b2[k] < b1[k + 1] for k in range(0, 6, 2))

        rows = []
        buried_mm2 = {}
        untrusted = set()
        measured = False
        targets = [(i, pi, pi["bbox"]) for i, pi in enumerate(parts)
                   if i in pts and is_closed(i) and bbox_ok(pi.get("bbox"))]
        for j, pj in enumerate(parts):
            bj = pj.get("bbox")
            if j not in pts or not bbox_ok(bj) or is_closed(j):
                continue
            # 检测不到闭合候选件时，不扫描面表，也不生成细分样点。
            overlapping = [(i, pi, bi) for i, pi, bi in targets if overlap(bj, bi)]
            if not overlapping:
                continue
            tris_j = _part_tris(faces, coords, vc, j)
            if tris_j is None or not len(tris_j):
                continue
            cen, ar, source_area = _buried_sheet_samples(tris_j)
            tot = float(ar.sum())
            if tot <= 0:
                continue
            for i, pi, _bi in overlapping:
                if (pi.get("flip_edges") != 0 or pi.get("nonmanifold_edges") != 0
                        or not pi.get("volume")):
                    untrusted.add(i)
                    continue
                tris_i = _part_tris(faces, coords, vc, i)
                if tris_i is None or len(tris_i) < 4:
                    untrusted.add(i)
                    continue
                hit = _points_in_closed_shell(cen, tris_i)
                measured = True
                frac = float(ar[hit].sum()) / tot
                if recheck_candidates is not None and BURIED_RECHECK_MIN_FRAC <= frac < BURIED_MIN_FRAC:
                    recheck_candidates.append((frac, j, i, source_area * UNIT_MM ** 2))
                if frac >= BURIED_MIN_FRAC:
                    if on_positive is not None:
                        on_positive(j, i, cen[hit], tris_i)
                    buried_mm2[j, i] = (frac * source_area) * UNIT_MM ** 2
                    bj_ = pj.get("bbox")
                    rows.append((frac, j, i, len(tris_j),
                                 tuple(round((bj_[k] + bj_[k + 1]) / 2, 3) for k in range(0, 6, 2))))
        rows.sort(reverse=True)
    except (OSError, ValueError, IndexError, KeyError) as e:
        emit_row(checks, "BURIED_SHEET_READ", "PASS_WITH_LIMITS",
             f"开放片体内侵入判据异常 {type(e).__name__}: {e}（未验证）", exec="UNVERIFIED")
        return []
    if untrusted:
        shell_ids = "、".join(f"#{i}" for i in sorted(untrusted)[:3])
        emit_row(checks, "BURIED_SHEET_READ" if rows else "BURIED_SHEET", "PASS_WITH_LIMITS",
             f"{len(untrusted)} 个相邻闭壳绕向或拓扑不可信（例：件 {shell_ids}），未验证埋入面积",
             "先核对这些壳的法线绕向和非流形边，再复测埋入；不要按零埋入处置", exec="UNVERIFIED")
        if not rows:
            return []
    if not rows:
        detail = (f"已测件对未检出 ≥{int(BURIED_MIN_FRAC * 100)}% 的埋入面积"
                  if measured else "无可测的开放片与相邻闭壳件对，本项不判整模")
        emit_row(checks, "BURIED_SHEET", "PASS", detail)
        return []
    sig = [r for r in rows if r[0] >= 0.30]
    top = "；".join(f"件 #{j}（{n} 三角，@({c[0]},{c[1]},{c[2]})）{f * 100:.0f}% 面积在闭合件 #{i} 体内"
                    f"（约 {buried_mm2[j, i]:.3g} mm²）"
                    for f, j, i, n, c in rows[:3])
    emit_row(checks, "BURIED_SHEET", "PASS_WITH_LIMITS",
         f"{len(rows)} 对「开放片×闭合件」超线（显著 {len(sig)} 对）：{top}",
         ("按件号优先目检显著项，核对是否露穿或妨碍动作；@ 是开放片包围盒中心，不是穿入点"
          if sig else "按件号复核是否为正常搭接；不要仅按面积比例返工；@ 是开放片包围盒中心，不是穿入点"))
    return rows
