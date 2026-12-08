# -*- coding: utf-8 -*-
import tempfile
from pathlib import Path
from PIL import Image
from shot_audit import audit_root
import prune_compat_links as P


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


if __name__ == "__main__":
    test_audit_ok_and_bad_link(); test_prune_only_links()
    print("test_layout_scripts 2/2 ok")
