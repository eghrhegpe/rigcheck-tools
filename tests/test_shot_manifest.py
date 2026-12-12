# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import tempfile
from pathlib import Path
from PIL import Image
from shot import shot_manifest as SM


def _png(p): Image.new("RGB", (8, 8), "gray").save(p)


def test_order_and_verified():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "a"; d.mkdir()
        for v in ("back", "front", "right", "left"):
            _png(d / f"asset_{v}.png")
        (d / "selfcheck.json").write_text("{}")
        doc = SM.build(d, "asset", 8, {"generated": "t"}, {})
        assert doc["view_order"] == ["front", "left", "right", "back"]
        assert doc["status"] == "verified"
        assert doc["evidence_status"] == "verified" and doc["status_scope"] == "evidence"
        assert doc["legacy"] is False
        assert doc["evidence_schema"] == "view_evidence/v2"
        assert doc["schema"] == "shot_manifest/v2"
        assert "checks" not in doc["selfcheck"] and "views" not in doc["selfcheck"]
        assert doc["view_evidence"]["front"]["path"].endswith("asset_front.png")
        assert doc["view_evidence"]["front"]["size"] == [8, 8]


def test_partial_and_legacy():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "b"; d.mkdir(); _png(d / "b_front.png")
        doc = SM.build(d, "b", 8, {}, {}, status="partial", legacy=True)
        assert doc["status"] == "partial" and doc["legacy"] is True
        assert doc["views"] == {"front": str(d / "b_front.png")}


def test_checks_are_asset_level_and_vrt_per_view():
    import json
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "c"; d.mkdir(); _png(d / "c_front.png")
        (d / "vrt").mkdir()
        (d / "vrt" / "vrt_index.json").write_text(json.dumps({
            "entries": [{"view": "front", "verdict": "FAIL", "metrics": "m.json"}]}), encoding="utf-8")
        sc = {"verdict": "PASS", "checks": [
            {"id": "C0", "level": "pass"},
            {"id": "C2", "level": "warn", "cause": "edge_dev",
             "values": {"edge_verdict": "FAIL", "edge_reason": "shift"}}],
              "views": {"front": {"size": [8, 8], "bbox": [0, 0, 8, 8],
                                  "fg_px": 32, "fg_frac": 0.5, "ncomp": 1}}}
        doc = SM.build(d, "c", 8, sc, {}, vrt=d / "vrt")
        ve = doc["view_evidence"]["front"]
        assert doc["vrt_index"].endswith("vrt_index.json")
        assert doc["checks"] == {"C0": "pass", "C2": "warn"} and ve["fg_px"] == 32
        assert "checks" not in ve and "check_meta" not in ve
        assert doc["check_meta"]["C2"]["edge_verdict"] == "FAIL"
        assert ve["vrt"]["verdict"] == "FAIL"
        assert "metrics" not in ve["vrt"]
        assert doc["check_verdict"] == "PASS" and doc["qa_verdict"] is None


def test_status_is_evidence_only_not_qa():
    """信封完整 ≠ 验收通过：verified 可以配 qa_verdict=fail，两字段各说各的。"""
    import json
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "d"; d.mkdir()
        for v in ("front", "left", "right", "back"):
            _png(d / f"d_{v}.png")
        (d / "selfcheck.json").write_text(json.dumps(
            {"generated": "t", "verdict": "FAIL", "qa_verdict": "fail"}))
        doc = SM.build(d, "d", 8, json.loads((d / "selfcheck.json").read_text()), {})
        assert doc["status"] == "verified" and doc["status_scope"] == "evidence"
        assert doc["qa_verdict"] == "fail" and doc["qa_verdict"] != doc["status"]


def test_legacy_manifest_falls_back():
    doc = {"views": {"front": "/x/f.png"},
           "selfcheck": {"checks": [{"id": "C0", "level": "pass"}],
                         "views": {"front": {"size": [8, 8], "fg_px": 3}}}}
    ve = SM.evidence_views(doc)
    assert ve["front"]["path"] == "/x/f.png"
    assert ve["front"]["checks"] == {"C0": "pass"}
    assert ve["front"]["fg_px"] == 3


def test_enrich_legacy_doc():
    doc = {"asset": "a", "generated": "t", "view_order": ["front"],
           "views": {"front": "/x/f.png"},
           "selfcheck": {"verdict": "PASS", "checks": [{"id": "C0", "level": "pass"}]}}
    got = SM.enrich(doc)
    assert got["evidence_schema"] == "view_evidence/v2"
    assert got["view_evidence"]["front"]["path"] == "/x/f.png"
    assert got["checks"] == {"C0": "pass"}
    assert "checks" not in got["view_evidence"]["front"]
    assert got["check_verdict"] == "PASS"
    assert got["selfcheck"]["asset"] == "a" and got["selfcheck"]["view_order"] == ["front"]


if __name__ == "__main__":
    test_order_and_verified(); test_partial_and_legacy()
    test_checks_are_asset_level_and_vrt_per_view()
    test_status_is_evidence_only_not_qa()
    test_legacy_manifest_falls_back()
    test_enrich_legacy_doc()
    print("test_shot_manifest 6/6 ok")
