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


def _assert_file_not_found(fn):
    try:
        fn()
    except FileNotFoundError:
        return
    raise AssertionError("应报 FileNotFoundError")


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
        clean = {"RIGCHECK_BINDING": "", "RIGCHECK_DIST": "", "RIGCHECK_ASSETS": "",
                 "RIGCHECK_TOOL_ROOT": "", "RIGCHECK_MAIN_ROOT": "", "RIGCHECK_REPORTS_ROOT": ""}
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


def test_roots_env_overrides_and_fail_fast():
    """显式环境变量覆盖根解析；无效的 tool/main 根必须报错而不是静默回落。"""
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        main, tool, reports = base / "main", base / "custom_tool", base / "reports_ext"
        main.mkdir()
        tool.mkdir()
        (tool / "paths_hash.py").write_text("", encoding="utf-8")
        (tool / "architecture.json").write_text("", encoding="utf-8")
        reports.mkdir()
        target = reports / "x.json"
        target.write_text("{}", encoding="utf-8")
        env = {
            "RIGCHECK_TOOL_ROOT": str(tool),
            "RIGCHECK_MAIN_ROOT": str(main),
            "RIGCHECK_REPORTS_ROOT": str(reports),
        }
        with mock.patch.dict(os.environ, env, clear=False):
            r = paths_hash.get_roots()
            assert (r.tool_root, r.main_root, r.reports_root) == (tool, main, reports), r
            assert paths_hash.tool_repo_root() == tool
            assert paths_hash.main_repo_root() == main
            assert paths_hash.reports_root() == reports
            assert paths_hash.reports_root(tool) == reports
            assert paths_hash.repo_rel(tool / "reports" / "x.json") == "_rigcheck/reports/x.json"
            assert paths_hash.resolve("_rigcheck/reports/x.json") == target
            assert paths_hash.repo_rel(target) == "_rigcheck/reports/x.json"
        with mock.patch.dict(os.environ, {"RIGCHECK_TOOL_ROOT": str(base / "missing")}, clear=False):
            _assert_file_not_found(paths_hash.get_roots)
        with mock.patch.dict(os.environ, {"RIGCHECK_TOOL_ROOT": "", "RIGCHECK_MAIN_ROOT": str(base / "missing")}, clear=False):
            _assert_file_not_found(paths_hash.get_roots)


def test_roots_explicit_args_outrank_env_and_methods_are_self_contained():
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        env_tool, env_main = base / "env_tool", base / "env_main"
        for d in (env_tool, env_main):
            d.mkdir()
        tool, main, reports = base / "exp_tool", base / "exp_main", base / "exp_reports"
        main.mkdir()
        (main / "docs").mkdir()
        tool.mkdir()
        (tool / "paths_hash.py").write_text("", encoding="utf-8")
        (tool / "architecture.json").write_text("", encoding="utf-8")
        reports.mkdir()
        env = {"RIGCHECK_TOOL_ROOT": str(env_tool), "RIGCHECK_MAIN_ROOT": str(env_main),
               "RIGCHECK_REPORTS_ROOT": str(base / "env_reports")}
        with mock.patch.dict(os.environ, env, clear=False):
            r = paths_hash.get_roots(tool_root=tool, main_root=main, reports_root=reports)
            assert (r.tool_root, r.main_root, r.reports_root) == (tool, main, reports), r
        # 显式 root 同样应压过环境变量，避免测试/单次调用被全局环境劫持。
        hub = base / "hub"
        nested = hub / "_rigcheck"
        nested.mkdir(parents=True)
        (nested / "paths_hash.py").write_text("", encoding="utf-8")
        (nested / "architecture.json").write_text("", encoding="utf-8")
        with mock.patch.dict(os.environ, env, clear=False):
            r2 = paths_hash.get_roots(root=hub)
            assert (r2.tool_root, r2.main_root) == (nested, hub), r2
        r3 = paths_hash.Roots(tool_root=tool, main_root=main, reports_root=reports)
        target = reports / "z.json"
        target.write_text("{}", encoding="utf-8")
        tool_file = tool / "fam" / "x.py"
        tool_file.parent.mkdir()
        tool_file.write_text("", encoding="utf-8")
        assert r3.rel(target) == "_rigcheck/reports/z.json"
        assert r3.rel(tool_file) == "_rigcheck/fam/x.py"
        assert r3.rel(main / "docs" / "a.md") == "docs/a.md"
        assert r3.resolve("_rigcheck/reports/z.json") == target
        assert r3.resolve("_rigcheck/fam/x.py") == tool_file
        cwd = base / "cwd"
        cwd.mkdir()
        (cwd / "only_cwd.txt").write_text("", encoding="utf-8")
        assert r3.resolve("only_cwd.txt") == main / "only_cwd.txt"
        assert r3.resolve("only_cwd.txt", cwd=cwd) == cwd / "only_cwd.txt"
        assert r3.dist_root == (paths_hash.auto_bind_root(main) or main / "rigcheck-dist")
        assert r3.assets_root.name == "rigcheck-assets"


