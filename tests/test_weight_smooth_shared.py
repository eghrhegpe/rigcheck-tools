# -*- coding: utf-8 -*-
"""腿/躯干权重平滑共享：laplacian_smooth + rewrite_vertex_weights 行为锁。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.weight_smooth import laplacian_smooth, neighbor_avg_blend, neighbor_blend_weights, rewrite_vertex_weights, write_vertex_weight_map  # noqa: E402


def test_smooth_one_iteration_and_allow_filter():
    wmap = [{1: 1.0}, {2: 1.0}, {2: 1.0}]
    nb = [[1], [0, 2], [1]]
    out = laplacian_smooth(wmap, [0, 1, 2], nb, {1, 2}, iterations=1)
    assert out is wmap
    assert out[0] == {1: 0.5, 2: 0.5}, out
    assert out[1] == {1: 0.25, 2: 0.75}, out
    assert out[2] == {2: 1.0}, out
    # 允许集之外的组不参与平均也不进入结果
    w2 = [{1: 0.6, 9: 0.4}, {9: 1.0}]
    laplacian_smooth(w2, [0, 1], [[1], [0]], {1}, iterations=1)
    assert w2 == [{1: 1.0}, {9: 1.0}], w2


def test_smooth_skips_outside_idxs_and_empty_cur():
    # 节点 2 不在 idxs 内：节点 1 平均时不能把它算进 cnt
    wmap = [{1: 1.0}, {1: 1.0}, {2: 1.0}]
    laplacian_smooth(wmap, [0, 1], [[1], [0, 2]], {1, 2}, iterations=1)
    assert wmap[1] == {1: 1.0}, wmap
    # 当前节点没有可用组 → 不产生新项
    w3 = [{3: 1.0}, {1: 1.0}]
    laplacian_smooth(w3, [0, 1], [[1], [0]], {1}, iterations=1)
    assert w3 == [{3: 1.0}, {1: 1.0}], w3


class _G:
    def __init__(self, group, weight):
        self.group, self.weight = group, weight


class _VG:
    def __init__(self):
        self.removed, self.added = [], []

    def remove(self, ids):
        self.removed.append(list(ids))

    def add(self, ids, w, mode):
        self.added.append((list(ids), w, mode))


class _V:
    def __init__(self, groups):
        self.groups = groups


class _Mesh:
    def __init__(self, groups_per_vert, ngroups):
        self.vertices = [_V(gs) for gs in groups_per_vert]
        self.vertex_groups = [_VG() for _ in range(ngroups)]


def test_rewrite_vertex_weights():
    mesh = _Mesh([[ _G(0, 1.0), _G(1, 0.5)], [], [_G(2, 0.2)]], 4)
    wmap = [{2: 0.7, 3: 0.3}, {}, {1: 1.0}]
    rewrite_vertex_weights(mesh, [0, 1, 2], wmap)
    # 空权重节点 1 不碰
    assert mesh.vertex_groups[0].removed == [[0]]
    assert mesh.vertex_groups[1].removed == [[0]]
    assert mesh.vertex_groups[2].added == [([0], 0.7, "REPLACE")]
    assert mesh.vertex_groups[3].added == [([0], 0.3, "REPLACE")]
    assert mesh.vertex_groups[0].added == []
    # 节点 1 没有 remove/add；节点 2 清掉旧组 2 再写组 1
    assert mesh.vertex_groups[2].removed == [[2]]
    assert mesh.vertex_groups[1].added == [([2], 1.0, "REPLACE")]


def test_neighbor_blend_and_write_map():
    W = {0: {1: 1.0}, 1: {2: 1.0}}
    adj = {0: [1], 1: [0]}
    out = neighbor_blend_weights(W, adj, iterations=1)
    assert out[0] == {1: 0.5, 2: 0.5}, out
    assert out[1] == {1: 0.5, 2: 0.5}, out
    assert W[0] == {1: 1.0}  # 输入不被就地改
    assert neighbor_blend_weights({0: {1: 1.0}}, {}, iterations=1)[0] == {1: 1.0}
    mesh = _Mesh([[ _G(0, 1.0)], []], 2)
    write_vertex_weight_map(mesh, {0: {1: 0.7}, 1: {0: 1.0}})
    assert mesh.vertex_groups[0].added == [([0], 0.0, "REPLACE"), ([1], 0.0, "REPLACE"), ([1], 1.0, "REPLACE")]
    assert mesh.vertex_groups[1].added == [([0], 0.0, "REPLACE"), ([1], 0.0, "REPLACE"), ([0], 0.7, "REPLACE")]


def test_neighbor_avg_blend():
    # 与 region_rebind / sleeve_isolate 原实现同口径：邻居均值 + 0.5 自身混合，不做归一化
    W = {0: {"a": 1.0}, 1: {"b": 1.0}, 2: {"a": 0.5, "b": 0.5}}
    adj = {0: [1], 1: [0, 2], 2: [1]}
    out = neighbor_avg_blend(W, adj, iterations=1, self_weight=0.5)
    assert out[0] == {"a": 0.5, "b": 0.5}, out
    assert out[1] == {"a": 0.375, "b": 0.625}, out
    assert W[0] == {"a": 1.0}  # 不改输入
    # active 只更新指定顶点，其它键原样保留
    out2 = neighbor_avg_blend(W, adj, iterations=1, self_weight=0.5, active={0})
    assert out2[0] == {"a": 0.5, "b": 0.5} and out2[1] == {"b": 1.0}
    # 无邻居时保留自身；多轮与逐轮调用一致
    out3 = neighbor_avg_blend({3: {"x": 1.0}}, {}, iterations=3)
    assert out3[3] == {"x": 1.0}
    assert neighbor_avg_blend(W, adj, iterations=2) == neighbor_avg_blend(
        neighbor_avg_blend(W, adj, iterations=1), adj, iterations=1)


CASES = [("一轮平滑数值与允许集", test_smooth_one_iteration_and_allow_filter),
         ("越界邻居跳过与空组", test_smooth_skips_outside_idxs_and_empty_cur),
         ("顶点组回写顺序", test_rewrite_vertex_weights),
         ("邻接平均与顶点组写回", test_neighbor_blend_and_write_map),
         ("邻接均值混合（region/sleeve 口径）", test_neighbor_avg_blend)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("weight_smooth 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
