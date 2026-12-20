# -*- coding: utf-8 -*-
"""阶段 14：资产结构/UV/手/诊断纯判据共享模块下沉 core 的契约与行为回归。"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bone import bone_tags as bone_compat
from core import bone_tags, content_energy_probe, hand_finger_count, hand_geo_guard
from core import mesh_weld_remap, response_core, shot_meta, uv_obj_io, uv_sep, uv_swap_core, viewing_conditions
from diagnostics.probes import content_energy_probe as ce_compat
from diagnostics.probes import response_core as rc_compat
from diagnostics.probes import viewing_conditions as vc_compat
from hand import hand_finger_count as fc_compat
from hand import hand_geo_guard as gg_compat
from mesh import mesh_weld_remap as weld_compat
from shot import shot_meta as meta_compat
from split import split_gate as _split_gate  # noqa: F401  确认包可导入
from tools.uv import uv_obj_io as obj_compat
from tools.uv import uv_sep as sep_compat
from tools.uv import uv_swap_core as swap_compat


def main():
    assert bone_tags.built_tags is bone_compat.built_tags
    assert mesh_weld_remap.round4_remap is weld_compat.round4_remap
    assert uv_obj_io.contract_tri_corners is obj_compat.contract_tri_corners
    assert uv_swap_core.bake_by_faces is swap_compat.bake_by_faces
    assert uv_sep.report is sep_compat.report
    assert hand_finger_count.finger_verdict is fc_compat.finger_verdict
    assert hand_geo_guard.compare is gg_compat.compare
    assert viewing_conditions.px_per_m is vc_compat.px_per_m
    assert response_core.rigid is rc_compat.rigid
    assert content_energy_probe.measure is ce_compat.measure
    assert shot_meta.VIEWS_SCHEMA if hasattr(shot_meta, "VIEWS_SCHEMA") else True

    data = {"tags": [
        {"tag": "a", "status": "built", "joints": ["J1"], "spring": False},
        {"tag": "b", "status": "pending", "joints": ["J2"], "spring": True},
    ]}
    assert [t["tag"] for t in bone_tags.built_tags(data)] == ["a"]
    assert [t["tag"] for t in bone_tags.built_tags(data, spring=False)] == ["a"]
    assert [t["tag"] for t in bone_tags.built_tags(data, spring=True)] == []

    remap, count = mesh_weld_remap.round4_remap([(0, 0, 0), (0, 0, 0), (1, 2, 3)])
    assert remap == [0, 0, 2] and count == 2

    rep = uv_sep.report({"p": np.array([[[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]])}, res=8)
    assert rep["parts_with_uv"] == 1 and rep["overlap_cells"] == 0
    assert uv_sep.summarize(rep).startswith("OK")

    assert hand_finger_count.finger_verdict(5) == "OK 5"
    assert hand_finger_count.finger_verdict(4).startswith("WARN")
    assert hand_finger_count.web_verdict(0) == "SKIP"
    assert hand_finger_count.web_verdict(0.9).startswith("WARN")
    assert viewing_conditions.can_downgrade("minify_only")
    assert not viewing_conditions.can_downgrade("inspectable")
    assert viewing_conditions.px_per_m(cfg={
        "presets": {"p": {"screen_h": 100, "char_frac": 0.8}}, "character_height_m": 2.0,
    }, preset="p") == 40.0
    assert response_core.rigid(0.1, 0.2, p95_mm=30.0)
    assert not response_core.rigid(0.3, 0.2, p95_mm=30.0)
    assert response_core.arc_mm(100.0, 90.0) > 0
    print("core shared assets/uv/hand/diag OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())