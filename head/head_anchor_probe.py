# -*- coding: utf-8 -*-
"""head_anchor_probe.py — 下巴判据的真值误差普查（只读，不写盘）。

为什么要有它：`head_anchor_core.anchors` 原来只用"肤色宽度掉到峰值 50%"找下巴。
2026-12-12 用带真值的合成数据量出来，它的误差**完全由头型决定**：
    方下巴 0px / 椭圆 5px（10.7% 半高）/ 尖下巴 11px（30.4% 半高）且 40% 判不出。
这不是"精度差一点"，是判据与"下巴"这个几何概念无关——换头型就换个数。

现实现：谷底判据（`chin_valley`）为主，弃权时回落 50% 阈值法。
本工具在 4 种头型 × 2 个肤色世界上量它的真实表现，并给出判据来源分布。

头型族用超椭圆参数化，world A 脖子与脸同肤色（真实渲染最常见的坑）。
族与 world 必须正交（`(i//2)%4` × `i%2`）——用 `i%4` 会让两者混杂，量不出各自贡献。

用法：
    python3 _rigcheck/head_anchor_probe.py            # 表格
    python3 _rigcheck/head_anchor_probe.py --json     # 机读
    python3 _rigcheck/head_anchor_probe.py -n 480     # 样本数（默认 240）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "tests", "fixtures")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from head_anchor_core import anchors  # noqa: E402
from head.head_synth import make_case  # noqa: E402  合成数据在本族内（2026-12-12 从 tests/fixtures 收进来）


def _cp_interval(k, n, alpha=0.05):
    """Clopper-Pearson 精确区间（比例不做正态近似）。"""
    if n == 0:
        return (0.0, 1.0)
    try:
        from scipy.stats import beta
    except Exception:
        return (k / n, k / n)
    lo = 0.0 if k == 0 else float(beta.ppf(alpha / 2, k, n - k + 1))
    hi = 1.0 if k == n else float(beta.ppf(1 - alpha / 2, k + 1, n - k))
    return (lo, hi)


def run(n=240):
    rows = []
    for i in range(n):
        c = make_case(i)
        m = c["meta"]
        if m["variant"] != "plain":
            continue
        r = anchors(c["body"], c["skin"], f"c{i}")
        rows.append({"family": m["family"], "world": m["world"],
                     "b_dn": c["truth"]["b_dn"], "truth": c["truth"]["y_chin"],
                     "ok": bool(r["ok"]), "method": r.get("method"),
                     "y": r.get("y_chin"), "error": r.get("error")})
    return rows


def summarize(rows):
    out = []
    for fam, world in sorted({(r["family"], r["world"]) for r in rows}):
        g = [r for r in rows if r["family"] == fam and r["world"] == world]
        b = float(np.median([r["b_dn"] for r in g]))
        ok = [r for r in g if r["ok"]]
        errs = [abs(r["y"] - r["truth"]) for r in ok]
        lo, hi = _cp_interval(len(ok), len(g))
        out.append({
            "family": fam, "world": world, "n": len(g), "b_dn": round(b, 1),
            "solved": len(ok), "rate": round(len(ok) / len(g), 3),
            "ci95": [round(lo, 3), round(hi, 3)],
            "by_method": {m: sum(1 for r in ok if r["method"] == m)
                          for m in ("valley", "ratio")},
            "med_abs": round(float(np.median(errs)), 1) if errs else None,
            "p95_abs": round(float(np.percentile(errs, 95)), 1) if errs else None,
            "max_abs": round(float(max(errs)), 1) if errs else None,
            "med_rel": round(float(np.median(errs)) / b, 4) if errs and b else None,
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="head_anchor_probe")
    ap.add_argument("-n", "--n", type=int, default=240)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    rows = run(a.n)
    summ = summarize(rows)
    if a.json:
        print(json.dumps({"n": len(rows), "groups": summ}, ensure_ascii=False, indent=1))
        return 0

    print(f"样本 {len(rows)} 张（plain 变体）；误差 px，rel = / 头下半高")
    hdr = f"{'头型':8}{'世界':5}{'n':>4}{'判出':>7}{'95%CI':>15}{'谷底/阈值':>11}{'中位':>6}{'p95':>6}{'max':>6}"
    print(hdr)
    print("-" * (len(hdr) + 6))
    for L in summ:
        bm = L["by_method"]
        print(f"{L['family']:8}{L['world']:5}{L['n']:>4}{L['rate']:>7.0%}"
              f"  [{L['ci95'][0]:.0%},{L['ci95'][1]:.0%}]".ljust(15)
              + f"{bm['valley']:>5}/{bm['ratio']:<5}"
              + (f"{L['med_abs']:>6.1f}{L['p95_abs']:>6.1f}{L['max_abs']:>6.1f}" if L["med_abs"] is not None else "     —     —     —"))
    print("\n判据来源：谷底（主）/ 50%阈值（回落）。方下巴+宽脖子这类谷底不显著，回落阈值法。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
