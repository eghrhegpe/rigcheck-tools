# -*- coding: utf-8 -*-
"""test_criterion_probe.py — 判据方向标定台的自检 + 两条现状快照

钉两件事：
  1) 台子本身能用：已知坏扰动下判据必须亮 worse、剂量阶梯必须单调（否则标定没意义）。
  2) 现状快照：`sheet_comps` 现在对「开口薄片」不响应、且对平移敏感。
     这两条是 2026-12-06 实测到的缺陷，**修 sheet_comps 之后本文件的第 3、4 项要跟着改**
     ——快照测试的意义就在这：修没修，测试说了算。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import criterion_probe as cp  # noqa: E402

FAIL = []
N = [0]


def eq(name, a, b):
    N[0] += 1
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


def ok(name, cond):
    N[0] += 1
    if not cond:
        FAIL.append(name)


with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    res = cp.probe(tdp)
    rows = {r["key"]: r for r in res["rows"]}
    lad = cp.ladder(tdp)
    tr = cp.translate(tdp)

# ── 1. 方向：六条已知扰动全部与语义一致 ─────────────────────────────────────
for key in ("boundary_edges", "flip_edges", "nonmanifold_edges", "dup_verts", "components", "uv"):
    ok(f"{key} 方向与语义一致", rows[key]["ok"])

# ── 2. 剂量阶梯单调（Δ 可当同一判据内的严重度） ──────────────────────────────
eq("阶梯 Δ", [s["delta"] for s in lad["steps"]], [4, 8, 12])
ok("阶梯单调", lad["monotone"])

# ── 3. 现状快照：开口薄片不触发 sheet_comps（修好后此项应变红） ─────────────
eq("现状·开口薄片不亮", rows["sheet_comps"]["delta"], 0)
ok("现状·薄片扰动判不符", not rows["sheet_comps"]["ok"])

# ── 4. 现状快照：同一片平面只平移，sheet_comps 结论就变 ─────────────────────
ok("现状·平移会改薄片结论", not tr["stable"])
eq("现状·两格取值", sorted(tr["cases"].values()), [0, 1])

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N[0]} 项")
