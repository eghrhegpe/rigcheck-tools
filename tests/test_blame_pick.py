# -*- coding: utf-8 -*-
"""责任骨选择器的快照测试：只看权重差会选错，必须乘位移。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.weight.weight_blame_pick import pick_blame

CASES = [
    # (说明, wa, wb, disp, 期望骨)
    ("权重差大但骨不动 → 出局", {"A": 0.5, "B": 0.5}, {"A": 0.1, "B": 0.9}, {"A": 0.0, "B": 320.0}, "B"),
    ("权重差小但位移巨大 → 当选", {"A": 0.9, "B": 0.1}, {"A": 0.6, "B": 0.4}, {"A": 2.0, "B": 210.0}, "B"),
    ("同链两骨一起转（位移同）→ 取权重差大的", {"A": 0.4, "B": 0.6}, {"A": 0.7, "B": 0.3}, {"A": 180.0, "B": 180.0}, "A"),
    ("全军零位移 → 退回权重差", {"A": 0.8}, {"B": 1.0}, {"A": 0.0, "B": 0.0}, "B"),
]
for desc, wa, wb, disp, want in CASES:
    got = pick_blame(wa, wb, disp)
    assert got and got[0] == want, f"{desc}: 期望 {want} 得到 {got}"
    print(f"OK  {desc:28s} → {got}")

assert pick_blame({}, {}, {}) is None
print("OK  空权重 → None")
print("snapshot: 4 cases passed")
