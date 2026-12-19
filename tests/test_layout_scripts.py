# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import tempfile
from pathlib import Path
from PIL import Image
from shot.shot_audit import audit_root
from infrastructure.ci import prune_compat_links as P


def _png(p): Image.new("RGB", (8, 8), "gray").save(p)


def test_audit_ok_and_bad_link():
    with tempfile.TemporaryDirectory() as td:
        rep = Path(td); (rep / "shots/zz_trial").mkdir(parents=True); _png(rep / "shots/zz_trial/zz_trial_front.png")
        (rep / "visual_proof").mkdir(); (rep / "visual_proof/zz_trial").symlink_to(rep / "shots/zz_trial")
        r = audit_root(rep)
        assert r["errors"] == [] and r["links"] == 1
        (rep / "shots/zz_trial").rename(rep / "shots/gone")
        r = audit_root(rep)
        assert any("软链目标不存在" in e for e in r["errors"])


def test_prune_only_links():
    with tempfile.TemporaryDirectory() as td:
        rep = Path(td); (rep / "shots/zz_trial").mkdir(parents=True); _png(rep / "shots/zz_trial/zz_trial_front.png")
        (rep / "visual_proof").mkdir(); link = rep / "visual_proof/zz_trial"; link.symlink_to(rep / "shots/zz_trial")
        old = P._refs; P._refs = lambda reports: set()
        try:
            P.main(["--root", str(rep), "--apply"])
        finally:
            P._refs = old
        assert not link.exists() and (rep / "shots/zz_trial/zz_trial_front.png").exists()


def test_audit_reports_evidence_status_and_drift():
    import json
    with tempfile.TemporaryDirectory() as td:
        rep = Path(td); d = rep / "shots/mix"; d.mkdir(parents=True)
        _png(d / "mix_front.png")
        (d / "shot_manifest.json").write_text(json.dumps(
            {"status": "verified", "evidence_status": "verified",
             "status_scope": "evidence", "qa_verdict": "pass", "views": {}}))
        d2 = rep / "shots/drift"; d2.mkdir()
        _png(d2 / "drift_front.png")
        (d2 / "shot_manifest.json").write_text(json.dumps(
            {"status": "verified", "evidence_status": "partial", "qa_verdict": "pass", "views": {}}))
        r = audit_root(rep)
        assert r["evidence_status"] == {"verified": 1, "partial": 1}
        assert any("口径不自洽" in w for w in r["warnings"])
        assert "drift" in " ".join(r["status_scope_drift"])


def test_audit_flags_contact_index_v2_violation():
    import json
    with tempfile.TemporaryDirectory() as td:
        rep = Path(td); d = rep / "shots/dupgeom"; d.mkdir(parents=True)
        _png(d / "dupgeom_front.png")
        sc = rep / "sc.json"
        sc.write_text(json.dumps({"views": {"front": {"bbox": [0, 0, 1, 1]}}}))
        (d / "shot_manifest.json").write_text(json.dumps({"status": "verified", "views": {}}))
        (d / "contact_index.json").write_text(json.dumps({
            "schema": "contact_index/v2",
            "info": {"selfcheck": str(sc), "views": {"front": {"bbox": [0, 0, 1, 1]}}}}))
        r = audit_root(rep)
        assert any("selfcheck 与 views" in e for e in r["errors"])


if __name__ == "__main__":
    test_audit_ok_and_bad_link(); test_prune_only_links()
    test_audit_reports_evidence_status_and_drift()
    test_audit_flags_contact_index_v2_violation()
    print("test_layout_scripts 4/4 ok")