def test_roots_env_flows_into_legacy_asset_dist_helpers():
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        main = base / "main"
        assets = main / "rigcheck-assets" / "角色" / "服"
        dist = main / "rigcheck-dist"
        assets.mkdir(parents=True)
        dist.mkdir()
        got = assets / "a.fbx"
        got.write_text("x", encoding="utf-8")
        clean = {"RIGCHECK_BINDING": "", "RIGCHECK_DIST": "", "RIGCHECK_ASSETS": "",
                 "RIGCHECK_TOOL_ROOT": ""}
        env = {**clean, "RIGCHECK_MAIN_ROOT": str(main)}
        with mock.patch.dict(os.environ, env, clear=False):
            assert paths_hash.asset_path("角色/服/a.fbx") == got
            assert paths_hash.dist_path("x.blend") == dist / "x.blend"


def test_roots_is_pure_snapshot_not_env_proxy():
    """直接构造 Roots 不读环境变量；get_roots 把 env 解析进字段后也不再随 env 变。"""
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        main, tool, reports = base / "main", base / "tool", base / "tool" / "reports"
        main.mkdir()
        tool.mkdir()
        reports.mkdir()
        assets = main / "rigcheck-assets"
        dist = main / "rigcheck-dist"
        assets.mkdir()
        dist.mkdir()
        other = base / "other"
        other.mkdir()
        dirty = {
            "RIGCHECK_BINDING": str(other), "RIGCHECK_DIST": str(other),
            "RIGCHECK_ASSETS": str(other), "RIGCHECK_ASSET_ROOT": str(other),
            "RIGCHECK_TOOL_ROOT": str(other), "RIGCHECK_MAIN_ROOT": str(other),
            "RIGCHECK_REPORTS_ROOT": str(other),
        }
        with mock.patch.dict(os.environ, dirty, clear=False):
            r = paths_hash.Roots(tool, main, reports)
            assert (r.tool_root, r.main_root, r.reports_root) == (tool, main, reports), r
            assert (r.dist_root, r.assets_root) == (dist, assets), (r.dist_root, r.assets_root)
            g = paths_hash.get_roots(tool_root=tool, main_root=main, reports_root=reports,
                                     dist_root=dist, assets_root=assets)
            assert (g.dist_root, g.assets_root) == (dist, assets), (g.dist_root, g.assets_root)
            os.environ["RIGCHECK_ASSETS"] = str(base / "later")
            os.environ["RIGCHECK_DIST"] = str(base / "later")
            assert (g.dist_root, g.assets_root) == (dist, assets), "快照不应随 env 变化"


def test_roots_env_dist_assets_captured_and_asset_alias_unified():
    """env 成品/资源根在 get_roots 时固化；RIGCHECK_ASSET_ROOT 与 RIGCHECK_ASSETS 同一别名。"""
    import paths_hash
    import rigcheck_util
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        main = base / "main"
        main.mkdir()
        dist = base / "custom-dist"
        legacy = base / "legacy-assets"
        new = base / "new-assets"
        for d in (dist, legacy, new):
            d.mkdir()
        clean = {
            "RIGCHECK_BINDING": "", "RIGCHECK_DIST": "", "RIGCHECK_ASSETS": "",
            "RIGCHECK_ASSET_ROOT": "", "RIGCHECK_TOOL_ROOT": "",
            "RIGCHECK_MAIN_ROOT": "", "RIGCHECK_REPORTS_ROOT": "",
        }
        with mock.patch.dict(os.environ, {**clean, "RIGCHECK_DIST": str(dist),
                                         "RIGCHECK_ASSET_ROOT": str(legacy)}, clear=False):
            r = paths_hash.get_roots(main_root=main)
            assert r.dist_root == dist, r.dist_root
            assert r.assets_root == legacy, r.assets_root
            assert rigcheck_util.default_asset_root(main) == legacy
            got = legacy / "角色" / "服" / "a.fbx"
            got.parent.mkdir(parents=True)
            got.write_text("x", encoding="utf-8")
            assert paths_hash.asset_path("角色/服/a.fbx", root=main) == got
        with mock.patch.dict(os.environ, {**clean, "RIGCHECK_ASSETS": str(new),
                                         "RIGCHECK_ASSET_ROOT": str(legacy)}, clear=False):
            r2 = paths_hash.get_roots(main_root=main)
            assert r2.assets_root == new, "RIGCHECK_ASSETS 应优先于旧别名"
            assert rigcheck_util.default_asset_root(main) == new


