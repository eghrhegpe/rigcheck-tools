# -*- coding: utf-8 -*-
"""规则 19（shim-copies）负控：`.work/` 下的同名副本必须真是垫片（2026-12-13）。

背景：工具脚本被复制进资产区 `.work/` 后各自演化，修一处漏一处。口径是**副本必须是垫片**
（内含 `runpy.run_path` 转发到主件）；直接抄一份实现出来就是要报的东西。
"""
import sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import toollint as TL


class ShimCopies(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        # here 必须指向真工具仓：shared 名单走 registry.script_stems(tracked_only=True)，
        # tempdir 不是 git 仓 → 名单为空，规则会「因为查不到脚本名」而静默放过。
        self.here = HERE
        (self.root / "莲" / ".work").mkdir(parents=True)

    def tearDown(self):
        self.td.cleanup()

    def test_forked_copy_reports(self):
        p = self.root / "莲" / ".work" / "mesh_health.py"
        p.write_text("print('a forked copy')\n", encoding="utf-8")
        hits = TL.check_shim_copies(self.root, self.here)
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("mesh_health.py", hits[0])

    def test_real_shim_is_clean(self):
        (self.root / "莲" / ".work" / "mesh_health.py").write_text(
            "import runpy, sys\nrunpy.run_path('_rigcheck/mesh_health.py', run_name='__main__')\n",
            encoding="utf-8")
        self.assertEqual(TL.check_shim_copies(self.root, self.here), [])

    def test_unrelated_script_in_work_is_out_of_scope(self):
        (self.root / "莲" / ".work" / "adhoc_once.py").write_text("print(1)\n", encoding="utf-8")
        self.assertEqual(TL.check_shim_copies(self.root, self.here), [])


if __name__ == "__main__":
    unittest.main()
