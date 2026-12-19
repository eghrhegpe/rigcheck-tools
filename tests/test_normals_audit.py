# -*- coding: utf-8 -*-
"""test_normals_audit.py — 布片朝向体检（normals_audit）的判据钉住。

背景（docs/780）：`bone_solid --walk arm` 在芳乃右臂 t=+0.8 读出 w=−1.03。
负缠绕数只可能是「朝向反了」，但它在整片尺度查不出来（57 片里 FLIPPED=0）——
是**片内局部翻面**。这条测试钉住三件事：
  1. 立体角和的正负随绕序翻转（判定「翻面」靠的就是这个符号）；
  2. `DOUBLE` 优先于 `OPEN`：重复面会让 w 翻倍/翻号，必须先报重复；
  3. 开口片不判翻面（`OPEN`），因为开口曲面上「朝外」本身没有定义。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.geometry.normals_audit import FLIP_W, OUT_W, classify_piece, dup_pairs, omega_sum  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()
FAILS, N = [], [0]


def check(name, got, want):
    N[0] += 1
    ok = abs(got - want) < 1e-6 if isinstance(want, float) else got == want
    if not ok:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def tetra(reverse=False):
    """正四面体（四边形外壳用 4 个三角面拼成闭合体），朝向可控。"""
    v = np.array([[1., 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]])
    f = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    if not reverse:
        f = f[:, ::-1]
    return v, f


def main():
    v, f = tetra()
    w_in = omega_sum(v, f, np.zeros(3)) / (4 * np.pi)
    check("闭合体内 w=1", round(w_in, 3), 1.0)
    v2, f2 = tetra(reverse=True)
    w_rev = omega_sum(v2, f2, np.zeros(3)) / (4 * np.pi)
    check("整体反绕 ⇒ w=-1", round(w_rev, 3), -1.0)
    check("外面 w=0", round(omega_sum(v, f, np.array([5., 5, 5])) / (4 * np.pi), 3), 0.0)

    # 分档
    check("翻面", classify_piece(-1.0, True, 0), "FLIPPED")
    check("门限附近", classify_piece(FLIP_W - 0.01, True, 0), "FLIPPED")
    check("正朝向", classify_piece(1.0, True, 0), "OUTWARD")
    check("开口不判", classify_piece(-1.0, False, 0), "OPEN")
    check("重复优先", classify_piece(1.0, True, 2), "DOUBLE")

    # 重复面统计
    check("无重复", dup_pairs(np.array([[0, 1, 2], [1, 2, 3]])), 0)
    check("顺序无关", dup_pairs(np.array([[0, 1, 2], [2, 1, 0]])), 1)

    # 源码守卫：别再用「背离质心」投票（一口气翻 40% 的坑）
    src = (Path(__file__).resolve().parent.parent / "tools" / "geometry" / "normals_audit.py").read_text(encoding="utf-8")
    check("用 recalc_face_normals", "bmesh.ops.recalc_face_normals" in src, True)
    check("不再按质心投票", "c - ctr" not in src, True)
    check("连字符参数兼容", "def flag(" in src, True)
    check("门限值", (OUT_W, FLIP_W), (0.5, -0.5))

    if FAILS:
        print(f"FAIL {len(FAILS)}")
        for x in FAILS:
            print("  " + x)
        return 1
    print(f"OK normals_audit 判据 {N[0]} 项")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