def test_is_tree_root_classifies_main_assets_dist_and_leaf():
    """树根识别收口：主仓/工具仓/不变量层/成品区为树根，普通资产目录不是。"""
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        main = base / "main"
        tool = main / "_rigcheck"
        tool.mkdir(parents=True)
        (tool / "paths_hash.py").write_text("", encoding="utf-8")
        (tool / "architecture.json").write_text("", encoding="utf-8")
        leaf = main / "rigcheck-assets" / "角色"
        leaf.mkdir(parents=True)
        assert paths_hash.is_tree_root(main)
        assert paths_hash.is_tree_root(tool)
        assert not paths_hash.is_tree_root(leaf)
        assets = base / "assets"
        assets.mkdir()
        (assets / paths_hash.INVAR_MARK).write_text("", encoding="utf-8")
        assert paths_hash.is_tree_root(assets)
        dist = base / "dist"
        dist.mkdir()
        (dist / paths_hash.DIST_MARK).write_text("", encoding="utf-8")
        assert paths_hash.is_tree_root(dist)
        wt = base / "wt"
        (wt / "main" / "docs").mkdir(parents=True)
        wtool = wt / "rigcheck"
        wtool.mkdir()
        (wtool / "paths_hash.py").write_text("", encoding="utf-8")
        (wtool / "architecture.json").write_text("", encoding="utf-8")
        assert paths_hash.is_tree_root(wt / "main")
        assert paths_hash.is_tree_root(wtool)
        assert not paths_hash.is_tree_root(wt)


def test_report_candidates_dedup_and_target_pick_fallback():
    """reports 候选走 Roots；工具仓 reports 优先，单仓 root/reports 兜底且去重。"""
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        main = base / "main"
        tool = main / "_rigcheck"
        rep = tool / "reports"
        rep.mkdir(parents=True)
        (tool / "paths_hash.py").write_text("", encoding="utf-8")
        (tool / "architecture.json").write_text("", encoding="utf-8")
        status = rep / "status.json"
        status.write_text("{}", encoding="utf-8")
        roots = paths_hash.get_roots(root=main)
        cands = roots.report_candidates("status.json", fallback_root=main)
        assert cands[0] == status, cands
        assert len(cands) == len({str(p) for p in cands}), cands
        single = base / "single"
        (single / "reports").mkdir(parents=True)
        single_status = single / "reports" / "status.json"
        single_status.write_text("{}", encoding="utf-8")
        from tools.part import target_pick
        assert target_pick._has_status(single)
        assert target_pick._status_path(single) == single_status


def test_main_repo_root_finds_unique_sibling_checkout_in_hub():
    """独立 worktree 位于枢纽目录：唯一带主仓标记的兄弟检出应被识别，多候选不猜。"""
    import paths_hash
    with tempfile.TemporaryDirectory() as td:
        hub = Path(td) / "hub"
        main = hub / "AI-3d-model-library"
        (main / "docs").mkdir(parents=True)
        (main / "AGENTS.md").write_text("", encoding="utf-8")
        (main / "_rigcheck").mkdir()
        tool = hub / "_wt_demo"
        tool.mkdir(parents=True)
        (tool / "paths_hash.py").write_text("", encoding="utf-8")
        (tool / "architecture.json").write_text("", encoding="utf-8")
        assert paths_hash.main_repo_root(tool) == main
        other = hub / "second-main"
        (other / "docs").mkdir(parents=True)
        (other / "AGENTS.md").write_text("", encoding="utf-8")
        (other / "_rigcheck").mkdir()
        assert paths_hash.main_repo_root(tool) == hub


def test_experiment_output_only_redirects_recognized_roots():
    from paths import experiment_output_path
    with tempfile.TemporaryDirectory() as td:
        hub = Path(td)
        main = hub / "main"
        tool = main / "_rigcheck"
        tool.mkdir(parents=True)
        (main / "docs").mkdir()
        (main / "AGENTS.md").touch()
        temp = hub / "probe"
        temp.mkdir()
        standalone = hub / "standalone"
        standalone.mkdir()
        for name in ("audit_demo.json", "props_demo.json"):
            expected = tool / ".work" / "skirt-audit" / name
            for cwd in (tool, main):
                assert experiment_output_path(name, "skirt-audit", tool_root=tool, cwd=cwd) == expected
            assert experiment_output_path(name, "skirt-audit", tool_root=tool, cwd=temp) == Path(name)
            assert experiment_output_path(name, "skirt-audit", tool_root=standalone, cwd=hub) == Path(name)


if __name__ == "__main__":
    bad = 0
    tests = (test_dist_path_layout_and_env, test_asset_path_finds_and_falls_back,
             test_repo_rel_keeps_symlinked_reports_lexical,
             test_repo_rel_and_resolve_use_logical_prefix_in_worktree_layouts,
             test_roots_env_overrides_and_fail_fast,
             test_roots_explicit_args_outrank_env_and_methods_are_self_contained,
             test_roots_env_flows_into_legacy_asset_dist_helpers,
             test_roots_is_pure_snapshot_not_env_proxy,
             test_roots_env_dist_assets_captured_and_asset_alias_unified,
             test_is_tree_root_classifies_main_assets_dist_and_leaf,
             test_report_candidates_dedup_and_target_pick_fallback,
             test_main_repo_root_finds_unique_sibling_checkout_in_hub,
             test_experiment_output_only_redirects_recognized_roots)
    for fn in tests:
        try:
            fn()
            print("  OK " + fn.__name__)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (fn.__name__, type(e).__name__, e))
            bad += 1
    print("paths_hash 资产路径 %d 项%s" % (len(tests), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)