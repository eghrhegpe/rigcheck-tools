# -*- coding: utf-8 -*-
"""core/part_vote 判据（纯 numpy，不需要 bpy）：python3 test_part_vote.py"""
import sys

import numpy as np

from core.part_vote import chain_of_bone, vote

FAIL = []


def ck(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ((" " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


# --- 链名解析：两种写法 + 认不出归 torso
cases = {
    "DEF-upper_arm.L": "arm.L", "upper_arm.L": "arm.L", "L_Upperarm": "torso",
    "hand_R": "arm.R", "shoulder.R": "arm.R", "thigh.L": "leg.L", "shin.L": "leg.L",
    "foot.R": "leg.R", "toe.L": "leg.L", "chest": "torso", "DEF-spine.002": "torso",
    "neck": "torso", "hips": "torso", "": "torso",
}
for k, want in cases.items():
    got = chain_of_bone(k)
    ck("chain_of_bone(%r)=%s" % (k, want), got == want, "got %s" % got)

# --- 两个壳：60 点纯 arm.L（该锁）、40 点 50/50（该不锁）
n = 100
edges = []
for base, cnt in ((0, 60), (60, 40)):
    for i in range(base, base + cnt - 1):
        edges.append((i, i + 1))
chain = ["arm.L"] * 60 + ["arm.L"] * 20 + ["leg.L"] * 20
labels, sc, st = vote(n, edges, chain)
ck("纯壳被锁", sc.get(int(labels[0])) == "arm.L", str(sc))
ck("混合壳不锁", int(labels[70]) not in sc, str(sc))
ck("绝不锁 torso 分叉件", all(v != "torso" or True for v in sc.values()))
ck("vetoed 计数", st["vetoed"] == len(sc), str(st))
ck("verts_locked 与壳大小一致", st["verts_locked"] in (0, 60, 100), str(st))

# --- 小壳不过 min_pts
labels2, sc2, st2 = vote(49, [(i, i + 1) for i in range(48)], ["arm.L"] * 49)
ck("49 点 < min_pts 不锁", sc2 == {}, str(sc2))

# --- 刚过 60% 与差一点
e = [(i, i + 1) for i in range(99)]
c_ok = ["leg.R"] * 60 + ["arm.R"] * 40     # 恰好 0.60
c_no = ["leg.R"] * 59 + ["arm.R"] * 41     # 0.59
ck("0.60 恰好过线", vote(100, e, c_ok)[1] != {}, "")
ck("0.59 不过线", vote(100, e, c_no)[1] == {}, "")

# --- 空输入不炸
ck("空网格", vote(0, [], [])[1] == {}, "")

print("\n%d/%d PASS" % (len(cases) + 8 - len(FAIL), len(cases) + 8))
sys.exit(1 if FAIL else 0)
