# -*- coding: utf-8 -*-
"""si_split.py — 自交按「同件自卷 / 跨件层叠」拆开，并按法向深度分档（只读，纯 Python）

## 为什么需要这一件

`s3gate` 的 `SELF_INTERSECT` 是**单一 0 容忍**判据：只要 `intersection_pairs > 0` 就 `BLOCKED`。
2026-12-15 实测四版特莉波卡白模（同一生成线、同一风格诉求）**4/4 全部 BLOCKED**：

    v1 7,724 / v2 6,731 / v3 7,358 / v4 8,301 处真穿模

一个把整条生成线 100% 判死的门禁不具区分力——这与本仓 2026-12-09 记过的
「非流形一手遮天」（判据非对称 → 几乎件件可中）是同一种病：**判据没分层，数字就不分派责任**。

本工具不加判据、不改 `s3gate` 的判定，只把同一批穿模拆成两列：

  · `same`  —— 同一连通件内部自卷（责任：回生成端 / 改模）
  · `cross` —— 两个不同件之间穿插（责任：衣层贴合，本地做 clearance / push-out）

再按**法向深度**（`depth_rel` = 深度 / 包围盒对角线）分档，回答「这么多处里有多少是真的穿出去」：

    v3：8,191 对里深度 >1% 对角线（≈13 mm）的只有 106 对，p50 深度 0.108%（≈1.4 mm）

## 口径与陷阱

1. **面号对齐**：`self_intersect` 把多边形扇形三角化后编号；本工具按同一个 `_tri_fan` 顺序
   重建 `三角 → 多边形` 映射，再经 `part_peek.analyze(vertex_maps=True)` 的 `vertex_comp`
   取面所属连通件。多边形含洞（三角化顺序变化）时会偏一件，故输出里带 `mismatch` 自检：
   面数与 `tri2poly` 长度对不上直接报错，不静默。
2. **跨件 ≠ 缺陷**：衣层压在身体上、荷叶边压裙面，在 AI 一次性生成里是常态；是否可接受
   取决于 `--min-depth-rel` 这条线，**这条线归人定**（ADR-013/014 的先例：阈值不批准就留 null）。
   默认 1% 只是"先给个能比的尺"，不是验收门。
3. **件间判定用的是连通件，不是语义件**：Tripo 白模的 85 件是连通的碎壳，不是"袖/裙/发"。
   所以本工具回答"是不是同一个壳自己在卷"，不回答"哪件衣服穿模了"。
4. **深度线按边长尺度定，不按固定 mm 也不按固定对角线比例**（2026-12-15 定）：
   `depth_lines` 默认扫 0.5×/1×/2× **中位边长**。三条线对应三种处置：
   - `< 0.5×边` —— 小于顶点间距，网格分辨率表达不了，只能靠法线偏置/材质或整体 push-out；
   - `0.5×–1×` —— 半条边到一条边，逐点 clearance 可修，记读数不判死；
   - `> 1×` —— 至少一整个面跑到另一侧，几何上可见，必须改几何；
   - `> 2×` —— 整片穿出，本地 clearance 修不动，回生成端或改摆桩。
   固定 2 mm 在 1.45 m 高的角色上等于 0.26 条边（全落在不可见区，判死等于全否）；
   1% 对角线在同类角色上 = 13 mm ≈ 1.7 条边，反而把真穿放过去。尺度线才随 Q 版/巨人的尺寸自动走。

5. **不改闸**：本工具退出码只表达"跑通/跑不通"，不表达 pass/fail。

## 用法

    python _rigcheck/si_split.py <x.obj> [--min-depth-rel=0.01] [--lines-mm=2,5.2,10.4]
                                 [--json out.json] [--max-candidates=0]

输出（stdout）：一版一行总览 + TOP 跨件对；`--json` 落全量。
"""
from __future__ import annotations

import collections
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_PARTS = os.path.join(_HERE, "part")
if _PARTS not in sys.path:
    sys.path.insert(0, _PARTS)

REV = 1
DEFAULT_MIN_DEPTH_REL = 0.01   # 「深穿」参考线；不是验收门，见口径 2


def _sha16(path):
    try:
        from rigcheck_util import sha256_of
        return sha256_of(path, short=16)
    except ImportError:                 # 只用标准库兜底，其余异常照常抛
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()[:16]


