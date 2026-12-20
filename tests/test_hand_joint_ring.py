# -*- coding: utf-8 -*-
"""hand_joint_ring 纯函数单测：指链切分与关节平面选边（不需要 bpy）。"""
import os
import sys
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_joint_ring as hj  # noqa: E402


def _bone(name, head, tail):
    return SimpleNamespace(name=name, head_local=head, tail_local=tail)


def t_chain_split_orders_segments_and_builds_joints():
    arm = SimpleNamespace(data=SimpleNamespace(bones=[
        _bone("DEF-f1.03.R", (0, 0, 0.8), (0, 0, 1.0)),
        _bone("DEF-f1.01.R", (0, 0, 0.0), (0, 0, 0.4)),
        _bone("DEF-f1.02.R", (0, 0, 0.4), (0, 0, 0.8)),
        _bone("DEF-f2.01.R", (9, 0, 0), (9, 0, 1)),
    ]))
    pts, joints = hj.chain_split("DEF-f1", arm, "R")
    assert [p[0] for p in pts] == ["DEF-f1.01.R", "DEF-f1.02.R", "DEF-f1.03.R"]
    assert len(joints) == 2
    assert np.allclose(joints[0], [0, 0, 0.4])
    assert np.allclose(joints[1], [0, 0, 0.8])


def t_plane_select_only_crossing_edges_inside_region_and_window():
    mesh = SimpleNamespace(
        vertices=[SimpleNamespace(co=(0, 0, z)) for z in
                  (-0.005, 0.004, 0.009, 0.005, 0.004)],
        edges=[
            SimpleNamespace(index=0, vertices=(0, 1)),  # 跨面且窗口内
            SimpleNamespace(index=1, vertices=(3, 4)),  # 同侧
            SimpleNamespace(index=2, vertices=(0, 2)),  # 跨面但越窗
            SimpleNamespace(index=3, vertices=(1, 4)),  # 一端在区域外
        ],
    )
    joints = [{"p": np.array([0.0, 0.0, 0.0]), "n": np.array([0.0, 0.0, 1.0])}]
    region = {0, 1, 2, 3}
    assert hj.plane_select(mesh, joints, region, 0.008) == [0]


def t_parse_options_defaults_and_overrides():
    assert hj._parse_options({}) == {"side": "R", "part": "", "cuts": 2,
                                     "half_window": 0.008, "curl": None,
                                     "save": "", "json": None}
    o = hj._parse_options({"side": "L", "part": "arm_L", "cuts": "3",
                           "half-window": "0.004", "curl": "10,10,10",
                           "save": "x.blend", "json": "r.json"})
    assert o == {"side": "L", "part": "arm_L", "cuts": 3,
                 "half_window": 0.004, "curl": "10,10,10",
                 "save": "x.blend", "json": "r.json"}


def t_weighted_region_filters_threshold_and_groups():
    verts = [SimpleNamespace(index=0, groups=[SimpleNamespace(group=1, weight=0.06)]),
             SimpleNamespace(index=1, groups=[SimpleNamespace(group=1, weight=0.05)]),
             SimpleNamespace(index=2, groups=[SimpleNamespace(group=9, weight=0.9)])]
    assert hj.weighted_region(verts, {1: "DEF-f1.01.R"}) == {0}
    assert hj.weighted_region(verts, {1: "DEF-f1.01.R"}, min_weight=0.04) == {0, 1}


def t_joint_planes_follows_chain_joints_and_normals():
    arm = SimpleNamespace(data=SimpleNamespace(bones=[
        _bone("DEF-f1.01.R", (0, 0, 0.0), (0, 0, 0.4)),
        _bone("DEF-f1.02.R", (0, 0, 0.4), (0, 0, 0.8)),
        _bone("DEF-f1.03.R", (0, 0, 0.8), (0, 0, 1.0)),
    ]))
    jl = hj.joint_planes(["DEF-f1"], arm, "R")
    assert len(jl) == 2
    assert np.allclose(jl[0]["p"], [0, 0, 0.4])
    assert np.allclose(jl[0]["n"], [0, 0, 1])
    assert np.allclose(jl[1]["p"], [0, 0, 0.8])
    assert abs(np.linalg.norm(jl[1]["n"]) - 1.0) < 1e-9

from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))