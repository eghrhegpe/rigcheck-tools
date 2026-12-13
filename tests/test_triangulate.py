"""MIN_WARP 三角化的负控与正控。

覆盖：蝶形必选长对角线、平面平局的确定性、两面都 ≥90 不得宣称修复、
退化三角形不强行选、非四边面原样通过、目标对角线被占用时回退、
以及「三角化不改拓扑」的四条后置检查。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np

from core import triangulate as T

FAIL = []


def ck(name, cond, extra=""):
    if cond:
        print(f"PASS {name}  {extra}")
    else:
        print(f"FAIL {name}  {extra}")
        FAIL.append(name)


# ---------- 夹具 ----------
# 平面四边形，a-c 与 b-d 都近平（平局）
FLAT = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)

# 沿 a-c 折 70.5°、沿 b-d 折 54.7°：必须选 b-d
BOW = np.array([[0, 0, 0], [0.5, 0, 1.0], [1, 1, 0], [0.5, 1, 0]], float)

# 两面都折：沿 a-c 135.0°、沿 b-d 144.7° → 选 a-c 仍 ≥90，必须报 UNRESOLVED
BOTH = np.array([[0, 0, 0], [1, 0, 1.0], [0, 1, 0], [1, 1, 0]], float)

# 退化：三点共线（a、b、c 在一条线上），d 抬起
DEG = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [1, 1, 0.2]], float)

# ---------- 1. 蝶形：必须选 b-d ----------
tris, rep = T.min_warp_triangulate(BOW, [(0, 1, 2, 3)])
pick_bd = all(3 in t for t in tris)
ck("蝶形选较长对角线(b-d)", pick_bd, f"tris={tris} warp_after={rep['max_warp_after']}")
ck("蝶形 resolved", rep["resolved"] == 1 and rep["unresolved_warp"] == 0, str(rep["resolved"]))
ck("蝶形 warp 下降", rep["max_warp_after"] < rep["max_warp_before"],
   f"{rep['max_warp_before']}→{rep['max_warp_after']}")

# ---------- 2. 平面平局：确定性 ----------
t1, r1 = T.min_warp_triangulate(FLAT, [(0, 1, 2, 3)])
t2, r2 = T.min_warp_triangulate(FLAT, [(0, 1, 2, 3)])
ck("平局两次结果一致", t1 == t2, str(t1))
ck("平局按顶点编号选 AC", t1 == [(0, 1, 2), (0, 2, 3)], str(t1))

# 顶点环序反转后，平局按编号应改选 BD
t3, _ = T.min_warp_triangulate(FLAT, [(3, 2, 1, 0)])
ck("平局环序反转按编号选 BD", t3 == [(3, 2, 0), (2, 1, 0)], str(t3))

# ---------- 3. 两面都 ≥90：UNRESOLVED_WARP，不宣称修复 ----------
tb, rb = T.min_warp_triangulate(BOTH, [(0, 1, 2, 3)])
ck("两面都折→各种一处", rb["unresolved_warp"] + rb["degenerate"] == 1,
   f"unresolved={rb['unresolved_warp']} deg={rb['degenerate']} warp={rb['max_warp_after']}")
ck("两面都折→不得 resolved", rb["resolved"] == 0, str(rb["resolved"]))

# ---------- 4. 退化三角形：不强行选 ----------
td, rd = T.min_warp_triangulate(DEG, [(0, 1, 2, 3)])
ck("退化面计为 degenerate", rd["degenerate"] == 1, str(rd["degenerate"]))
ck("退化面按固定顺序保留 AC", td == [(0, 1, 2), (0, 2, 3)], str(td))

# ---------- 5. 非四边面原样通过 ----------
tri_only = [(0, 1, 2)]
out, rr = T.min_warp_triangulate(FLAT, tri_only)
ck("三角面原样通过", out == tri_only and rr["passthrough"] == 1, str(out))
ngon = [(0, 1, 2, 3, 0)]  # 5 边形
out2, rr2 = T.min_warp_triangulate(FLAT, ngon)
ck("N-gon 原样通过", out2 == ngon and rr2["passthrough"] == 1, str(out2))

# ---------- 6. 目标对角线被别的面占用 → 回退 ----------
# 先加一个用 (1,3) 这条边的三角面，再三角化该 quad
faces_occ = [(0, 1, 2, 3), (1, 2, 3)]
V_occ = np.vstack([BOW, [[1.2, 0.5, -0.6]]])
to, ro = T.min_warp_triangulate(V_occ, faces_occ)
ck("目标边被占用→illegal_fallback", ro["illegal_fallback"] >= 1, str(ro["illegal_fallback"]))
ck("回退后仍输出 2 个三角", len([t for t in to if len(t) == 3]) == 3, str(len(to)))

# ---------- 6b. 两个 quad 争同一条对角线 → 第二个必须改道 ----------
# quad1=(0,1,2,3) 与 quad2=(0,4,2,5) 的对角线都可以是 (0,2)
V_SHARE = np.array([[0,0,0],[1,0,0.5],[1,1,0],[0,1,0.5],
                    [2,0,0.5],[2,1,0.5]], float)
ts, rs = T.min_warp_triangulate(V_SHARE, [(0,1,2,3), (0,4,2,5)])
E_, C_ = T.topo.face_edge_counts(ts)
d = {(int(x),int(y)): int(n) for (x,y),n in zip(E_,C_)}
ck("争用对角线被拆分", d.get((0,2),0) <= 2, f"(0,2) 面数={d.get((0,2),0)}")
ck("争用触发 illegal_fallback", rs["illegal_fallback"] >= 1, str(rs["illegal_fallback"]))
ck("争用后无新增非流形", sum(1 for v in d.values() if v>=3) == 0,
   str(sum(1 for v in d.values() if v>=3)))

# ---------- 7. 拓扑后置检查 ----------
# 单 quad：边界边 4，顶点 4
tv, rv = T.min_warp_triangulate(BOW, [(0, 1, 2, 3)])
v = T.verify_triangulation([(0, 1, 2, 3)], tv, rv)
ck("后置检查通过", v["ok"], str(v["checks"]))
ck("边界边不变 4", v["boundary_edges_before"] == 4 == v["boundary_edges_after"],
   f"{v['boundary_edges_before']}→{v['boundary_edges_after']}")
ck("顶点数不变 4", v["verts_before"] == 4 == v["verts_after"], str(v["verts_after"]))

# 负例：人为改坏三角化（多插一个中间点），后置检查必须报错
bad = [(0, 1, 2), (0, 2, 3), (0, 1, 2)]
vb = T.verify_triangulation([(0, 1, 2, 3)], bad, None)
ck("重复三角导致边界变化被检出", not vb["ok"], str(vb["checks"]))

print()
print("FAILED:", FAIL if FAIL else "无")
raise SystemExit(1 if FAIL else 0)
