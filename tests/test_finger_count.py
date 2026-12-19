# -*- coding: utf-8 -*-
"""test_finger_count.py — 蹼粘连度纯函数测试（系统 python，无 bpy）。

    python test_finger_count.py
"""
import numpy as np

from hand import hand_finger_count as fc

OK = FAIL = 0


def check(name, cond):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS %s" % name)
    else:
        FAIL += 1
        print("FAIL %s" % name)


# 两根平行「手指」：各自一条链，链间距 40mm，链长 100mm。
# 两指尖欧氏 40mm、表面距离要绕回掌根 → ratio 必然 < 1。
V = np.array([[0, 0, 0], [0.034, 0, 0], [0.068, 0, 0],
              [0.034, 0.04, 0], [0.068, 0.04, 0], [0.102, 0.04, 0]], dtype=float)
E = np.array([[0, 1], [1, 2], [2, 0],      # 底边把手掌连起来（绕路）
              [3, 4], [4, 5], [5, 3],
              [0, 3]])
from tools.geometry.saliency import build_adj  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

adj = build_adj(E, np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1))
hand = list(range(6))
tips = [2, 5]
res = fc.tip_pair_web(V, adj, hand, tips, merge_pairs=0.06)
check("两指有 1 对相邻指尖", len(res["pairs"]) == 1)
check("欧氏距离与坐标一致", abs(res["pairs"][0]["euclid_mm"] - float(np.linalg.norm(V[2] - V[5]) * 1000.0)) < 0.5)
check("表面距离 > 直线距离", res["pairs"][0]["geo_mm"] > res["pairs"][0]["euclid_mm"])
check("ratio < 1（有指缝）", res["pairs"][0]["ratio"] < 1.0)
check("正常蹼判 OK", res["verdict"].startswith("OK"))

# 阈值：ratio 0.9 → WARN
check("蹼判词 0.9>0.85 → WARN", fc.web_verdict(0.9).startswith("WARN"))
check("蹼判词 0.38 → OK", fc.web_verdict(0.38).startswith("OK"))
check("无指对 → SKIP", fc.web_verdict(0.0) == "SKIP")

# 欧氏超过 merge_pairs 的对不参与（两只手分开时不该互相判蹼）
res2 = fc.tip_pair_web(V, adj, hand, tips, merge_pairs=0.02)
check("阈值外不配对 → SKIP", res2["verdict"] == "SKIP")

# 同一根手指上的两个凸起（欧氏 10mm、表面 10mm）→ ratio 1，判 WARN
V2 = np.array([[0, 0, 0], [0.010, 0, 0]], dtype=float)
adj2 = build_adj(np.array([[0, 1]]), np.array([0.010]))
res3 = fc.tip_pair_web(V2, adj2, [0, 1], [0, 1], merge_pairs=0.02)
check("同面双凸起 ratio=1 → WARN", res3["verdict"].startswith("WARN") and res3["max_ratio"] == 1.0)


# 手部组名正则：自建 f 骨（DEF-f1.01.R）此前不被认作手部组 → 指管读 0、G10 误报少指
for _n in ("DEF-f1.01.R", "DEF-f7.03.L", "DEF-hand.R", "DEF-f_index.01.L"):
    check("手部组名命中 %s" % _n, bool(fc.HAND_GROUP_PAT.search(_n)))
for _n in ("DEF-upperarm.L", "DEF-shin.R", "sleeve_R"):
    check("非手部组名不命中 %s" % _n, not fc.HAND_GROUP_PAT.search(_n))

print("OK %d 项（tip_pair_web / web_verdict 边界）" % OK)
raise SystemExit(emit_rc(1 if FAIL else 0))
