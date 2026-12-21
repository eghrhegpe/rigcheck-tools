# -*- coding: utf-8 -*-
"""whitebox_challenge.py — 白模判据的可控缺陷挑战集（真实资产副本，只读）。

    python diagnostics/experiment/whitebox_challenge.py \
        --json out.json --md out.md [--limit N] [--si-assets 0]

## 为什么需要

22 份真实报告的判词全是 BLOCKED，只有阳性样本、没有阴性对照，也没有「只注入一个
已知缺陷」的样本——因此无法回答某条判据到底是**真的抓到了这个缺陷**，还是对整类
资产一律亮灯。本实验对 `rigcheck-reports/gate` 引用的真实资产做**内存外的临时副本**，
每个副本只追加一块几十面的可控几何（或重复少量面），构造成对样本：

  duplicate_faces       基线 vs 重复 2 片真实面         → 期望 DUP_SHELL 翻红
  buried_sheet_normal   盒 + 盒外开放片（阴性对照）      → 期望不增加 BURIED_SHEET 对数
  buried_sheet_defect   同一盒 + 片移入盒内（单一改动）  → 期望 +1 对、显著 +1
  buried_threshold_4    跨盒面片，盒内面积占比 4%        → 期望不超 5% 线
  buried_threshold_6    跨盒面片，盒内面积占比 6%        → 期望超线
  inner_shell_normal    两闭合盒分离（阴性对照）         → 期望不增加 INNER_SHELL 候选
  inner_shell_defect    小盒移入大盒内（单一改动）       → 期望 +1 个候选
  self_intersect_normal 两个旋转盒分离（阴性对照）       → 期望深穿数不增加（全量自交，慢）
  self_intersect_defect 两盒重叠（单一改动）             → 期望深穿数增加
  weld_normal           追加 2 个独立微盒（阴性对照）     → 期望 WELD_STUCK 阻断状态不变
  weld_defect           追加 110 个独立微盒              → 干净基线期望 WELD_STUCK 翻 BLOCKED

只改临时副本，不改原资产、reports/ 或生产常量；除指定目标判据外，其余行只作旁证记录。
"""

from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402
_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

import argparse
import contextlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

EXPERIMENT = "whitebox_challenge"
import paths_hash as _ph  # noqa: E402
_ROOTS = _ph.get_roots()
DEFAULT_REPORTS = str(_ROOTS.reports_root / "gate")
DEFAULT_ASSET_ROOT = str(_ROOTS.assets_root)

BOX_V = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
         (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
BOX_F = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]
# 旋转立方体 / 开放片：板面在 y=cy 平面，沿 x 跨过盒右表面。
_BOX_F_T = [tuple(q) for q in BOX_F]
_SHEET_F = [(1, 2, 3), (1, 3, 4)]


def _box(center, edge, rot=0.0):
    cx, cy, cz = center
    h = edge / 2.0
    c, s = math.cos(rot), math.sin(rot)
    verts = []
    for x, y, z in BOX_V:
        X, Z = x * h, z * h
        verts.append((cx + X * c - Z * s, cy + y * h, cz + X * s + Z * c))
    return verts, _BOX_F_T


def _sheet_xz(x0, x1, y, z0, z1):
    """y=const 平面上的开放矩形片（两三角、同向绕序）。"""
    verts = [(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)]
    return verts, _SHEET_F


def read_obj_layout(text):
    """返回 (顶点数, bbox)；bbox = (minx,maxx,miny,maxy,minz,maxz)。"""
    nv = 0
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for line in text.splitlines():
        if not line.startswith("v "):
            continue
        p = line.split()
        if len(p) < 4:
            continue
        xyz = (float(p[1]), float(p[2]), float(p[3]))
        nv += 1
        for k in range(3):
            lo[k] = min(lo[k], xyz[k])
            hi[k] = max(hi[k], xyz[k])
    if not nv:
        raise ValueError("OBJ 没有顶点")
    return nv, (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])


