# -*- coding: utf-8 -*-
"""test_deform_forensics.py — 形变超线边归因（deform_edge_forensics）钉住。

背景（docs/760）：8 件交付件的 `asset.json` 里只有「失败姿态数 / 峰值」，
**没有边的身份**——所以「56% 姿态超线」一直不可归因。本工具只吃 GLB、
不开 Blender，回答「哪条边、两端什么权重、是不是跨壳」。

本测试钉住三件容易悄悄坏掉的东西：

1. `shells_of` 的连通壳编号（跨壳判据全靠它，错了会把同壳硬缝误报成壳间裂）；
2. `_gap` / `_top_weights` 的权重缺口口径（0=两端权重完全一致，1=毫无交集）；
3. `load_skinned` 的 LBS 自洽：**rest 姿态重算位置必须等于原位置**（bind 误差≈0），
   否则后面所有 Δmm 都是假的——首版就踩过「只替换有该骨权重的顶点 → 假撕裂 202mm」。

风格照 test_verdict.py：FAILS 列表 + check() + main() 守卫；依赖真实 GLB 的那段
在文件缺失时 skip（本机 rigcheck-dist 有则跑，CI 无则跳过），不让资产缺失变成红。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pose.pose_deform_edge_forensics import (  # noqa: E402
    _gap, _top_weights, forensics, load_skinned, rot_axis, shells_of, world_matrices,
)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

FAILS = []
SKIPS = []

KOHARU = (Path(__file__).resolve().parent.parent / "rigcheck-dist" / "千恋万花-鞍马小春"
          / "和服" / "绑定工作区（obj-8K 重绑）" / "bind_koharu_obj8k.glb")


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond, detail=""):
    if not cond:
        FAILS.append(f"{name}: 假 {detail}")


def check_close(name, got, want, tol=1e-6):
    if abs(float(got) - float(want)) > tol:
        FAILS.append(f"{name}: got {got!r}, want {want!r}±{tol}")


def test_shells():
    # 0-1-2 一条链，3 独立，4-5 一条边
    edges = np.array([[0, 1], [1, 2], [4, 5]])
    s = shells_of(6, edges)
    check("shells 连通a", int(s[0]), int(s[1]))
    check("shells 连通b", int(s[0]), int(s[2]))
    check("shells 独立", int(s[0]) != int(s[3]), True)
    check("shells 对数", int(s[4]), int(s[5]))
    check("shells 壳数", len(set(s.tolist())), 3)


def test_gap():
    ident = [["a", 1.0]]
    check_close("gap 完全相同", _gap(ident, ident), 0.0)
    check_close("gap 毫无交集", _gap([["a", 1.0]], [["b", 1.0]]), 1.0)
    # 各 0.5 a + 0.5 b，交集 1.0 → gap 0
    half = [["a", 0.5], ["b", 0.5]]
    check_close("gap 同混合", _gap(half, half), 0.0)
    # 一个全 a，一个半 a 半 b → 交集 0.5 → gap 0.5
    check_close("gap 半重叠", _gap([["a", 1.0]], half), 0.5)


def test_top_weights():
    names = ["bone0", "bone1", "bone2", "bone3"]
    j = np.array([0, 3, 1, 2])
    w = np.array([0.5, 0.3, 0.2, 0.0])
    top = _top_weights(j, w, names, n=3)
    check("top 只留非零", [t[0] for t in top], ["bone0", "bone3", "bone1"])
    check_close("top 降序", top[0][1], 0.5)


def test_rot_axis():
    m = rot_axis("Z", 90)
    p = m @ np.array([1.0, 0.0, 0.0, 1.0])
    check_close("rot Z90 x", p[0], 0.0, 1e-9)
    check_close("rot Z90 y", p[1], 1.0, 1e-9)
    m = rot_axis("X", 90)
    p = m @ np.array([0.0, 1.0, 0.0, 1.0])
    check_close("rot X90 y", p[1], 0.0, 1e-9)
    check_close("rot X90 z", p[2], 1.0, 1e-9)


def test_world_matrices():
    nodes = [
        {"name": "root", "children": [1], "translation": [1.0, 0.0, 0.0]},
        {"name": "child", "translation": [0.0, 2.0, 0.0]},
    ]
    w = world_matrices(nodes)
    check_close("world 父 x", w[0][0, 3], 1.0)
    check_close("world 子 x", w[1][0, 3], 1.0)
    check_close("world 子 y", w[1][1, 3], 2.0)


def test_koharu():
    if not KOHARU.exists():
        SKIPS.append("小春 bind GLB 不在盘，跳过集成段")
        return
    m = load_skinned(str(KOHARU))
    check_true("koharu 顶点>5万", len(m["pos"]) > 50000, len(m["pos"]))
    check_true("koharu 权重归一", bool(np.allclose(m["wgt"].sum(1), 1.0, atol=1e-3)))
    check_true("koharu 边无自环", bool(np.all(m["edges"][:, 0] != m["edges"][:, 1])))
    # 只跑 spine 两姿态：顺带钉住「rest 重算 = 原位置」
    res = forensics(str(KOHARU), top=5, bone_filter="spine", max_poses=2, keep_rows=True)
    s = res["summary"]
    check_true("koharu bind误差≈0", s["rest_bind_err_mm"] < 0.5, s["rest_bind_err_mm"])
    check_true("koharu 有姿态", s["poses"] >= 2, s["poses"])
    check_true("koharu 最坏超线", s["worst_over_gate"] > 1.0, s["worst_over_gate"])
    # 首版 bug 的回归：整条子链都会动，最坏边不允许出现「一模一样的权重却有 200mm 位移」
    for r in res["edges"]:
        if r["weight_gap"] < 0.02:
            gap_mm = abs(r["posed_mm"] - r["rest_mm"])
            check_true("koharu 同权重不假撕裂", gap_mm < 60.0, f"{r['bone']} Δ{gap_mm:.1f}mm")
    # 壳归属字段必须自洽
    for r in res["edges"]:
        check("koharu 跨壳自洽", r["cross_shell"], r["shell0"] != r["shell1"])


def main():
    for fn in (test_shells, test_gap, test_top_weights, test_rot_axis,
               test_world_matrices, test_koharu):
        fn()
    for s in SKIPS:
        print(f"SKIP {s}")
    if FAILS:
        print(f"[FAIL] deform_edge_forensics {len(FAILS)} 项")
        for f in FAILS:
            print("  " + f)
        return 1
    print("ok deform_edge_forensics")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
