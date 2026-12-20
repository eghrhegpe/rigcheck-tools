# -*- coding: utf-8 -*-
"""hand_gate 纯函数单测：选骨/权重/指标/门禁判据/归属审计（不需要 bpy）。"""
import os
import sys
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_gate as hg  # noqa: E402


def t_chain_static_selects_side_hand_and_fingers():
    rig = NS(data=NS(bones=[NS(name=n) for n in (
        "DEF-hand.L", "DEF-palm.L", "DEF-f_index.01.L", "DEF-f_middle.02.R",
        "DEF-thumb.01.L", "DEF-arm.L")]))
    assert hg.chain_static(rig, "L") == {
        "DEF-hand.L", "DEF-palm.L", "DEF-f_index.01.L", "DEF-thumb.01.L"}
    assert hg.chain_static(rig, "R") == {"DEF-hand.R", "DEF-palm.R", "DEF-f_middle.02.R"}


def t_script_args_handles_delimiter_or_direct_list():
    assert hg.script_args(["--", "a.blend", "b.blend"]) == ["a.blend", "b.blend"]
    assert hg.script_args(["a.blend"]) == ["a.blend"]


def t_vertex_weights_and_world_coords():
    class Mat:
        def __matmul__(self, v):
            return (v[0] + 1.0, v[1], v[2])

    o = NS(
        matrix_world=Mat(),
        vertex_groups=[NS(index=0, name="DEF-hand.L"), NS(index=1, name="OTHER")],
        data=NS(vertices=[
            NS(co=(0, 0, 0), groups=[NS(group=0, weight=0.5), NS(group=1, weight=0.0)]),
            NS(co=(1, 0, 0), groups=[NS(group=1, weight=0.25), NS(group=9, weight=0.7)]),
        ]),
    )
    assert hg.vertex_weights(o) == [{"DEF-hand.L": 0.5}, {"OTHER": 0.25, "": 0.7}]
    assert hg.world_coords(o) == [(1.0, 0.0, 0.0), (2.0, 0.0, 0.0)]


def t_mask_commit_ok():
    mj = {"meta": {"generator_commit": "abcdef"}}
    assert hg.mask_commit_ok(mj, "abcdef", False)
    assert not hg.mask_commit_ok(mj, "123456", False)
    assert hg.mask_commit_ok(mj, "123456", True)
    assert hg.mask_commit_ok({}, "whatever", False)


def t_side_metrics_matches_original_formula():
    W = [
        {"DEF-hand.L": 0.5, "other": 0.5},
        {"DEF-hand.L": 0.2, "DEF-f_index.01.L": 0.8},
        {},
    ]
    res = hg.side_metrics([0, 1, 2], W, "DEF-hand.L", {"DEF-hand.L", "DEF-f_index.01.L"})
    assert res == {"n": 3, "p50": 0.2, "p10": 0.0, "mx": 0.5, "t1": 2 / 3, "h": [0.0, 0.2, 0.5]}


def t_gate_checks_boundaries():
    res = {"L": {"p50": 0.3, "p10": 0.4, "mx": 0.6, "t1": 0.95},
           "R": {"p50": 0.3, "p10": 0.5, "mx": 0.6, "t1": 0.95}}
    assert hg.gate_checks(res) == (True, True, True)
    res["R"]["p10"] = 0.51
    assert hg.gate_checks(res)[1] is False
    res["R"]["p10"] = 0.5
    res["L"]["p50"] = 0.29
    res["L"]["t1"] = 0.949
    assert hg.gate_checks(res) == (False, True, False)


def t_chain_mass_and_weight_sum():
    W = [{"DEF-hand.L": 1.0, "x": 2.0}, {"DEF-f_index.01.L": 3.0}, {"y": 9.0}]
    assert hg.chain_mass(W, {"DEF-hand.L", "DEF-f_index.01.L"}) == 4.0
    g = {"DEF-hand.L": NS(index=0)}
    o = NS(vertex_groups=g, data=NS(vertices=[
        NS(groups=[NS(group=0, weight=0.4), NS(group=0, weight=0.6)]),
        NS(groups=[NS(group=1, weight=9.0)]),
    ]))
    assert hg.weight_sum_for_bone(o, "DEF-hand.L") == 0.4, "同一顶点命中首个组后 break"
    assert hg.weight_sum_for_bone(o, "missing") == 0.0


def t_geometry_weight_audit_tracks_empty_and_missing():
    chain = ["DEF-hand.L", "DEF-palm.L", "DEF-finger.L"]
    segs = {"DEF-hand.L": ("H", "T"), "DEF-palm.L": ("P", "P"), "DEF-finger.L": ("F", "T2")}
    co = ["H", "F"]
    gi = {"v": NS(index=0)}
    o = NS(vertex_groups={**gi, "DEF-hand.L": NS(index=0), "DEF-finger.L": NS(index=1)},
           data=NS(vertices=[NS(groups=[NS(group=0, weight=1.0)])]))

    def dist_fn(p, h, t):
        return (0.0 if p == h else 9.0, 1.0)

    own, geom, empty, missing = hg.geometry_weight_audit(chain, segs, co, o, dist_fn)
    assert own == {"DEF-hand.L": 1, "DEF-palm.L": 0, "DEF-finger.L": 1}
    assert geom == 2 and empty == [] and missing == ["DEF-finger.L"]


def t_precheck_a0_collects_bad_bones_and_rounds_ratio():
    class Mat:
        def __matmul__(self, v):
            return v

    bones = {
        "DEF-hand.L": NS(head_local=("ok",), tail_local=("x",)),
        "DEF-f_index.01.L": NS(head_local=("bad",), tail_local=("x",)),
        "DEF-arm.L": NS(head_local=("bad",), tail_local=("x",)),
    }
    rig = NS(matrix_world=Mat(), data=NS(bones=bones))

    def available(co, head, tail):
        ok = head == ("ok",)
        return {"ok": ok, "a0": 12 if ok else 3, "ratio": 0.1 if ok else 0.456}

    a0list, bad = hg.precheck_a0(rig, [1, 2], available)
    assert a0list == ["DEF-hand.L", "DEF-f_index.01.L"]
    assert bad == [("DEF-f_index.01.L", 3, 0.46)]


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))