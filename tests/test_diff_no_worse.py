# -*- coding: utf-8 -*-
"""test_diff_no_worse.py — A/B 对照不再自带「恶化/改善」判词（docs/1047）

背景：`diff_json` 曾用写死的 direction 常量给真实资产对照算 `worse`。但两件真实资产
之间的差异**不带方向**（criterion_probe 开头就写着这句）——「改变后是变好还是变坏」
只能从受控扰动里标定出来。所以默认 `worse=None`，只给 Δ 与箭头；只有标定台
（criterion_probe）显式传 `judge_direction=True` 才判方向。

钉四条：
  1) 默认不判：`worse` 恒 None，`dir` 只表达增减（↑/↓/空）。
  2) 显式开启：`judge_direction=True` 才出现布尔 worse（标定台用）。
  3) 文本表不含「恶化/改善」字样（人读出口不误导）。
  4) 确定性：同一对文件跑两次，除指纹外完全相等（回归对照的前提）。

跑法：`python3 _rigcheck/tests/test_diff_no_worse.py`
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.geometry import obj_diff  # noqa: E402

FAIL, N = [], [0]


def eq(name, a, b):
    N[0] += 1
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


def ok(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}: {detail}" if detail else name)


def _write(path: Path, verts, faces):
    lines = [f"v {x} {y} {z}" for x, y, z in verts]
    lines += ["f " + " ".join(str(i) for i in f) for f in faces]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


_CUBE_V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
           (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
_CUBE_F = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5),
           (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]

with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    # 立方体 → 少一个面（边界边 +4）。语义上「变坏」，但真实对照不该自动判。
    a = _write(tdp / "a.obj", _CUBE_V, _CUBE_F)
    b = _write(tdp / "a-v1.obj", _CUBE_V, _CUBE_F[1:])

    # ── 1. 默认不判方向 ────────────────────────────────────────────────
    d = obj_diff.diff_json(a, b)
    for m in d["metrics"]:
        eq(f"默认 worse[{m['key']}]", m["worse"], None)
    be = next(m for m in d["metrics"] if m["key"] == "boundary_edges")
    eq("boundary_edges delta", be["delta"], 4)
    eq("boundary_edges dir", be.get("dir"), "↑")

    # ── 2. 显式开启才判（标定台路径） ──────────────────────────────────
    dj = obj_diff.diff_json(a, b, judge_direction=True)
    bej = next(m for m in dj["metrics"] if m["key"] == "boundary_edges")
    ok("judge_direction 下 worse 是布尔", isinstance(bej["worse"], bool))
    eq("judge_direction 下边界边判坏", bej["worse"], True)

    # ── 3. 文本表不出现误导字样 ────────────────────────────────────────
    text = obj_diff.diff(a, b)
    ok("文本不含「恶化」", "恶化" not in text)
    ok("文本不含「改善」", "改善" not in text)
    ok("文本保留箭头", "↑" in text or "↓" in text)

    # ── 4. 确定性（同输入两次一致，回归对照才可信） ───────────────────
    d2 = obj_diff.diff_json(a, b)
    eq("两次 metric 列表相等", d["metrics"], d2["metrics"])
    eq("两次 same_topology", d["same_topology"], d2["same_topology"])

    # ── 5. variant + judge_direction 叠加：仍不许判方向 ────────────────
    dv = obj_diff.diff_json(a, b, mode="variant", judge_direction=True)
    ok("variant 下即使开判也不出方向",
       all(m["worse"] is None for m in dv["metrics"]),
       str([(m["key"], m["worse"]) for m in dv["metrics"] if m["worse"] is not None]))

    # ── 6. delta=0 的键不给箭头 ───────────────────────────────────────
    same = _write(tdp / "a-v2.obj", _CUBE_V, _CUBE_F)
    ds = obj_diff.diff_json(a, same)
    ok("相同件 dir 全空", all(m["dir"] == "" for m in ds["metrics"]),
       str([(m["key"], m["dir"]) for m in ds["metrics"] if m["dir"]]))

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  -", f)
    sys.exit(1)
print(f"PASS {N[0]} 项检查（diff 不再自带好坏判词；显式判方向并确定）")
