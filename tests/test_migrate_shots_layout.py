# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import tempfile
from pathlib import Path
from shot import shot_migrate_layout as M


def test_dry_run_no_move():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td); (root / "visual_proof/a").mkdir(parents=True); (root / "visual_proof/a/x.png").write_text("x")
        (root / "shots_b").mkdir(); (root / "shots_b/y.png").write_text("y")
        M.main(["--root", td])
        assert (root / "visual_proof/a/x.png").exists()
        assert not (root / "shots/a").exists()


def test_apply_moves_and_symlinks():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td); (root / "visual_proof/a").mkdir(parents=True); (root / "visual_proof/a/x.png").write_text("x")
        (root / "shots_b").mkdir(); (root / "shots_b/y.png").write_text("y")
        M.main(["--root", td, "--apply"])
        assert (root / "shots/a/x.png").exists()
        assert (root / "shots/b/y.png").exists()
        assert (root / "visual_proof/a").is_symlink()
        assert (root / "shots_b").is_symlink()


def test_vrt_into_asset_and_idempotent():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td); (root / "vrt/a").mkdir(parents=True); (root / "vrt/a/v.json").write_text("{}")
        (root / "shots/a").mkdir(parents=True)
        M.main(["--root", td, "--vrt"])
        assert (root / "vrt/a/v.json").exists()
        M.main(["--root", td, "--vrt", "--apply"])
        assert (root / "shots/a/vrt/v.json").exists()
        assert (root / "vrt/a").is_symlink()
        # 已迁移的软链不应再被当候选
        M.main(["--root", td, "--vrt"])
        assert not (root / "shots/a/vrt").is_symlink()


if __name__ == "__main__":
    test_dry_run_no_move(); test_apply_moves_and_symlinks(); test_vrt_into_asset_and_idempotent()
    print("test_migrate_shots_layout 3/3 ok")
