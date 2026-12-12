# -*- coding: utf-8 -*-
"""阈值散落扫描：同一批数字在几个地方各写一遍，改一个漏几个。

背景（docs/1031 §八）：`0.9%` 在代码里至少 6 处各算一遍、`0.35×骨长` 与 `60mm`
曾同名不同物。docs 里抄了 142 次，但它们只是引用；**真正会漂的是代码**——
一处改了、另一处没改，两条判据就悄悄分叉，而两边都"看起来对"。

本脚本只做一件事：扫源码里这些阈值的**字面量出现**，列出每个阈值在哪些文件的哪些行，
并对照 `rigcheck_util` 里的权威常量（若存在）。它**不改代码**，只报散落。

用法：
    python3 _rigcheck/check_thresholds.py          # 人读
    python3 _rigcheck/check_thresholds.py --json   # 机读

判读：
· DEFINED  —— 有权威常量（rigcheck_util / core），其余出现是复制；
· SPREAD   —— 无权威常量，n 处各算一遍（n≥2 就要收敛）；
· SINGLE   —— 只有一处，暂无漂移风险。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent

# 阈值清单：名字 → (正则, 权威常量名或 None, 说明)
# 正则必须带上下文，不能只匹配裸数字——60.0/150.0/200/1e-3 在角度、分辨率里遍地都是。
THRESHOLDS = {
    "gate_pct": (r"(?:0\.009\s*\*|\*\s*0\.009|GATE_HEIGHT_RATIO)", "GATE_HEIGHT_RATIO",
                 "gate 线 = 身高 × 0.9%；probe_deform 的 docstring 明写「两处不许各算一套」"),
    "bone_long_ratio": (r"0\.35\s*\*\s*(?:骨长|bone_len|blen|length_mm|len_mm)", None,
                        "骨-网格兼容的骨长系数（max(60mm, 0.35×骨长)）"),
    "far_mm_60": (r"PROBE_FAR_MM|--far-mm", "PROBE_FAR_MM",
                  "fit_probe 的骨到顶点预警距离"),
    "cover_far_mm": (r"COVER_FAR_MM", "COVER_FAR_MM",
                     "bone_cover 的覆盖判定远距"),
    "uv_island_gate": (r"UV_ISLAND_GATE|岛数\s*[>≤<]\s*200", "UV_ISLAND_GATE",
                       "UV 岛数闸门"),
    "crop_min_w": (r"CROP_MIN_W", "CROP_MIN_W",
                   "权重处理器裁剪下限"),
    "probe_min_w": (r"PROBE_MIN_W", "PROBE_MIN_W",
                    "权重探针下限"),
}

SKIP_DIRS = {"archive", "legacy", "reports", ".git", "__pycache__", "tests", "probes",
             "probe", "fixtures", "testdata", "shots", "b1probe", "quad_out", "_tmp_pmx_band",
             "patches", "parts", "papers"}


def scan(pattern: str) -> list[tuple[str, int, str]]:
    """返回 [(相对路径, 行号, 该行去空白)]，跳过归档/报告/测试（os.walk 剪枝，不用 rglob）。"""
    rx = re.compile(pattern)
    hits = []
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            p = pathlib.Path(root) / fn
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            try:
                for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if rx.search(line):
                        hits.append((str(p.relative_to(ROOT)), i, line.strip()[:96]))
            except OSError:
                continue
    return hits


def const_value(name: str):
    """从已知定义文件读常量值（只扫权威文件，不扫全仓）。"""
    if not name:
        return None
    cands = [ROOT / "rigcheck_util.py", *sorted((ROOT / "core").glob("*.py")),
             ROOT / "bone_cover.py", ROOT / "fit_probe.py", ROOT / "weight_probe.py",
             ROOT / "weight_smooth.py", ROOT / "armpit_constraint_probe.py"]
    for cand in cands:
        if not cand.exists():
            continue
        m = re.search(rf"^{name}\s*=\s*([0-9.eE+-]+)", cand.read_text(encoding="utf-8", errors="ignore"), re.M)
        if m:
            return m.group(1)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    rows = []
    for name, (pat, const, note) in THRESHOLDS.items():
        hits = scan(pat)
        cv = const_value(const)
        if const and cv is not None:
            status = "DEFINED"
        elif len(hits) >= 2:
            status = "SPREAD"
        else:
            status = "SINGLE"
        rows.append({"name": name, "status": status, "const": const, "const_value": cv,
                     "hits": [{"file": f, "line": i, "text": t} for f, i, t in hits], "note": note})

    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0

    mark = {"DEFINED": "·", "SPREAD": "×", "SINGLE": "·"}
    print("阈值散落扫描（只报不改）\n")
    for r in rows:
        n = len(r["hits"])
        head = f"{mark[r['status']]} {r['name']:<16} {r['status']:<8} 出现 {n} 处"
        if r["const"]:
            head += f"   权威 {r['const']}={r['const_value']}"
        print(head)
        if r["status"] == "SPREAD":
            for h in r["hits"][:6]:
                print(f"    {h['file']}:{h['line']}  {h['text']}")
            if n > 6:
                print(f"    … 另 {n - 6} 处")
    spread = [r["name"] for r in rows if r["status"] == "SPREAD"]
    print(f"\nSPREAD {len(spread)} 项" + (f"：{', '.join(spread)}" if spread else "（无）"))
    return 1 if spread else 0


if __name__ == "__main__":
    sys.exit(main())
