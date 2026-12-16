"""toollint/public-layer 的负控（2026-12-13）。

规则 36 上线时在 `rulebench` 里没有负控——「判据写错、永远不命中」也会全绿。
这里造三棵最小树，逐条把三条判据弄红：
  ① 登记件在盘上找不到 → `missing`
  ② docstring 首句过短/为空 → `doc`
  ③ 生产扇入低于登记下界 → `fanin`（只认 test_ 之外的调用者）
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import rigcheck_tools  # noqa: E402
import toollint  # noqa: E402

ROLE = "负控用"


class PublicLayerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, table):
        with mock.patch.object(rigcheck_tools, "PUBLIC_LAYER", table):
            return toollint.check_public_layer(self.root)

    def test_imported_function_is_not_a_same_named_root_script(self):
        (self.root / "app.py").write_text("from core.mesh_io import weld_remap\n", encoding="utf-8")
        (self.root / "weld_remap.py").touch()
        (self.root / "core").mkdir()
        (self.root / "core/mesh_io.py").write_text("def weld_remap(): return 1\n", encoding="utf-8")
        deps = toollint._boot_imports_of(self.root, "app")
        self.assertEqual(deps, {"core/mesh_io"})

    def test_missing_registered_stem_is_flagged(self):
        res = self._run({"ghost_lib": (ROLE, 0)})
        self.assertIn("ghost_lib", res["missing"], res)

    def test_short_docstring_is_flagged(self):
        (self.root / "shortlib.py").write_text('"""短。"""\nX = 1\n', encoding="utf-8")
        res = self._run({"shortlib": (ROLE, 0)})
        self.assertTrue(any(s.startswith("shortlib:") for s in res["doc"]), res)

    def test_fanin_below_floor_is_flagged(self):
        (self.root / "lonely.py").write_text(
            '"""首句够长，用途清楚。"""\nY = 1\n', encoding="utf-8")
        res = self._run({"lonely": (ROLE, 1)})
        self.assertTrue(any(s.startswith("lonely:") for s in res["fanin"]), res)

    def test_healthy_entry_is_clean(self):
        (self.root / "used.py").write_text('"""首句够长，用途清楚。"""\nZ = 1\n', encoding="utf-8")
        (self.root / "app.py").write_text("from used import Z\n\nprint(Z)\n", encoding="utf-8")
        res = self._run({"used": (ROLE, 1)})
        self.assertEqual((res["missing"], res["doc"], res["fanin"]), ([], [], []), res)


if __name__ == "__main__":
    unittest.main()
