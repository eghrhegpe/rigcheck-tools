# -*- coding: utf-8 -*-
"""paths_hash 资产/成品根路径解析：dist_path / asset_path。"""
from __future__ import annotations
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_dist_path_layout_and_env():
    from paths_hash import dist_path
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "rigcheck-dist").mkdir()
        local = root / "rigcheck-dist" / "a.blend"
        other = root / "other-dist"
        other.mkdir()
        clean = {"RIGCHECK_BINDING": "", "RIGCHECK_DIST": ""}
        with mock.patch.dict(os.environ, clean, clear=False):
            assert dist_path("a.blend", root=root) == local
            with mock.patch.dict(os.environ, {**clean, "RIGCHECK_DIST": str(other)}):
                assert dist_path("a.blend", root=root) == other / "a.blend"
            with mock.patch.dict(os.environ, {**clean, "RIGCHECK_BINDING": str(other)}):
                assert dist_path("a.blend", root=root) == other / "a.blend"


def test_asset_path_finds_and_falls_back():
    from paths_hash import asset_path
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        assets = root / "rigcheck-assets"
        (assets / "角色" / "服").mkdir(parents=True)
        got = assets / "角色" / "服" / "x.fbx"
        got.write_text("x", encoding="utf-8")
        clean = {"RIGCHECK_BINDING": "", "RIGCHECK_DIST": "", "RIGCHECK_ASSETS": ""}
        with mock.patch.dict(os.environ, clean, clear=False):
            assert asset_path("角色/服/x.fbx", root=root) == got
            miss = asset_path("角色/服/missing.fbx", root=root)
            assert miss == assets / "角色" / "服" / "missing.fbx"
        override = root / "custom-assets"
        (override / "角色" / "服").mkdir(parents=True)
        want = override / "角色" / "服" / "y.fbx"
        want.write_text("y", encoding="utf-8")
        with mock.patch.dict(os.environ, {**clean, "RIGCHECK_ASSETS": str(override)}):
            assert asset_path("角色/服/y.fbx", root=root) == want


def test_repo_rel_keeps_symlinked_reports_lexical():
    """reports 软链到仓外时，repo_rel 仍应写仓库相对路径，不泄漏外仓绝对路径。"""
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        root = base / "main"
        (root / "_rigcheck").mkdir(parents=True)
        ext = base / "rigcheck-reports"
        (ext / "legacy").mkdir(parents=True)
        (root / "_rigcheck" / "reports").symlink_to(ext, target_is_directory=True)
        with mock.patch.object(paths_hash, "REPO_ROOT", root):
            got = paths_hash.repo_rel(root / "_rigcheck" / "reports" / "legacy" / "x.json")
            assert got == "_rigcheck/reports/legacy/x.json", got


def test_repo_rel_and_resolve_use_logical_prefix_in_worktree_layouts():
    """工具仓目录不叫 _rigcheck（同级 worktree / 改名检出）时，仓内路径仍统一写 _rigcheck/...。"""
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        wt = base / "wt"
        main, tool = wt / "main", wt / "rigcheck"
        main.mkdir(parents=True)
        tool.mkdir()
        (tool / "paths_hash.py").write_text("", encoding="utf-8")
        (tool / "architecture.json").write_text("", encoding="utf-8")
        (tool / "reports").mkdir()
        target = tool / "reports" / "x.json"
        target.write_text("{}", encoding="utf-8")
        with mock.patch.object(paths_hash, "REPO_ROOT", main), \
             mock.patch.object(paths_hash, "TOOL_REPO_ROOT", tool):
            assert paths_hash.repo_rel(target) == "_rigcheck/reports/x.json"
            assert paths_hash.resolve("_rigcheck/reports/x.json") == target
            assert paths_hash.effective_tool_root(main) == tool

        direct = base / "renamed_tool"
        direct.mkdir()
        (direct / "paths_hash.py").write_text("", encoding="utf-8")
        (direct / "architecture.json").write_text("", encoding="utf-8")
        (direct / "reports").mkdir()
        dt = direct / "reports" / "y.json"
        dt.write_text("{}", encoding="utf-8")
        with mock.patch.object(paths_hash, "REPO_ROOT", base), \
             mock.patch.object(paths_hash, "TOOL_REPO_ROOT", direct):
            assert paths_hash.repo_rel(dt) == "_rigcheck/reports/y.json"
            assert paths_hash.resolve("_rigcheck/reports/y.json") == dt


if __name__ == "__main__":
    bad = 0
    for fn in (test_dist_path_layout_and_env, test_asset_path_finds_and_falls_back, test_repo_rel_keeps_symlinked_reports_lexical, test_repo_rel_and_resolve_use_logical_prefix_in_worktree_layouts):
        try:
            fn()
            print("  OK " + fn.__name__)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (fn.__name__, type(e).__name__, e))
            bad += 1
    print("paths_hash 资产路径 %d 项%s" % (4, "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)