def write_variant(src_path, dst_path, blocks=(), dup_faces=0):
    """复制真实 OBJ 到临时路径，追加 blocks（顶点 + 局部面索引）或复制前 N 片 f 行。"""
    text = Path(src_path).read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    nv, _bbox = read_obj_layout(text)
    out = list(lines)
    cur = nv
    for verts, faces in blocks:
        for v in verts:
            out.append("v %.6f %.6f %.6f" % v)
        for face in faces:
            out.append("f " + " ".join(str(cur + i) for i in face))
        cur += len(verts)
    if dup_faces:
        faces = [ln for ln in lines if ln.startswith("f ")][:int(dup_faces)]
        out.extend(faces)
    Path(dst_path).write_text("\n".join(out) + "\n", encoding="utf-8")
    return dst_path


def variant_blocks(bbox, ext):
    """由资产 bbox 生成各挑战家族放在资产右侧空白区的 blocks。"""
    minx, maxx, miny, maxy, minz, maxz = bbox
    cy, cz = (miny + maxy) / 2.0, (minz + maxz) / 2.0
    right = maxx + 0.05 * ext
    family = {}
    # 埋入片：闭合盒 edge=0.08*ext；片在盒内（defect）或盒外（normal）。
    edge = 0.08 * ext
    c = (right + edge / 2.0, cy, cz)
    half_w = 0.3 * edge
    sheet_in = _sheet_xz(c[0] - half_w, c[0] + half_w, cy, cz - half_w, cz + half_w)
    sheet_out = _sheet_xz(right + 2.0 * edge, right + 2.0 * edge + 2 * half_w,
                          cy, cz - half_w, cz + half_w)
    box = _box(c, edge)
    family["buried_normal"] = [box, sheet_out]
    family["buried_defect"] = [box, sheet_in]
    # 阈值片：宽 W=0.6*edge，从左跨过盒右表面；盒内宽 = frac * W。
    W = 0.6 * edge
    x_right_face = c[0] + edge / 2.0
    zh = 0.25 * edge
    for frac in (0.04, 0.06):
        inside = frac * W
        x0 = x_right_face - inside
        family["threshold_%g" % round(frac * 100)] = [
            box, _sheet_xz(x0, x0 + W, cy, cz - zh, cz + zh)]
    # 内含壳：大盒 edge_big=0.12*ext，小盒 edge_small=0.04*ext。
    bigL, smallL = 0.12 * ext, 0.04 * ext
    big_c = (right + bigL / 2.0, cy, cz)
    big = _box(big_c, bigL)
    small_in = _box(big_c, smallL)
    small_out = _box((right + bigL + 0.03 * ext + smallL / 2.0, cy, cz), smallL)
    family["inner_normal"] = [big, small_out]
    family["inner_defect"] = [big, small_in]
    # 自交：两旋转盒，分离 vs 重叠。
    L = 0.06 * ext
    c1 = (right + 0.8 * L, cy, cz)
    sep = _box((c1[0] + 2.5 * L, cy, cz), L, rot=0.4)
    ovl = _box((c1[0] + 0.3 * L, cy, cz), L, rot=0.4)
    family["si_normal"] = [_box(c1, L), sep]
    family["si_defect"] = [_box(c1, L), ovl]
    # WELD_STUCK：追加独立、互不接触（间距 >0.5mm）的微盒，改变连通块数量。
    e = max(0.004 * ext, 0.002)
    step = 2.2 * e
    def _micro_boxes(n):
        return [_box((right + e / 2.0 + k * step, cy, cz), e) for k in range(n)]
    family["weld_normal"] = _micro_boxes(2)
    family["weld_defect"] = _micro_boxes(110)
    return family


def _check_map(result):
    return {c["code"]: c for c in result.get("checks", [])}


def _detail_level(result, code):
    c = _check_map(result).get(code)
    if c is None:
        return None
    return dict(level=c.get("level"), exec=c.get("exec"), detail=c.get("detail", ""))


def parse_metrics(result):
    """把各判据行里的数字读成可比较的计数；不认识的文案返回 0（并保留原文）。"""
    cm = _check_map(result)

    def det(code):
        return (cm.get(code) or {}).get("detail", "")

    bd = det("BURIED_SHEET")
    m = re.search(r"(\d+)\s*对「开放片×闭合件」超线（显著\s*(\d+)\s*对）", bd)
    buried_pairs, buried_sig = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    m = re.search(r"内含壳候选\s*(\d+)\s*件", det("INNER_SHELL"))
    inner = int(m.group(1)) if m else 0
    m = re.search(r"重复面\s*(\d+)\s*片", det("DUP_SHELL"))
    dup = int(m.group(1)) if m else 0
    m = re.search(r"深穿\s*(\d+)\s*处", det("SELF_INTERSECT"))
    si_deep = int(m.group(1)) if m else 0
    wrow = _check_map(result).get("WELD_STUCK") or {}
    weld_flag = 1 if wrow.get("level") == "BLOCKED" else 0
    return {"buried_pairs": buried_pairs, "buried_significant": buried_sig,
            "inner_candidates": inner, "duplicate_faces": dup,
            "self_intersect_deep": si_deep, "weld_stuck_flag": weld_flag}


