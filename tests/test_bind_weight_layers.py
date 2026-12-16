"""Contract and semantic preflight must not claim that empty data is a good binding."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rig.rig_bind_semantics import Bone, inspect, part_side
from weight.weight_bind_contract import audit, constrain, trace_part
from part.part_roles import propose, zone_for


def fixture(names, axis=0, shift=10):
    def place(x, z):
        xy = [shift, -7]
        xy[axis] += x
        return (*xy, z)
    spec = [(None, 0, 0), (0, 0, 1), (0, 1, 0), (0, -1, 0),
            (2, 1, -1), (3, -1, -1), (4, 1, -2), (5, -1, -2)]
    return [Bone(name, names[parent] if parent is not None else None, place(x, z))
            for name, (parent, x, z) in zip(names, spec)]


def test_semantics_use_hierarchy_and_rig_frame_not_world_x_or_subset_names():
    for names in (
        ["DEF-spine", "DEF-spine.004", "DEF-thigh.L", "DEF-thigh.R",
         "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R"],
        ["DEF-hips", "DEF-chest", "DEF-thigh.L", "DEF-thigh.R",
         "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R"],
        ["mixamorig:Hips", "mixamorig:Spine2", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
         "mixamorig:LeftLeg", "mixamorig:RightLeg", "mixamorig:LeftFoot", "mixamorig:RightFoot"],
    ):
        bones = fixture(names, axis=1)
        rep = inspect(bones)
        assert rep["axis_xy"] == [0.0, 1.0]
        assert rep["capabilities"]["leg_chain"] == ["L", "R"]
        assert part_side([bones[2].head] * 10, "shoe_R_01", rep)["side_conflict"]
        assert part_side([bones[2].head, bones[3].head], "cloth_top", rep)["geometry"] == "both"


def test_semantics_reject_conflicting_pair_directions_and_broken_ancestry():
    names = ["Hips", "Spine", "thigh.L", "thigh.R", "shin.L", "shin.R", "foot.L", "foot.R"]
    bones = fixture(names)
    orig_left = bones[-2].head
    bones[-2] = Bone(bones[-2].name, names[5], bones[-1].head)
    bones[-1] = Bone(bones[-1].name, names[4], orig_left)
    result = inspect(bones)
    assert "OPPOSED_MIRROR_PAIRS" in result["warnings"]
    assert result["axis_xy"] is None
    assert result["capabilities"]["leg_chain"] == []
    assert part_side([bones[2].head], "shoe_R_01", result)["geometry"] == "unknown"


def test_normalized_candidate_policy_recognizes_torso_without_unknown_fallback():
    names = ["mixamorig:Hips", "mixamorig:Spine2", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
             "mixamorig:LeftLeg", "mixamorig:RightLeg", "mixamorig:LeftFoot", "mixamorig:RightFoot"]
    rig = inspect(fixture(names))
    assert zone_for("cloth_upper", "L", names, rig=rig) == set(names[:2])
    assert zone_for("shoe", "R", names, rig=rig) == {names[5], names[7]}
    assert zone_for("unknown", "L", names, rig=rig) is None
    # The numbered profile must preserve its old narrow whitelist byte-for-byte.
    numbered = ["DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
                "DEF-spine.004", "DEF-upper_arm.L", "DEF-shoulder.R"]
    profile = inspect([Bone(n, None, (0, 0, 0)) for n in numbered])
    assert zone_for("cloth_upper", "L", numbered, rig=profile) == zone_for("cloth_upper", "L", numbered)


def test_small_part_is_not_control_with_head_hint_and_spatial_evidence():
    feature = {"name": "head_07", "verts": 56, "zspan": 0.02, "side": "L"}
    assert propose(feature)["role"] == "control"
    assert propose(feature, head_region=True)["role"] == "skin_head"
    assert propose(feature | {"name": "WGT-head_07"}, head_region=True)["role"] == "control"
    assert propose(feature | {"name": "spare"}, head_region=True)["role"] == "control"


def test_contract_distinguishes_zero_coverage_illegal_scope_and_density():
    plan = [[], [("missing", 0.25), ("a", 0.25)], [(n, 0.2) for n in "abcde"],
            [("a", 1), ("b", float("nan"))]]
    got = audit(plan, set("abcde"), allowed=set("abcd"))
    assert (got["zero"], got["off_sum"], got["over_limit"], got["max_influences"]) == (1, 1, 1, 5)
    assert got["illegal"] == {"missing": 1}
    assert got["outside_candidates"] == {"e": 1}
    assert got["invalid_values"] == 1
    clamped = constrain(plan, set("abcde"))
    assert clamped[0] == []
    assert clamped[1] == [("a", 1.0)]
    assert clamped[2] == [(n, 0.25) for n in "abcd"]
    assert clamped[3] == [("a", 1.0)]


def test_budget_can_preserve_existing_thigh_cap_without_filling_empty_rows():
    raw = [[("hip", .13), ("knee", .05), ("cloth_a", .60), ("cloth_b", .20), ("cloth_c", .02)],
           [], [("hip", 1.0)]]
    clamped = constrain(raw, {"hip", "knee", "cloth_a", "cloth_b", "cloth_c"},
                        mass_cap=({"hip", "knee"}, .18))
    assert len(clamped[0]) == 4
    assert abs(sum(w for _, w in clamped[0]) - 1.0) < 1e-12
    assert abs(sum(w for n, w in clamped[0] if n in {"hip", "knee"}) - .18) < 1e-12
    assert clamped[1] == []
    assert clamped[2] == []  # the cap is infeasible; adding a new bone is not allowed


def test_trace_separates_filter_solver_and_postprocess_losses():
    base = dict(vertices=5, requested={"a"}, before_filter={"a"}, after_filter={"a"},
                final_candidates={"a"}, method="distance", initial_zero=0, written_zero=0)
    assert trace_part(**(base | {"after_filter": set(), "final_candidates": set(),
                                "initial_zero": 5, "written_zero": 5}))["cause"] == "FILTER_EMPTIED"
    assert trace_part(**(base | {"initial_zero": 2, "written_zero": 3}))["cause"] == "SOLVER_UNWEIGHTED"
    assert trace_part(**(base | {"written_zero": 1}))["cause"] == "POSTPROCESS_LOSS"
    assert trace_part(**(base | {"requested": set(), "before_filter": set(),
                                "after_filter": set(), "final_candidates": set(),
                                "initial_zero": 5, "written_zero": 5}))["cause"] == "NO_INITIAL_CANDIDATES"


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("7 bind layer tests passed")
