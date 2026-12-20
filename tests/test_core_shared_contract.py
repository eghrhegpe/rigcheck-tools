# -*- coding: utf-8 -*-
"""core 共享契约/参考系/规则常量回归：旧路径转发与行为一致。"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import outfit_scope, reframe, rig_names, rig_profile, view_contract
from tools.rig import rig_names as names_compat
from tools.rig import rig_profile as profile_compat
from tools.uv import outfit_scope as outfit_compat
from view import view_contract as view_compat


def main():
    assert rig_names.resolver is names_compat.resolver
    assert view_contract.normalize_view is view_compat.normalize_view
    spec = importlib.util.spec_from_file_location("_reframe_compat", ROOT / "parts" / "reframe.py")
    reframe_compat = importlib.util.module_from_spec(spec); spec.loader.exec_module(reframe_compat)
    assert reframe.fit is reframe_compat.fit
    assert rig_profile.WEIGHT_MAX_INFLUENCES == 4
    assert profile_compat.table is rig_profile.table
    assert outfit_scope.stamp_source is outfit_compat.stamp_source

    class Arm:
        def __init__(self, names):
            self.data = type("D", (), {"bones": set(names)})()

    r = rig_names.resolver(Arm(["DEF-foot.L", "mixamorig:RightHand"]))
    assert r("foot", "L") == "DEF-foot.L"
    assert r("hand", "R") == "mixamorig:RightHand"
    assert r("head", "L") is None
    assert rig_names.has_family(Arm(["DEF-thigh.R"]), "thigh", "R")

    assert view_contract.normalize_view(" Side ") == "right"
    assert view_contract.parse_views("front,bogus") == (["front"], ["bogus"])
    assert view_contract.order(["q34", "front", "back"]) == ["front", "back", "q34"]
    assert view_contract.require_pair(["left"]) == ["right"]

    class P:
        def __init__(self, x, y, z):
            self.x, self.y, self.z = x, y, z

    pts = [P(0.2, 0.0, z / 100.0) for z in range(101)]
    ref = reframe.fit(pts, len(pts))
    assert abs(ref.H - 1.0) < 1e-9 and ref.z_hem >= ref.z0
    assert ref.r_leg(ref.z_hip) > ref.r_shin

    asset = {"outfits": [{"name": "私服"}, {"name": "校服"}], "files": {"primary_outfit": "私服"}}
    idx = outfit_scope.build_index(asset)
    assert outfit_scope.stamp_source(idx, "reports/uv/私服/read.json") == ("私服", False)
    assert outfit_scope.stamp_source(idx, "unknown/read.json") == ("私服", True)

    assert "WEIGHT_MAX_INFLUENCES" in rig_profile.table()
    print("core shared contract OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())