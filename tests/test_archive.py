# -*- coding: utf-8 -*-
"""test_archive.py — 退役候选的六条判定（纯 stdlib，只读盘）

为什么要有：加了第 ⑥ 条之后 `--list` 变成 0 个候选。**0 候选本身可能是假绿**——
如果 `_docs_ops()` 因为 bug 恒返回非空，所有件都会被判「文档在教」，清单永久为空，
和「真的没有可退件」在输出上完全一样（R19-F4 的老账：恒真的判定比没有判定更坏）。
所以这里钉两件事：① 判定挑得出来（geodesic_bind 必须命中）；② 判定不是恒真（假 stem 必须空）。

跑法：`python3 _rigcheck/test_archive.py`（或 `run.py selftest`）
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.registry import archive  # noqa: E402


class ArchivePlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cand = archive.plan()   # 扫全库，一次算完（3 次调用曾要 18s）
    def test_docs_ops_is_not_always_true(self):
        """不存在的 stem 不许命中——否则 plan() 恒空。"""
        self.assertEqual(archive._docs_ops("totally_fake_stem_xyz"), [])

    def test_live_instruction_preserves_script_but_archive_does_not(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(archive, "ROOT", Path(tmp)):
            docs = Path(tmp) / "docs"
            frozen = docs / "_archive"
            frozen.mkdir(parents=True)
            live = docs / "774-fixture.md"
            live.write_text("Run `python geo_fixture.py` to check the binding.", encoding="utf-8")
            try:
                archive._docs_ops.cache_clear()
                archive._docs_index.cache_clear()
                self.assertEqual(archive._docs_ops("geo_fixture"), ["774"])
                live.rename(frozen / live.name)
                archive._docs_ops.cache_clear()
                archive._docs_index.cache_clear()
                self.assertEqual(archive._docs_ops("geo_fixture"), [])
            finally:
                archive._docs_ops.cache_clear()
                archive._docs_index.cache_clear()

    def test_manual_section_is_kept(self):
        """落在 ≤199 手册段的引用一律保留（001 验收判据里的命令式引用曾差点被归档）。"""
        for stem in ("pmx_roundtrip", "bone_extent"):
            self.assertTrue(archive._docs_ops(stem), f"{stem} 在手册段被引用却判成可退")

    def test_plan_excludes_doc_backed(self):
        cand = self.cand
        for stem in ("geodesic_bind", "bone_extent", "component_audit",
                     "binding_sanity", "fix_weights", "pmx_roundtrip"):
            self.assertNotIn(stem, cand, f"{stem} 仍被文档当操作指令，不该进候选")

    def test_plan_only_has_main_scripts(self):
        """候选硬门槛：必须有 __main__（纯库本来就不该进这个名单）。"""
        for stem in self.cand:
            src = (HERE / f"{stem}.py").read_text(encoding="utf-8", errors="ignore")
            self.assertIn('__name__ == "__main__"', src, f"{stem} 没有 __main__ 却在候选里")

    def test_test_files_never_candidates(self):
        for stem in self.cand:
            self.assertFalse(stem.startswith("test_"), f"{stem} 是测试文件")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
