# -*- coding: utf-8 -*-
"""pose_verdict_delta：区分源版本变化与同源判词漂移。"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.viewer import pose_verdict_delta as vd  # noqa: E402


def _ev(aid, sha, verdict, source_file="a.blend", geo="geo1", worst=None):
    return {
        "schema": "pose_evidence_v1",
        "asset": {"id": aid, "label": aid, "dir": "角色A",
                  "version": {"source_file": source_file, "source_sha256": sha,
                              "source_kind": "blend", "geo_hash": geo}},
        "formal": {"verdict": verdict, "worst": worst or {}},
        "localization": [{"class": "skin", "part": "Body", "p999": 3.5}],
        "shadow": {"enabled": True, "observation_only": True},
        "isolation": {"shadow_never_changes_formal_verdict": True},
    }


def test_same_source_verdict_drift_is_flagged():
    old = _ev("a", "1" * 64, "FAIL CLOTH")
    new = _ev("a", "1" * 64, "FAIL SKIN")
    r = vd.classify_delta(old, new)
    assert r["classification"] == "same_source_verdict_drift", r
    assert r["same_source"] is True and r["verdict_changed"] is True


def test_source_version_changed_keeps_geo_and_verdict_delta():
    old = _ev("a", "1" * 64, "FAIL HAIR+CLOTH", "old_work.blend",
              worst={"cloth": {"p999": 81.153, "part": "other_03"}})
    new = _ev("a", "2" * 64, "FAIL SKIN", "final.blend",
              worst={"skin": {"p999": 3.659, "part": "Body"}})
    r = vd.classify_delta(old, new)
    assert r["classification"] == "source_version_changed", r
    assert r["same_source"] is False and r["same_geo_hash"] is True
    assert r["verdict_changed"] is True
    assert r["old_worst"]["cloth"]["p999"] == 81.153
    assert r["new_worst"]["skin"]["p999"] == 3.659


def test_compare_dirs_counts_missing_and_stable():
    with tempfile.TemporaryDirectory() as td:
        old_dir, new_dir = Path(td) / "old", Path(td) / "new"
        old_dir.mkdir(); new_dir.mkdir()
        (old_dir / "pose_evidence_a.json").write_text(json.dumps(_ev("a", "1" * 64, "OK")), encoding="utf-8")
        (new_dir / "pose_evidence_a.json").write_text(json.dumps(_ev("a", "1" * 64, "OK")), encoding="utf-8")
        (old_dir / "pose_evidence_b.json").write_text(json.dumps(_ev("b", "1" * 64, "OK")), encoding="utf-8")
        (new_dir / "pose_evidence_c.json").write_text(json.dumps(_ev("c", "2" * 64, "FAIL SKIN")), encoding="utf-8")
        doc = vd.compare_dirs(str(old_dir), str(new_dir))
        assert doc["total"] == 3
        assert doc["summary"] == {"stable": 1, "missing_new": 1, "missing_old": 1}, doc["summary"]


if __name__ == "__main__":
    test_same_source_verdict_drift_is_flagged()
    test_source_version_changed_keeps_geo_and_verdict_delta()
    test_compare_dirs_counts_missing_and_stable()
    print("pose_verdict_delta 3 项全过")