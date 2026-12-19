# -*- coding: utf-8 -*-
"""sidecar_contract 的纯数据快照：cams 归一 + front_source 枚举。"""
from tools.gate import sidecar_contract as SC


def test_cams_legacy_and_spec_same():
    mat = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    legacy = {"front": mat, "left": [2] * 16}
    spec = {"front": {"matrix": mat, "ortho_scale": 1.0}, "left": [2] * 16}
    assert SC.normalize_cams(legacy) == SC.normalize_cams(spec) == {
        "front": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
                  0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0],
        "left": [2.0] * 16}


def test_axis_and_source_kind():
    assert SC.axis_vec("+Y") == (0.0, 1.0, 0.0)
    assert SC.axis_vec("-x") == (-1.0, 0.0, 0.0)
    assert SC.axis_vec("bad", default=(0, -1, 0)) == (0, -1, 0)
    assert SC.normalize_front_dir([0, -1, 0]) == [0.0, -1.0, 0.0]
    assert SC.normalize_front_dir([1, 0, 0]) == [1.0, 0.0, 0.0]
    assert SC.normalize_front_dir([0, 0, 0]) is None
    assert SC.front_source_kind("rig(+Y via ORG-toe.L)") == "rig"
    assert SC.front_source_kind("spec(four_view_gray:+Y)") == "spec"
    assert SC.front_source_kind("manual_override") == "manual_override"
    assert SC.front_source_kind("obj_facing(-Y HIGH)") == "obj_facing"
    assert SC.front_source_kind("default(-Y)") == "default"


if __name__ == "__main__":
    test_cams_legacy_and_spec_same()
    test_axis_and_source_kind()
    print("test_sidecar_contract 2/2 ok")
