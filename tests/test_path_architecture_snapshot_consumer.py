# -*- coding: utf-8 -*-
"""路径架构测绘消费 RepoFacts 共享 inventory 的回归测试（含 fallback）。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.ci import repo_facts as RF  # noqa: E402
from infrastructure.inventory import path_architecture as pa  # noqa: E402


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _build_repo(root: Path) -> None:
    _write(root, "paths_hash.py", "x = root / '_rigcheck'\n")
    _write(root, "alpha.py", "import beta\nfrom paths_hash import reports_root\n")
    _write(root, "pkg/__init__.py", "")
    _write(root, "pkg/mod.py", "from alpha import x\n")
    _write(root, "tests/test_alpha.py", "import alpha\n")


class PathArchitectureSnapshotConsumerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _build_repo(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def test_snapshot_inventory_avoids_directory_walk_and_matches_fallback(self):
        base = pa.build_map(self.root)
        self.assertEqual(base["summary"]["inventory_source"], "walk")
        snap = RF.build_snapshot(self.root, use_cache=False)
        snap_path = RF.save_snapshot(snap, self.root / ".gate_cache" / "rf.json")
        env = {RF.SNAPSHOT_ENV: str(snap_path), RF.SNAPSHOT_ID_ENV: snap["snapshot_id"]}
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.object(pa, "_walk_py_files", side_effect=AssertionError("不应遍历目录")):
            got = pa.build_map(self.root)
        self.assertEqual(got["summary"]["inventory_source"], "snapshot")
        self.assertEqual(got["summary"]["scripts"], base["summary"]["scripts"])
        self.assertEqual(got["modules"], base["modules"])
        self.assertEqual(got["edges"], base["edges"])

    def test_bad_snapshot_id_falls_back_to_walk(self):
        snap = RF.build_snapshot(self.root, use_cache=False)
        snap_path = RF.save_snapshot(snap, self.root / ".gate_cache" / "rf.json")
        env = {RF.SNAPSHOT_ENV: str(snap_path), RF.SNAPSHOT_ID_ENV: "wrong-id"}
        with mock.patch.dict(os.environ, env, clear=False):
            got = pa.build_map(self.root)
        self.assertEqual(got["summary"]["inventory_source"], "walk")
        self.assertGreater(got["summary"]["scripts"], 0)

    def test_snapshot_root_mismatch_falls_back_to_walk(self):
        other = Path(self._tmp.name) / "other"
        other.mkdir()
        _write(other, "x.py", "x = 1\n")
        snap = RF.build_snapshot(other, use_cache=False)
        snap_path = RF.save_snapshot(snap, self.root / ".gate_cache" / "rf.json")
        env = {RF.SNAPSHOT_ENV: str(snap_path), RF.SNAPSHOT_ID_ENV: snap["snapshot_id"]}
        with mock.patch.dict(os.environ, env, clear=False):
            got = pa.build_map(self.root)
        self.assertEqual(got["summary"]["inventory_source"], "walk")
        self.assertGreater(got["summary"]["scripts"], 0)


if __name__ == "__main__":
    unittest.main()
