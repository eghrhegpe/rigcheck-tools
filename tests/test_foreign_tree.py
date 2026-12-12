"""test_foreign_tree.py — 判据跑在「别人的仓」上时，只许说「不适用」，不许装绿或崩（2026-12-12）。

起因：拿真参考仓 `hello-3dneko`（168 个 .py 全在子目录、入口 `run_pipeline.py`、
没有 reports/status.json 与 docs/016）跑我们 20 条判据，实测：

    tools-registry  EXC FileNotFoundError（rc=2「没判」，读起来像违规）
    scripts-increment  dropped 一大堆（拿我们的冻结名单去剪别人的树）
    index-coverage  error 找不到 docs/016
    render-common   「render_common.py 缺失」——对方从没这个文件
    其余 16 条        空结果，看起来全绿，而它们一个文件都没看

「绿」的两种来源必须分开：**判过且通过** vs **没判**。所以本组钉四件事：
  1. 无 run.py 的树 → tools-registry / entry-conv 返回 skipped，不抛异常；
  2. 基线类规则在缺本仓标记（status.json / docs/016 / render_common.py）时 skipped；
  3. 失明可数：`scan_stats()` 报根级/全树两个数，子目录不在默认范围要说出来；
  4. 真要递归时 `TOOLLINT_SCOPE=all` 能生效（否则 490 个子目录文件永远隐形）。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402


def _foreign_tree(root: Path) -> Path:
    """最小复刻参考仓形状：入口 run_pipeline.py、代码全在子目录、无本仓标记。"""
    (root / "pipeline").mkdir(parents=True)
    (root / "blender_scripts").mkdir()
    (root / "docs").mkdir()
    (root / "run_pipeline.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "pipeline" / "uv_bake.py").write_text(
        "import bpy\n\ndef f(seq, cand):\n    print(never_bound_here)\n    return seq[0] or cand[0]\n", encoding="utf-8")
    (root / "blender_scripts" / "face_rig.py").write_text(
        "def g(d, k, x):\n    return d.get(k, {}).get(x)\n", encoding="utf-8")
    return root


class ForeignTree(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ref = _foreign_tree(Path(self.td.name))
        os.environ.pop("TOOLLINT_SCOPE", None)

    def tearDown(self):
        os.environ.pop("TOOLLINT_SCOPE", None)
        self.td.cleanup()

    def test_tools_registry_skips_without_run_py(self):
        r = toollint.check_tools_registry(self.ref, self.ref)
        self.assertTrue(r.get("skipped"), f"无 run.py 应 skipped，实得 {r}")
        self.assertFalse(r.get("error"))

    def test_entry_convention_skips_without_run_py(self):
        r = toollint.check_entry_convention(self.ref)
        self.assertTrue(r.get("skipped"), f"无 run.py 应 skipped，实得 {r}")

    def test_index_coverage_skips_without_016(self):
        r = toollint.check_index_coverage(self.ref, self.ref)
        self.assertTrue(r.get("skipped"), f"无 docs/016 应 skipped，实得 {r}")

    def test_scripts_increment_skips_on_foreign_tree(self):
        r = toollint.check_scripts_increment(self.ref, self.ref)
        self.assertTrue(r.get("skipped"), f"外来树不该拿我们的冻结名单剪它，实得 {r}")

    def test_render_common_missing_is_skip_only_for_foreign_trees(self):
        r = toollint.check_render_common_mirror(self.ref)
        self.assertTrue(r.get("skipped"), f"外来树缺 render_common 应 skipped，实得 {r}")
        # 本仓（有 run.py + 847 根级脚本）缺 render_common.py 仍是红：反向钉住
        own = toollint.check_render_common_mirror(HERE)
        self.assertFalse(bool(getattr(own, "get", None) and own.get("skipped")),
                         "本仓缺 render_common.py 不许被 skipped 洗白")

    def test_scan_stats_counts_root_and_all(self):
        st = toollint.scan_stats(self.ref)
        self.assertEqual(st["root"], 1, f"根级只有 run_pipeline.py，实得 {st}")
        self.assertEqual(st["all"], 3, f"全树 3 个 .py，实得 {st}")
        self.assertEqual(st["hidden"], 2, f"子目录 2 个在默认视野外，实得 {st}")

    def test_scope_env_makes_static_rules_see_subdirs(self):
        self.assertEqual(toollint.check_unbound_names(self.ref), [], "默认根级口径不该看到子目录")
        os.environ["TOOLLINT_SCOPE"] = "all"
        hits = toollint.check_unbound_names(self.ref)
        self.assertTrue(hits, "TOOLLINT_SCOPE=all 时必须能看见子目录里未绑定的名字")

    def test_unbound_hit_reports_relative_path(self):
        """递归口径下同名文件会互相冒名：命中必须带目录，否则改不动。"""
        (self.ref / "pipeline" / "same.py").write_text("print(nope_name)\n", encoding="utf-8")
        (self.ref / "blender_scripts" / "same.py").write_text("print(nope_name)\n", encoding="utf-8")
        os.environ["TOOLLINT_SCOPE"] = "all"
        got = {h[0] for h in toollint.check_unbound_names(self.ref)}
        self.assertIn("pipeline/same.py", got)
        self.assertIn("blender_scripts/same.py", got)


if __name__ == "__main__":
    unittest.main()
