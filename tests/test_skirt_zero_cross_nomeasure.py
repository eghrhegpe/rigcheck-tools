"""test_skirt_zero_cross_nomeasure.py — gate 模式在「一个对象都没量到」时必须 NO_MEASURE / rc=4。

2026-12-13 实测到的漏洞：`--objs` 里的对象名对不上 → 每个都 SKIP + continue →
`overall` 停在初值 "PASSED" → 打印 `RESULT|PASSED` → gate 模式 rc=0。
等于门禁对一个「什么都没测」的场景放行。

复现与验证都用莲-常服 v20（该文件只有 tripo_part_0，没有 tripo_part_7/4）：
  a) --objs tripo_part_7,tripo_part_4 → 全 SKIP → 期望 rc=4 + NO_MEASURE + tested=0
     （`--objs` 默认已改为 auto：按 SKIRT-* 顶点组选，v20 会选中 tripo_part_0，
     所以测「全对不上」要显式给不存在的名单）
  b) --objs tripo_part_0 → tested=1 → 期望 rc=0（守卫不能误伤正常对象）
"""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
ZC = HERE / "skirt" / "skirt_zero_cross.py"
V20 = (
    ROOT
    / "rigcheck-dist/永不枯萎的世界与终焉之花-莲/常服/绑定工作区（tripo3d-p2）/莲-常服-绑定基线v20.blend"
)


class ZeroCrossNoMeasure(unittest.TestCase):
    def _run(self, extra):
        exe = try_find()
        if not exe:
            self.skipTest("blender not found")
        if not V20.exists():
            self.skipTest("v20 asset missing: %s" % V20)
        return subprocess.run(
            [exe, "-b", str(V20), "--factory-startup", "-P", str(ZC), "--", "t", "--status", "gate"]
            + extra,
            capture_output=True, text=True, timeout=420,
        )

    def test_all_skip_is_no_measure_and_rc4(self):
        r = self._run(["--objs", "tripo_part_7,tripo_part_4"])
        self.assertEqual(r.returncode, 4, r.stdout[-1200:] + r.stderr[-1200:])
        self.assertIn("NO_MEASURE", r.stdout)
        self.assertIn("tested=0", r.stdout)
        self.assertNotIn("RESULT|PASSED", r.stdout)

    def test_one_real_object_still_passes(self):
        r = self._run(["--objs", "tripo_part_0"])
        self.assertEqual(r.returncode, 0, r.stdout[-1200:] + r.stderr[-1200:])
        self.assertIn("tested=1", r.stdout)
        self.assertNotIn("NO_MEASURE", r.stdout)


if __name__ == "__main__":
    unittest.main()
