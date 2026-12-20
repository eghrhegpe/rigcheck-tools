# -*- coding: utf-8 -*-
"""test_toollint_scripts_increment.py — 规则 17 的「增量口径」钉子。

背景（2026-12-11）：钩子里的 `scripts-increment` 原来是**全树口径**——拿
`scripts_root_baseline.FROZEN` 冻结名单比，名单一过期，缺口就按天累积成一条恒红的数
（当天实测 90 个）。单次提交的人既修不动它、也不是它造成的，只能 `SKIP_PRECOMMIT=1`；
闸就此退化成「所有人都学会跳过」。改成 `only=` 之后，钩子只问一句「本次新加的脚本有入口吗」，
存量盘点归全量 toollint / doctor。

这批用例只钉语义，不钉具体数字（数字随仓变）：
  · 全树口径仍能看见过期缺口（否则本规则没意义，也验证不到 only 的差异）；
  · only 口径只回传被点名的 stem，不把别人的缺口算到你头上；
  · only 口径不判「名单缺项」（删文件的人不该被无关缺项连坐）。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import toollint  # noqa: E402


class ScriptsIncrementOnly(unittest.TestCase):
    def test_parenthesized_family_import(self):
        import tempfile
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "caller.py"
            path.write_text("from family.helper import (\n    dispatch,\n)\n", encoding="utf-8")
            cache = Mock()
            cache.facts_get.return_value = None
            self.assertIn("helper", toollint._mentions_of(path, cache))

    def test_full_tree_still_sees_the_gap(self):
        res = toollint.check_scripts_increment(HERE.parent, HERE)
        self.assertEqual(res["error"], "")
        # 2026-12-11：测试件搬进 tests/、根目录清零后，「仓里恰好还有空白件」不再成立
        # （那是数据现状，不是判据）。改成显式注入一个不存在的 stem，验「增量被看见」本身。
        res2 = toollint.check_scripts_increment(HERE.parent, HERE, extra=["zzz_unregistered_probe"])
        self.assertIn("zzz_unregistered_probe", res2["new_unregistered"],
                      "全树口径应能看见名单外的未收编件")

    def test_only_mode_judges_just_the_named_stem(self):
        full = toollint.check_scripts_increment(HERE.parent, HERE, extra=["zzz_unregistered_probe"])
        victim = full["new_unregistered"][0]
        res = toollint.check_scripts_increment(HERE.parent, HERE, extra=[victim], only={victim})
        # 只回这一个，不把其余几十个也算进本次提交
        self.assertEqual(res["new_unregistered"], [victim])
        self.assertEqual(res["judged"], [victim])

    def test_only_mode_clean_stem_is_empty(self):
        # test_*.py 按口径自带入口；用它当「干净件」
        res = toollint.check_scripts_increment(HERE.parent, HERE, only={"test_unbound_hotspots"})
        self.assertEqual(res["new_unregistered"], [])
        self.assertEqual(res["judged"], ["test_unbound_hotspots"])

    def test_ci_discovered_nested_test_has_an_entry(self):
        paths = {"tests/test_added_uv", "tests/ordinary_tool", "tools/test_not_ci_discovered"}
        result = toollint.check_scripts_increment(HERE.parent, HERE, extra=list(paths), only=paths)
        self.assertEqual(result["error"], "")
        self.assertEqual(result["new_unregistered"],
                         ["tests/ordinary_tool", "tools/test_not_ci_discovered"])

    def test_nested_registered_tool_relative_path_has_entry(self):
        # pre-commit 传的是相对路径 stem（tools/uv/uv_migration_pipeline），TOOLS 台账按 basename 收编；
        # has_entry 不归一化会把已登记的子目录新工具误判为「未收编」。
        rel = "tools/uv/uv_area_budget"
        res = toollint.check_scripts_increment(HERE.parent, HERE, extra=[rel], only={rel})
        self.assertEqual(res["new_unregistered"], [], res)

    def test_only_mode_does_not_judge_dropped(self):
        res = toollint.check_scripts_increment(HERE.parent, HERE, only={"toollint"})
        self.assertEqual(res["dropped"], [], "增量形态不判名单缺项，否则删文件的人被连坐")

    def test_fast_mode_passes_only(self):
        """钩子那条路必须走 only=（否则本文件的语义在提交时根本不生效）。"""
        src = (HERE / "toollint.py").read_text(encoding="utf-8")
        self.assertIn("only=set(nf_stems)", src)

    def test_new_script_paths_excludes_library_modules(self):
        """core/ 是 architecture.json 声明的纯库，不应进入 scripts-increment 判定。"""
        paths = {"core/uv_atlas_io.py", "core/uv_terms.py",
                 "tools/uv/uv_area_budget.py", "tests/test_uv_legalize.py"}
        got = toollint._new_script_paths(HERE, paths)
        self.assertEqual(got, ["tests/test_uv_legalize.py", "tools/uv/uv_area_budget.py"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
