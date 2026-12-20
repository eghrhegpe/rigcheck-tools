# AI生成
"""part_measure.py — 身体尺寸读数：把「腰围/腿长/脚长」这类论据变成可复算的数

    python3 _rigcheck/tools/part/part_measure.py <x.obj> --waist-band 0.50,0.75 --out m.json

为什么（docs/914）：区域数量、覆盖率、碎片率都不是语义质量的证明。人工签 region 时
需要一个**独立的物理量纲**做旁证：这块带子 15.5mm 厚，脚长 140mm、身高 1170mm，
比例合不合理能算；「鞋口在 63.6mm」也要能对着踝高读数看。

只读几何，不给名分：
  - 全部按上方向轴算（part_seg.infer_up_axis 唯一实现），不再写死 z；
  - 切面用**边与平面求交**得到的轮廓点，不是顶点——顶点落在 2mm 带里的数量太少，
    会把「一层」量成几十个点（第一版实测：一层只剩 87 个格）；
  - 「腰围」不叫腰围：报 band 内最窄的**凸包周长**，band 由人给；
  - 「腿长」不猜关节：用分腿高度（横截面 1 块 → 2 块且持续 3 层）当代理量；
  - 每个数都带步长/最小面积，能重算。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from proc_io import write_json  # noqa: E402
import part_manifest as PM  # noqa: E402
import part_seg as PS  # noqa: E402
from core.topo import components as _components  # noqa: E402  并查集唯一实现
from rigcheck_util import ensure_utf8_stdio, load_obj_faces, repo_rel  # noqa: E402


def _edges(faces):
    """面表 → 唯一边（0-based 顶点对）。"""
    e = set()
    for f in faces:
        n = len(f)
        for i in range(n):
            a, b = f[i] - 1, f[(i + 1) % n] - 1
            e.add((a, b) if a < b else (b, a))
    return np.array(sorted(e), dtype=np.int64)


def _hull(points):
    """凸包（monotone chain），返回逆时针点列。2D。"""
    pts = sorted(set((float(x), float(y)) for x, y in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _hull_perim_area(h):
    if len(h) < 3:
        return 0.0, 0.0
    p = 0.0
    a = 0.0
    for i in range(len(h)):
        x1, y1 = h[i]
        x2, y2 = h[(i + 1) % len(h)]
        p += ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        a += x1 * y2 - x2 * y1
    return p, abs(a) / 2.0


def _components_2d(pts, cell_mm=6.0):
    """按格邻接（8 邻接）把轮廓点分组，返回每组点列表。"""
    cells = {}
    for x, y in pts:
        cells.setdefault((int(x // cell_mm), int(y // cell_mm)), []).append((x, y))
    seen, groups = set(), []
    for c in cells:
        if c in seen:
            continue
        stack, mem = [c], []
        seen.add(c)
        while stack:
            a, b = stack.pop()
            mem.extend(cells[(a, b)])
            for nb in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1),
                       (a + 1, b + 1), (a - 1, b - 1), (a + 1, b - 1), (a - 1, b + 1)):
                if nb in cells and nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        groups.append(mem)
    return groups


def slice_profile(verts, faces, up_i=1, step_mm=5.0):
    """沿上方向轴切片：边与平面求交 → 整层轮廓的凸包周长/面积/宽深。

    为什么整层取凸包、不做点距分组：粗网格下相邻交点可能相距 >6mm，按 6mm 格分组会把
    一只脚切成 4 段（第一版实测每层 3–4 个「部件」）。分层结构改用下面的**网格连通**判据，
    切片只负责「周长/宽度随高度怎么变」。
    """
    v = np.asarray(verts, dtype=float) * 1000.0
    up = v[:, up_i]
    hz = [i for i in range(3) if i != up_i]
    E = _edges(faces)
    y1, y2 = up[E[:, 0]], up[E[:, 1]]
    lo_e, hi_e = np.minimum(y1, y2), np.maximum(y1, y2)
    lo, hi = float(up.min()), float(up.max())
    rows = []
    for yv in np.arange(lo, hi + 1e-9, step_mm):
        m = (lo_e <= yv) & (hi_e > yv)
        if not m.any():
            rows.append({"up_mm": round(float(yv - lo), 1), "points": 0})
            continue
        i0, i1 = E[m, 0], E[m, 1]
        ta, tb = up[i0], up[i1]
        t = (yv - ta) / np.where(tb - ta == 0, 1e-12, tb - ta)
        p = v[i0] + (v[i1] - v[i0]) * t[:, None]
        pts = [(float(p[k, hz[0]]), float(p[k, hz[1]])) for k in range(len(p))]
        per, area = _hull_perim_area(_hull(pts))
        gx = [q[0] for q in pts]
        gy = [q[1] for q in pts]
        rows.append({"up_mm": round(float(yv - lo), 1), "points": len(pts),
                     "perimeter_mm": round(per, 1), "area_mm2": round(area, 1),
                     "width_mm": round(max(gx) - min(gx), 1),
                     "depth_mm": round(max(gy) - min(gy), 1)})
    return rows


def cross_section(verts, faces, up_i=1, height_mm=0.0):
    """原始网格在「离地 height_mm」处的真实截面（水平平面与边求交）。

    为什么单独成函数（用户 12-15 裁决）：`ground_contact` 是**实际接触面**，`cross_section(h)`
    是**该高度的真实截面**，两者不能互相冒充。向上扩张接地块会造出一个随参数变化的体积，
    测到的就不再是原始网格。
    无交（镂空/该高度以上没有几何）→ None，绝不插值补造。
    """
    v = np.asarray(verts, dtype=float) * 1000.0
    up = v[:, up_i]
    lo = float(up.min())
    yv = lo + float(height_mm)
    hz = [i for i in range(3) if i != up_i]
    E = _edges(faces)
    n1, n2 = up[E[:, 0]], up[E[:, 1]]
    m = (np.minimum(n1, n2) <= yv) & (np.maximum(n1, n2) > yv)
    if not m.any():
        return None
    i0, i1 = E[m, 0], E[m, 1]
    ta, tb = up[i0], up[i1]
    t = (yv - ta) / np.where(tb - ta == 0, 1e-12, tb - ta)
    p = v[i0] + (v[i1] - v[i0]) * t[:, None]
    pts = [(float(p[k, hz[0]]), float(p[k, hz[1]])) for k in range(len(p))]
    per, area = _hull_perim_area(_hull(pts))
    gx = [q[0] for q in pts]
    gy = [q[1] for q in pts]
    return {"height_mm": round(float(height_mm), 1), "points": len(pts),
            "perimeter_mm": round(per, 1), "area_mm2": round(area, 1),
            "width_mm": round(max(gx) - min(gx), 1), "depth_mm": round(max(gy) - min(gy), 1)}


def _below_components(faces, upv, level, min_verts=30):
    """高度 level 以下的顶点连通块（网格连通，不是空间距离）。返回 [[顶点索引…]…]。

    并查集走 `core.topo.components` 唯一实现（2026-12-14 收编，本地副本已删）。
    """
    pairs, used = set(), set()
    for f in faces:
        vs = [i - 1 for i in f]
        if any(upv[i] > level for i in vs):
            continue
        used.update(vs)
        for i in range(len(vs)):
            a, b = vs[i], vs[(i + 1) % len(vs)]
            pairs.add((a, b) if a < b else (b, a))
    if not used:
        return []
    order = sorted(used)
    idx = {v: k for k, v in enumerate(order)}
    labels, _sizes = _components(len(order), [(idx[a], idx[b]) for a, b in pairs])
    groups = {}
    for v, lab in zip(order, labels):
        groups.setdefault(int(lab), []).append(v)
    return [g for g in groups.values() if len(g) >= min_verts]


def leg_merge_height(faces, upv, lo, hi, min_verts=30):
    """两腿合流高度：最低 2% 高度处有两个脚块，二分找「它们第一次连通」的高度。

    为什么不用「全层连通」：裙摆是另一块几何，会让连通块数变成 3，把判决点推到腰上。
    这里只追踪**两只脚所在的块**，问它们何时并到一起。结果仍是网格连通事实，不是关节位置。
    返回 (高度mm, 脚块顶点数)，脚块不足两块时返回 (None, ...)。
    """
    base = lo + 0.02 * (hi - lo)
    groups = _below_components(faces, upv, base, min_verts)
    if len(groups) < 2:
        return None, [len(g) for g in groups]
    groups.sort(key=lambda g: -len(g))
    A, B = set(groups[0]), set(groups[1])

    def merged(level):
        for g in _below_components(faces, upv, level, 1):
            gs = set(g)
            if gs & A and gs & B:
                return True
        return False

    if not merged(hi):
        return None, [len(A), len(B)]
    a, b = base, hi
    for _ in range(20):
        mid = (a + b) / 2
        if merged(mid):
            b = mid
        else:
            a = mid
    return (b - lo) * 1000.0, [len(A), len(B)]


_MERGE_NOTE = {
    "OK": "",
    "NOT_APPLICABLE_MULTISHELL": "两脚属于不同壳（多壳资产把腿做成独立件），合流高度不适用",
    "NO_VALID_INTERSECTION": "测量范围内没有可用的双脚截面（脚不接地或低于最小顶点数）",
    "NOT_MERGING_IN_RANGE": "两脚同壳，但在 2%–65% 高度内始终未连通（中间有断开或极细连接）",
}


def _merge_failure(faces, upv, lo, hi, min_verts):
    """合流高度为 None 时给原因码，不把几种失败都压成一个 null（用户 12-15 裁决）。

    判据：2% 高度处有没有两个脚块 → 有则再看它们是否**同壳**（同一全局连通块）。
    """
    base = lo + 0.02 * (hi - lo)
    small = _below_components(faces, upv, base, min_verts)
    if len(small) < 2:
        return "NO_VALID_INTERSECTION"
    whole = _below_components(faces, upv, hi, 1)
    whole.sort(key=lambda g: -len(g))
    lab = {}
    for i, g in enumerate(whole):
        for v in g:
            lab[v] = i
    a = lab.get(min(small[0]), -1)
    b = lab.get(min(small[1]), -2)
    return "NOT_APPLICABLE_MULTISHELL" if a != b else "NOT_MERGING_IN_RANGE"


def measure(obj, step_mm=5.0, waist_band=(0.50, 0.75), min_verts=30, sections_mm=None):
    nv, (xs, ys, zs), faces, _remap, _nq = load_obj_faces(obj)
    axes = (xs, ys, zs)
    up_i, asym = PS.infer_up_axis(axes)
    upv = axes[up_i]
    lo, hi = min(upv), max(upv)
    h = (hi - lo) * 1000.0
    verts = [(x, y, z) for x, y, z in zip(xs, ys, zs)]
    rows = slice_profile(verts, faces, up_i, step_mm)

    # 脚：最低 2% 高度以下的连通块（网格连通），每块一个 bbox
    feet = []
    for g in _below_components(faces, upv, lo + 0.02 * (hi - lo), min_verts):

        pts = [verts[i] for i in g]
        hz = [k for k in range(3) if k != up_i]
        w = (max(p[hz[0]] for p in pts) - min(p[hz[0]] for p in pts)) * 1000
        d = (max(p[hz[1]] for p in pts) - min(p[hz[1]] for p in pts)) * 1000
        feet.append({"verts": len(g), "length_mm": round(max(w, d), 1), "width_mm": round(min(w, d), 1),
                     "top_mm": round((max(p[up_i] for p in pts) - lo) * 1000, 1)})
    feet.sort(key=lambda d: -d["verts"])

    split, foot_sizes = leg_merge_height(faces, upv, lo, hi, min_verts)
    merge_status = "OK"
    if split is None:
        merge_status = _merge_failure(faces, upv, lo, hi, min_verts)

    secs = []
    for hh in sections_mm or ():
        cs = cross_section(verts, faces, up_i, hh)
        secs.append({"height_mm": hh, "section": cs})

    b0, b1 = waist_band[0] * h, waist_band[1] * h
    band = [r for r in rows if b0 <= r["up_mm"] <= b1 and r.get("perimeter_mm")]
    narrow = min(band, key=lambda r: r["perimeter_mm"], default=None)
    low = None
    if split is not None:
        cands = [r for r in rows if 20.0 <= r["up_mm"] <= split and r.get("perimeter_mm")]
        if cands:
            low = min(cands, key=lambda r: r["perimeter_mm"])

    return {
        "asset": repo_rel(obj), "sha256": PM.sha256_file(obj), "faces": len(faces),
        "axis": {"up_axis": "xyz"[up_i],
                 "asymmetry": {k: round(asym[i], 3) for i, k in enumerate("xyz")},
                 "height_mm": round(h, 1)},
        "params": {"step_mm": step_mm, "min_verts": min_verts, "waist_band": list(waist_band),
                   "note": "切面周长/面积为整层轮廓凸包（手贴腿时会把手算进去）；"
                           "分腿高度是「下层网格何时连通」的二分结果，不是关节位置"},
        "ground_contact": [{**f, "definition": "GROUND_CONTACT_ONLY"} for f in feet],
        "ground_patches": feet,          # 旧名保留（历史读数对齐），语义同 ground_contact
        "leg_merge_height_mm": round(split, 1) if split is not None else None,
        "foot_patch_verts": foot_sizes,
        "leg_length_proxy_mm": round(h - split, 1) if split is not None else None,
        "merge_status": merge_status,
        "merge_note": _MERGE_NOTE.get(merge_status, ""),
        "foot": {"note": "接地块长短边 = 最低 2% 高度处连通块 bbox；厚底鞋这里只量到接触面"},
        "narrowest_in_band": ({"up_mm": narrow["up_mm"], "perimeter_mm": narrow["perimeter_mm"],
                               "width_mm": narrow["width_mm"], "depth_mm": narrow["depth_mm"]}
                              if narrow else None),
        "narrowest_below_split": ({"up_mm": low["up_mm"], "perimeter_mm": low["perimeter_mm"],
                                   "width_mm": low["width_mm"], "depth_mm": low["depth_mm"]}
                                  if low else None),
        "sections": secs,
        "profile": rows,
    }


def report(rep) -> str:
    if "error" in rep:
        return f"[MEAS] {rep['asset']}：{rep['error']}"
    a, feet = rep["axis"], rep["ground_patches"]
    n, s = rep["narrowest_in_band"], rep["narrowest_below_split"]
    lines = [f"[MEAS] {rep['asset']} · {rep['faces']} 面 · 上方向 {a['up_axis']} · 高 {a['height_mm']} mm"]
    for i, f in enumerate(feet[:2], 1):
        lines.append(f"  接地块 {i}（2% 高以下连通块）：长 {f['length_mm']} × 宽 {f['width_mm']} mm，顶点 {f['verts']}，顶端 {f['top_mm']} mm")
    lines.append(f"  两腿合流高度 {rep['leg_merge_height_mm']} mm（脚块顶点 {rep.get('foot_patch_verts')}）" if rep['leg_merge_height_mm'] is not None else
                 f"  两腿合流高度：不可测（{rep.get('merge_note')}）")
    if n:
        lines.append(f"  band 内最窄：{n['up_mm']} mm 处 周长 {n['perimeter_mm']} mm（宽 {n['width_mm']} / 深 {n['depth_mm']}）")
    if s:
        lines.append(f"  腿段最窄（20mm–合流高度）：{s['up_mm']} mm 处 周长 {s['perimeter_mm']} mm")
    if rep.get("merge_status") and rep["merge_status"] != "OK":
        lines.append(f"  合流状态 {rep['merge_status']}：{rep.get('merge_note')}")
    for sec in rep.get("sections") or []:
        cs = sec["section"]
        if cs is None:
            lines.append(f"  截面 {sec['height_mm']} mm：无交（null，不插值）")
        else:
            lines.append(f"  截面 {sec['height_mm']} mm：周长 {cs['perimeter_mm']} / 面积 {cs['area_mm2']} / "
                         f"宽 {cs['width_mm']} 深 {cs['depth_mm']}（{cs['points']} 交点）")
    return "\n".join(lines)


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    obj = argv[0]

    def opt(flag, default=None):
        return argv[argv.index(flag) + 1] if flag in argv else default

    wb = tuple(float(x) for x in opt("--waist-band", "0.50,0.75").split(","))
    secs = [float(x) for x in opt("--sections", "").split(",") if x.strip()]
    rep = measure(obj, float(opt("--step", 5.0)), wb, int(opt("--min-verts", 30)), secs)
    print(report(rep))
    if opt("--out"):
        Path(opt("--out")).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(opt("--out")), rep, indent=1, newline=True)
        print(f"[out] {opt('--out')}（含 {len(rep.get('profile', []))} 层剖面）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())