@contextlib.contextmanager
def _skip_self_intersect(skip):
    env = {"SKIP_SELF_INTERSECT": "1"} if skip else {}
    old = os.environ.get("SKIP_SELF_INTERSECT")
    try:
        if skip:
            os.environ["SKIP_SELF_INTERSECT"] = "1"
        elif old is not None:
            os.environ.pop("SKIP_SELF_INTERSECT", None)
        yield
    finally:
        if skip:
            if old is None:
                os.environ.pop("SKIP_SELF_INTERSECT", None)
            else:
                os.environ["SKIP_SELF_INTERSECT"] = old
        elif old is not None:
            os.environ["SKIP_SELF_INTERSECT"] = old


def _run_variant(g1gate, path, *, skip_si=True):
    with _skip_self_intersect(skip_si):
        r = g1gate.gate(str(path))
    return r


def audit_asset(src_path, tmpdir, *, with_si=False):
    """对单个真实资产做完整成对挑战；返回该资产的读数与各判据变化。"""
    from tools.gate import g1gate

    text = Path(src_path).read_text(encoding="utf-8", errors="ignore")
    nv, bbox = read_obj_layout(text)
    minx, maxx, miny, maxy, minz, maxz = bbox
    ext = max(maxx - minx, maxy - miny, maxz - minz)
    blocks = variant_blocks(bbox, ext)
    tmp = Path(tmpdir)

    def run(name, blks, dup=0, skip_si=True):
        p = tmp / (name + ".obj")
        write_variant(src_path, p, blks, dup_faces=dup)
        r = _run_variant(g1gate, p, skip_si=skip_si)
        return {"metrics": parse_metrics(r), "rows": {
            code: _detail_level(r, code) for code in
            ("DUP_SHELL", "BURIED_SHEET", "INNER_SHELL", "SELF_INTERSECT", "PART_WARN")},
            "verdict": r.get("verdict")}

    base = run("base", ())
    out = {"file": str(src_path), "base": base, "variants": {}}
    if with_si:
        out["base_si"] = run("base_si", (), skip_si=False)
    out["variants"]["dup_defect"] = run("dup", (), dup=2)
    for key, blks in blocks.items():
        if key.startswith("si_"):
            if not with_si:
                continue
            out["variants"][key] = run(key, blks, skip_si=False)
        else:
            out["variants"][key] = run(key, blks)
    return out


def summarize(assets):
    """按家族汇总：正常对照假阳数 / 缺陷检出数 / 每资产 delta。"""
    checks = {
        "duplicate_faces": ("base", "dup_defect", "duplicate_faces", "positive"),
        "buried_normal": ("base", "buried_normal", "buried_pairs", "negative"),
        "buried_defect": ("base", "buried_defect", "buried_significant", "positive"),
        "threshold_4": ("base", "threshold_4", "buried_pairs", "negative"),
        "threshold_6": ("base", "threshold_6", "buried_pairs", "positive"),
        "inner_normal": ("base", "inner_normal", "inner_candidates", "negative"),
        "inner_defect": ("base", "inner_defect", "inner_candidates", "positive"),
        "si_normal": ("base_si", "si_normal", "self_intersect_deep", "negative"),
        "si_defect": ("base_si", "si_defect", "self_intersect_deep", "positive"),
        "weld_normal": ("base", "weld_normal", "weld_stuck_flag", "negative"),
        "weld_defect": ("base", "weld_defect", "weld_stuck_flag", "positive"),
    }
    rows = []
    for name, (bkey, vkey, metric, expect) in checks.items():
        deltas = []
        hits = 0
        tested = 0
        for a in assets:
            v = a["variants"].get(vkey)
            b = a.get(bkey)
            if v is None or b is None:
                continue
            # weld_defect 只在基线未阻断的资产上评价（已阻断资产无法再"翻红"）。
            if name == "weld_defect" and b["metrics"].get(metric, 0) != 0:
                continue
            tested += 1
            d = v["metrics"][metric] - b["metrics"][metric]
            deltas.append(d)
            if expect == "positive":
                hits += int(d > 0)
            else:
                hits += int(d == 0)
        rows.append({"case": name, "expect": expect, "metric": metric,
                     "tested": tested, "expected_count": hits,
                     "rate": (hits / tested) if tested else None,
                     "deltas": deltas,
                     "min_delta": min(deltas) if deltas else None,
                     "max_delta": max(deltas) if deltas else None})
    return rows