def parse_kv_argv(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, kv


def _faces_of_obj(path):
    """OBJ 面表（顶点号 1-based）。只用于把三角号折回多边形号。"""
    faces = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("f "):
                faces.append([int(t.split("/")[0]) for t in ln.split()[1:]])
    return faces


def _verts_of_obj(path):
    """OBJ 顶点表（0-based）。只用于算边长尺度，不参与穿模判定。"""
    vs = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("v "):
                q = ln.split()
                vs.append((float(q[1]), float(q[2]), float(q[3])))
    return vs


def _edge_scale_mm(verts, faces):
    """中位/平均边长（去重无向边，mm）。深度线按它定，才随资产尺度自动走。"""
    seen = set()
    L = []
    for fc in faces:
        n = len(fc)
        for i in range(n):
            a, b = fc[i], fc[(i + 1) % n]
            if not (0 < a <= len(verts) and 0 < b <= len(verts)):
                continue
            k = (a, b) if a < b else (b, a)
            if k in seen:
                continue
            seen.add(k)
            pa, pb = verts[a - 1], verts[b - 1]
            L.append(((pa[0] - pb[0]) ** 2 + (pa[1] - pb[1]) ** 2 + (pa[2] - pb[2]) ** 2) ** 0.5)
    if not L:
        return None, None
    L.sort()
    return 1000.0 * L[len(L) // 2], 1000.0 * sum(L) / len(L)


def _tri2poly(faces):
    """与 self_intersect._tri_fan 同序：多边形 i 贡献 len-2 个三角。"""
    m = []
    for pi, f in enumerate(faces):
        m.extend([pi] * max(0, len(f) - 2))
    return m


def split(path, min_depth_rel=DEFAULT_MIN_DEPTH_REL, eps_rel=None, max_candidates=0, lines_mm=None):
    import self_intersect as SI
    import part_peek

    kw = {"max_candidates": None if not max_candidates else max_candidates, "max_report": 10 ** 9}
    if eps_rel is not None:
        kw["eps_rel"] = float(eps_rel)
    si = SI.check_file(path, **kw)

    pk = part_peek.analyze(path, vertex_maps=True)
    vc, parts = pk["vertex_comp"], pk["parts"]
    faces = _faces_of_obj(path)
    t2p = _tri2poly(faces)
    if len(t2p) != si["triangles"]:
        raise SystemExit("si_split: 三角数对不上（%d vs %d）——多边形三角化顺序变了，先修口径再跑"
                         % (len(t2p), si["triangles"]))

    def comp_of(tri):
        pi = t2p[tri]
        cs = [vc[v - 1] for v in faces[pi] if 0 <= v - 1 < len(vc)]
        return collections.Counter(cs).most_common(1)[0][0] if cs else -1

    diag_mm = si.get("diag", 0) * 1000
    ev = [e for e in (si.get("evidence") or []) if e.get("face_b") is not None]
    same = cross = deep_same = deep_cross = 0
    pair_hits = collections.Counter()
    pair_dep = collections.defaultdict(list)
    depths = []
    dm = []          # (深度 mm, 是否同件)
    for e in ev:
        a, b = comp_of(e["face_a"]), comp_of(e["face_b"])
        dr = float(e.get("depth_rel") or 0.0)
        depths.append(dr)
        dm.append((dr * diag_mm, a == b))
        k = tuple(sorted((a, b)))
        pair_hits[k] += 1
        pair_dep[k].append(dr)
        if a == b:
            same += 1
            deep_same += dr > min_depth_rel
        else:
            cross += 1
            deep_cross += dr > min_depth_rel

    top = []
    for (a, b), n in pair_hits.most_common(10):
        ds = sorted(pair_dep[(a, b)])
        top.append({
            "a": a, "b": b,
            "a_faces": parts[a]["faces"] if 0 <= a < len(parts) else None,
            "b_faces": parts[b]["faces"] if 0 <= b < len(parts) else None,
            "a_y": parts[a]["y_band"] if 0 <= a < len(parts) else None,
            "b_y": parts[b]["y_band"] if 0 <= b < len(parts) else None,
            "hits": n, "depth_rel_p50": ds[len(ds) // 2],
        })
    depths.sort()
    med_mm, mean_mm = _edge_scale_mm(_verts_of_obj(path), faces)
    # 深度线：默认取 0.5×/1×/2× 中位边长。理由见 docstring「尺度线」一节——
    # 固定 mm 不随资产缩放走，1% 对角线在大头身角色上又偏宽（本资产 1% = 1.7 条边 = 13 mm）。
    if lines_mm is None:
        lines_mm = []
        if med_mm:
            lines_mm = [0.5 * med_mm, med_mm, 2.0 * med_mm]
    lines_mm = [float(x) for x in (lines_mm or [])]
    depth_lines = []
    for mm in lines_mm:
        depth_lines.append({
            "mm": round(mm, 2),
            "rel_of_diag": round(mm / diag_mm, 6) if diag_mm else None,
            "same": sum(1 for d, sm in dm if sm and d > mm),
            "cross": sum(1 for d, sm in dm if (not sm) and d > mm),
        })
    pct = lambda q: depths[min(len(depths) - 1, int(q * len(depths)))] if depths else 0.0
    return {
        "file": path, "tool": "si_split", "rev": REV,
        "src_sha16": _sha16(path),
        "triangles": si["triangles"], "parts": len(parts),
        "pairs": si["intersection_pairs"], "unique": si["unique_intersections"],
        "same": same, "cross": cross,
        "deep_same": deep_same, "deep_cross": deep_cross,
        "min_depth_rel": min_depth_rel,
        "depth_rel_p50": pct(0.5), "depth_rel_p90": pct(0.9),
        "depth_rel_rel_max": depths[-1] if depths else 0.0,
        "diag_mm": diag_mm,
        "median_edge_mm": round(med_mm, 2) if med_mm else None,
        "mean_edge_mm": round(mean_mm, 2) if mean_mm else None,
        "depth_lines": depth_lines,
        # 给下游（s3_pick / variant_select）一个稳定字段名：1× 中位边长这条线才是「几何上可见」的界。
        "same_gt1edge": (depth_lines[1]["same"] if len(depth_lines) == 3 else None) if lines_mm else None,
        "cross_gt1edge": (depth_lines[1]["cross"] if len(depth_lines) == 3 else None) if lines_mm else None,
        "top_pairs": top,
        "note": "same=同件自卷（回生成端/改模）；cross=跨件层叠（本地 clearance）；min_depth_rel 是参考线不是门",
    }


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio     # 同目录模块，缺了就不该跑
    ensure_utf8_stdio()
    pos, kv = parse_kv_argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/si_split.py <x.obj> [--min-depth-rel=0.01] [--json out.json]")
        return 2
    path = pos[0]
    if not os.path.exists(path):
        print("si_split: 找不到 %s" % path)
        return 2
    lines = kv.get("lines_mm")
    lines = [float(x) for x in lines.replace("，", ",").split(",") if x.strip()] if lines else None
    r = split(path,
              min_depth_rel=float(kv.get("min_depth_rel", DEFAULT_MIN_DEPTH_REL)),
              eps_rel=kv.get("eps_rel"),
              max_candidates=int(kv.get("max_candidates", 0) or 0),
              lines_mm=lines)
    tot = (r["same"] + r["cross"]) or 1     # 分母用「去重对」，不是 si 的 pairs（两者口径不同）
    print("SI-SPLIT %s：%d 对去重穿模（si 计 %d 处）= 同件自卷 %d（%.0f%%）+ 跨件层叠 %d（%.0f%%）"
          % (os.path.basename(path), tot, r["pairs"], r["same"], 100.0 * r["same"] / tot,
             r["cross"], 100.0 * r["cross"] / tot))
    print("        深度 >%.1f%% 对角线的：同件 %d / 跨件 %d；p50 %.3f%%、p90 %.3f%%、max %.3f%%（对角线 %.0f mm）"
          % (100 * r["min_depth_rel"], r["deep_same"], r["deep_cross"],
             100 * r["depth_rel_p50"], 100 * r["depth_rel_p90"], 100 * r["depth_rel_rel_max"], r["diag_mm"]))
    if r.get("median_edge_mm"):
        print("        边长尺度：中位 %.2f mm / 平均 %.2f mm（深度线默认 0.5×/1×/2× 中位边长）"
              % (r["median_edge_mm"], r["mean_edge_mm"]))
        for L in r["depth_lines"]:
            print("          线 %6.2f mm（对角 %.4f%%）：同件 %d / 跨件 %d"
                  % (L["mm"], 100 * (L["rel_of_diag"] or 0), L["same"], L["cross"]))
    print("        件数 %d；TOP 对（y=件重心归一高度）：" % r["parts"])
    for t in r["top_pairs"][:6]:
        print("          #%s(%s面,y=%.2f) × #%s(%s面,y=%.2f)：%d 处，depth p50 %.3f%%"
              % (t["a"], t["a_faces"], t["a_y"] or 0, t["b"], t["b_faces"], t["b_y"] or 0,
                 t["hits"], 100 * t["depth_rel_p50"]))
    if kv.get("json"):
        out = os.path.abspath(kv["json"])
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print("        → %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())