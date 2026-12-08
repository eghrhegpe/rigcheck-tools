# -*- coding: utf-8 -*-
import tempfile
from pathlib import Path
import migrate_shots_layout as M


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


if __name__ == "__main__":
    test_dry_run_no_move(); test_apply_moves_and_symlinks()
    print("test_migrate_shots_layout 2/2 ok")
