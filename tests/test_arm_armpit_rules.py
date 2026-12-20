# -*- coding: utf-8 -*-
"""arm_armpit_rules 纯函数单测：腋下探针的袖底候选与自交对去重口径。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.arm import armpit_rules as ar


class _P:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


def t_rest_candidate_ids_filter():
    dom = ["DEF-upper_arm.L", "DEF-shoulder.L", "DEF-chest", "DEF-forearm.L",
           "DEF-upper_arm.R"]
    co = [_P(0.0, 0.10, 0.70),    # 袖骨 + 低 z + |y|<0.16 → 命中
          _P(0.0, 0.15, 0.70),    # 命中（紧贴 y 边界 <0.16）
          _P(0.0, 0.00, 0.70),    # 躯干不属袖前缀 → 排除
          _P(0.0, 0.10, 0.80),    # z 高于 REST_Z=0.782 → 排除
          _P(0.0, 0.20, 0.70)]    # |y| 超 0.16 → 排除
    got = ar.rest_candidate_ids(co, dom)
    assert got == [0, 1], got
    # 支持 tuple 顶点
    got2 = ar.rest_candidate_ids([(0.0, 0.10, 0.70)], ["DEF-upper_arm.L"])
    assert got2 == [0], got2


def t_is_sleeve_face_all_three_vertices():
    dom = ["DEF-upper_arm.L", "DEF-shoulder.L", "DEF-chest", "DEF-hand.L"]
    assert ar.is_sleeve_face((0, 1, 2), dom) is False
    assert ar.is_sleeve_face((0, 1, 3), dom) is False, "hand 不在 SLEEVE 前缀"
    assert ar.is_sleeve_face((0, 1, 0), dom) is True


def t_centroid_close():
    a = (0.0, 0.0, 0.0)
    assert ar.centroid_close(a, (0.003, 0.0, 0.0)) is True
    assert ar.centroid_close(a, (0.0041, 0.0, 0.0)) is False, "大于 CENTROID_NEAR=0.004 不算折在一处"


def t_dedupe_overlap_pairs_counts_and_faces():
    vs = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
          (0.001, 0.0, 0.0), (1.001, 0.0, 0.0), (0.001, 1.0, 0.0),
          (10.0, 0.0, 0.0), (11.0, 0.0, 0.0), (10.0, 1.0, 0.0)]
    sel = [(0, 1, 2), (3, 4, 5), (6, 7, 8)]
    pairs = [(0, 1),        # 不共享顶点、中心距≈0.0008 <0.004 → 计 1 对
             (1, 0),        # a>=b 反向重复 → 跳过
             (0, 1),        # 重复同一对 → 去重只计一次
             (0, 2),        # 中心距 ~6.4 太远 → 跳过
             (0, 0)]        # a>=b 跳过
    cnt, faces = ar.dedupe_overlap_pairs(pairs, sel, vs)
    assert cnt == 1, cnt
    assert faces == {0, 1}, faces
    # 共享顶点的相邻面不算自交
    sel2 = [(0, 1, 2), (0, 4, 5)]
    vs2 = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
           (0.001, 0.0, 0.0), (1.001, 0.0, 0.0), (0.001, 1.0, 0.0)]
    cnt2, faces2 = ar.dedupe_overlap_pairs([(0, 1)], sel2, vs2)
    assert cnt2 == 0 and faces2 == set(), (cnt2, faces2)


def t_scripts_use_shared_core():
    root = HERE
    with open(os.path.join(root, "tools/rig/rig_armpit_constraint_probe.py"), encoding="utf-8") as _fh:
        src = _fh.read()
    assert "from core.arm import armpit_rules as AR" in src
    assert "def self_overlap_faces(" in src, "返回值接口保留（含参与面集合）"
    assert "AR.rest_candidate_ids(" in src and "AR.dedupe_overlap_pairs(" in src
    assert "AR.SLEEVE" in src


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))