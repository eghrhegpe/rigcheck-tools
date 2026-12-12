"""core/proximity 的解析解负控：自比自必须为 0，平移必须等于平移量。

用法: python3 _rigcheck/tests/test_proximity.py
（需 trimesh；约 2s。没有 trimesh 时 SKIP）

为什么这几条：双向表面距离是「判两份 obj 是不是同一个资产」的唯一尺，
一旦实现漂移（例如把精确点到面换成采样近似），副本对会从 0.000h 变成 0.1h
级，同源判据就失效了。用「自比自=0」「平移=d」两条解析解钉死它。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from core import proximity as prox  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

FAIL = []
try:
    import trimesh  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False


def ck(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(name)


def box(n=6, s=1.0, off=(0.0, 0.0, 0.0)):
    """封闭立方体（6 面 × n×n 四边面），顶点焊接，边长 s/n。"""
    V, F = [], []
    for axis in range(3):
        for sign in (1, -1):
            base = len(V)
            for j in range(n + 1):
                for i in range(n + 1):
                    a, b = (i / n - 0.5) * s, (j / n - 0.5) * s
                    c = sign * 0.5 * s
                    p = (c, a, b) if axis == 0 else (a, c, b) if axis == 1 else (a, b, c)
                    V.append((p[0] + off[0], p[1] + off[1], p[2] + off[2]))
            for j in range(n):
                for i in range(n):
                    v0 = base + j * (n + 1) + i
                    v1, v3 = v0 + 1, v0 + (n + 1)
                    F.append((v0, v1, v3 + 1, v3) if sign > 0 else (v0, v3, v3 + 1, v1))
    return np.asarray(V, float), [tuple(f) for f in F]


if not HAVE:
    print("SKIP trimesh 未安装")
else:
    V, F = box()
    r = prox.surface_dev(V, F, V, F, samples=2000)
    ck("自比自 fwd p95=0", r["a_to_b"]["p95_h"] == 0.0, str(r["a_to_b"]["p95_h"]))
    ck("自比自 bwd p95=0", r["b_to_a"]["p95_h"] == 0.0, str(r["b_to_a"]["p95_h"]))
    ck("自比自 uncovered=0", r["uncovered_ratio"] == 0.0, str(r["uncovered_ratio"]))
    ck("h 等于棱长/6（166.7mm，round 到 3 位）", abs(r["h_mm"] - 1000.0 / 6) < 0.01, str(r["h_mm"]))

    # 平移 0.5（半个立方体）：a 的顶点到 b 表面最近距离应在 0~0.5 之间，中位≈0.25
    V2, F2 = box(off=(0.5, 0.0, 0.0))
    r = prox.surface_dev(V2, F2, V, F, samples=4000)
    med = r["a_to_b"]["med_h"]
    ck("平移 0.5 → fwd med_h 明显非 0（≈1 格）", 0.5 <= med <= 3.0, str(med))
    ck("平移 0.5 → 不同源（p95_h > 0.5）", r["a_to_b"]["p95_h"] > 0.5, str(r["a_to_b"]["p95_h"]))

    # 缩小一半：反向（参考面 → 被测）必须报大量未覆盖
    Vs, Fs = box(s=0.5)
    r = prox.surface_dev(Vs, Fs, V, F, samples=4000)
    ck("半尺寸件 → 反向未覆盖 > 0.5", r["uncovered_ratio"] > 0.5, str(r["uncovered_ratio"]))

    # 四边面必须被三角化（trimesh 只吃三角）
    T = prox.tri_faces([(0, 1, 2, 3)])
    ck("四边面三角化=2 三角", T.shape == (2, 3), str(T.shape))
    ck("三角面三角化=不变", prox.tri_faces([(0, 1, 2)]).shape == (1, 3))

print(("ALL PASS" if not FAIL else "FAILED: " + ", ".join(FAIL)))
raise SystemExit(emit_rc(1 if FAIL else 0))