def to_markdown(doc):
    lines = ["# 白模判据可控缺陷挑战集（真实资产副本）", "",
             "- 入口：`diagnostics/experiment/whitebox_challenge.py`；资产数 %d" % len(doc["assets"]),
             "- 每样本只在真实 OBJ 副本上追加一块几十面的几何或重复 2 片真实面；原资产不改。",
             "- 非自交家族以 `SKIP_SELF_INTERSECT=1` 跳过自交（该行记 UNVERIFIED，不影响其它判据）；"
             "自交家族全量运行。",
             "", "| 挑战 | 期望 | 指标 | 阳性/阴性命中 | 命中率 | delta 范围 |",
             "|---|---|---|---|---|---|"]
    for r in doc["summary"]:
        rate = "-" if r["rate"] is None else "%.1f%%" % (r["rate"] * 100)
        delta = "-" if not r["deltas"] else "%s..%s" % (r["min_delta"], r["max_delta"])
        lines.append("| %s | %s | %s | %d/%d | %s | %s |" % (
            r["case"], "检出" if r["expect"] == "positive" else "不误报",
            r["metric"], r["expected_count"], r["tested"], rate, delta))
    lines += ["", "- 阳性=delta>0（判据对注入缺陷有反应）；阴性=delta==0（对照不引入额外命中）。",
              "- `buried_defect` 统计显著对数增量；`buried_normal`/阈值 4% 统计超线对数增量；"
              "阈值 6% 统计超线对数增量。",
              "- `weld_normal` 在全部 22 个资产上评价；`weld_defect` 只在基线 WELD_STUCK "
              "未阻断的 11 个资产上评价（已阻断基线无法再翻红）。",
              "- 只读副本上目标判据的增量，不等同真实资产人工真值标注。", ""]
    return "\n".join(lines) + "\n"


def find_report_assets(reports_dir, asset_root):
    out = []
    for p in sorted(Path(reports_dir).glob("*/*_g1gate.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        f = d.get("file")
        if not f:
            continue
        cand = Path(asset_root) / f
        if cand.suffix.lower() == ".obj" and cand.exists():
            out.append(str(cand))
    # 去重（同一资产可能在 reports 里出现多次）
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="白模判据可控缺陷挑战集（真实资产副本，只读）")
    ap.add_argument("--reports", default=DEFAULT_REPORTS)
    ap.add_argument("--asset-root", default=DEFAULT_ASSET_ROOT)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个资产（0=全部）")
    ap.add_argument("--si-assets", type=int, default=2, help="跑全量自交的资产数（0=不跑）")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args(argv)
    assets = find_report_assets(a.reports, a.asset_root)
    if a.limit:
        assets = assets[:a.limit]
    results = []
    with tempfile.TemporaryDirectory(prefix="whitebox_challenge_") as td:
        for idx, src in enumerate(assets):
            with tempfile.TemporaryDirectory(prefix="asset_", dir=td) as atd:
                r = audit_asset(src, atd, with_si=idx < a.si_assets)
            results.append(r)
            print("[%d/%d] %s" % (idx + 1, len(assets), Path(src).name))
    doc = {"experiment": EXPERIMENT, "version": 1, "assets": results,
           "summary": summarize(results)}
    if a.json:
        from proc_io import write_json
        write_json(a.json, doc, indent=1)
        print("json → %s" % a.json)
    if a.md:
        Path(a.md).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md)
    for r in doc["summary"]:
        rate = "-" if r["rate"] is None else "%.1f%%" % (r["rate"] * 100)
        print("%-16s %-9s %d/%d %s" % (r["case"], r["expect"], r["expected_count"],
                                       r["tested"], rate))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())