# -*- coding: utf-8 -*-
"""test_criterion_probe.py — 判据方向标定台的自检 + 两条现状快照

钉两件事：
  1) 台子本身能用：已知坏扰动下判据必须亮 worse、剂量阶梯必须单调（否则标定没意义）。
  2) `sheet_comps` 已换成「最小主轴厚度」口径（docs/1058）：开口薄片必须亮，平移不许改判。
     这两条原来是缺陷快照，按约定在修好后翻转成正面断言——修没修，测试说了算。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from diagnostics.probes import criterion_probe as cp  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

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
for key in ("boundary_edges", "flip_edges", "nonmanifold_edges", "dup_verts", "components", "uv",
            "sheet_comps"):
    ok(f"{key} 方向与语义一致", rows[key]["ok"])

# ── 2. 剂量阶梯单调（Δ 可当同一判据内的严重度） ──────────────────────────────
eq("阶梯 Δ", [s["delta"] for s in lad["steps"]], [4, 8, 12])
ok("阶梯单调", lad["monotone"])

# ── 3. 开口薄片离原点也要亮（旧口径在这里报 0） ────────────────────────────
eq("开口薄片亮", rows["sheet_comps"]["delta"], 1)
ok("薄片扰动判相符", rows["sheet_comps"]["ok"])

# ── 4. 同一片平面只平移，结论不变（旧口径 0 → 1 跳变） ────────────────────
ok("平移不改薄片结论", tr["stable"])
eq("两格取值", sorted(tr["cases"].values()), [1, 1])

# ── 5. 反向：有厚度的封闭薄盒不算薄片（否则「薄」会被当成「坏」） ──────────
from diagnostics.probes import obj_peek  # noqa: E402
with tempfile.TemporaryDirectory() as td3:
    top = Path(td3) / "box.obj"
    v = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0),
         (0, 0, 1), (10, 0, 1), (10, 10, 1), (0, 10, 1)]   # 10×10×1mm 盒
    top.write_text("\n".join([f"v {x} {y} {z}" for x, y, z in v] +
                             ["f 1 4 3 2", "f 5 6 7 8", "f 1 2 6 5",
                              "f 2 3 7 6", "f 3 4 8 7", "f 4 1 5 8"]) + "\n",
                   encoding="utf-8")
    eq("1mm 厚封闭盒不算薄片", obj_peek.peek(str(top))["sheet_comps"], 0)

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N[0]} 项")

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
