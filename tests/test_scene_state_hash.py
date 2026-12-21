# -*- coding: utf-8 -*-
"""core.scene_state_hash 纯 Python 回归。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.scene_state_hash import (  # noqa: E402
    canonical_json, compare_states, full_digest, split_state,
)


def _snap(delta=0.0):
    return {
        "frame": [113, 0.0],
        "active": "ComboArm",
        "anim": {"action": "combo_driver", "use_nla": True,
                 "tracks": [{"name": "t", "mute": False, "strips": []}]},
        "rig": {
            "pose": {
                "modes": {"B": "XYZ"},
                "basis": {"B": [1.0, 0.0, 0.0, 0.0]},
                "world": {"B": [1.0 + delta, 0.0, 0.0, 0.0]},
                "euler": {"B": [0.1 + delta, 0.0, 0.0]},
                "location": {"B": [0.0, 0.0, 0.0]},
                "scale": {"B": [1.0, 1.0, 1.0]},
            },
            "anim": {"action": "rig_nla_driver"},
        },
    }


def test_canonical_and_digest_are_deterministic():
    a = {"b": 1.234567, "a": [1, -0.0, {"z": True}]}
    b = {"a": [1, 0.0, {"z": True}], "b": 1.234567}
    assert canonical_json(a) == canonical_json(b)
    assert "-0" not in canonical_json(a)
    assert full_digest(a) == full_digest(b)
    assert len(full_digest(a)) == 64
    assert len(full_digest(a, short=16)) == 16
    assert full_digest({"v": 1.234}, precision=2) == full_digest({"v": 1.231}, precision=2)
    assert full_digest({"v": 1.234}, precision=2) != full_digest({"v": 1.25}, precision=2)


def test_split_state_removes_pose_matrices_only():
    semantic, pose = split_state(_snap())
    assert sorted(pose) == [
        "$.rig.pose.basis", "$.rig.pose.euler", "$.rig.pose.location",
        "$.rig.pose.scale", "$.rig.pose.world"]
    assert "pose" in semantic["rig"]
    for k in ("basis", "world", "euler", "location", "scale"):
        assert k not in semantic["rig"]["pose"]
    assert semantic["rig"]["pose"]["modes"] == {"B": "XYZ"}
    assert semantic["frame"] == [113, 0.0]
    assert semantic["rig"]["anim"] == {"action": "rig_nla_driver"}


def test_compare_states_semantic_and_pose_tolerance():
    base = _snap()
    ok = compare_states(base, _snap(3e-4), pose_tol=5e-4)
    assert ok["equal"] and ok["semantic_equal"] and ok["pose_equal"]
    assert ok["semantic_digest_before"] == ok["semantic_digest_after"]
    assert abs(ok["pose_max_abs"]["world"] - 3e-4) < 1e-12
    assert not ok["full_equal"]

    bad_pose = compare_states(base, _snap(8e-4), pose_tol=5e-4)
    assert bad_pose["semantic_equal"]
    assert not bad_pose["pose_equal"]
    assert abs(bad_pose["pose_max_abs"]["world"] - 8e-4) < 1e-12
    assert any("world" in p for p in bad_pose["pose_diff"])
    assert any("euler" in p for p in bad_pose["pose_diff"])

    bad_sem = _snap()
    bad_sem["anim"]["action"] = "other"
    res = compare_states(base, bad_sem)
    assert not res["equal"] and not res["semantic_equal"]
    assert res["pose_equal"]
    assert any("anim.action" in p for p in res["semantic_diff"])


def test_compare_states_missing_pose_path_fails():
    base = _snap()
    missing = _snap()
    del missing["rig"]["pose"]["basis"]
    res = compare_states(base, missing)
    assert not res["equal"] and not res["pose_equal"]
    assert res["pose_diff"] == ["$.rig.pose.basis"]