"""test_export_assert_blender.py — 真 Blender 跑一次 export_assert 入口。

为什么要有：export_assert 是 blender -P 脚本，普通 py_compile / 导入测试覆盖不到
「脚本顶层按顺序执行」时的 NameError / 导入顺序 / 格式串参数错误。历史上 9f1f855c
把 argv 切到 _argv() 但导入留在文件尾，脚本一启动就死，单测却全绿。
Blender 或夹具不在时 SKIP，不冒充 PASS。
"""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from blender_path import try_find  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "fixtures" / "foot_rigid.blend"
SCRIPT = ROOT / "export_assert.py"


class TestExportAssertBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")
        if not FIXTURE.exists():
            raise unittest.SkipTest("跳过（不算通过）：缺 fixtures/foot_rigid.blend 夹具")

    def test_entrypoint_runs_end_to_end(self):
        cmd = [self.exe, "-b", str(FIXTURE), "-P", str(SCRIPT), "--", "--tier", "pc"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        out = (r.stdout or "") + "\n" + (r.stderr or "")
        self.assertEqual(r.returncode, 0, out[-2000:])
        self.assertNotIn("Traceback (most recent call last)", out)
        for key in ("A0 height", "A1 influence_count", "A4 bone_span", "A5 skeleton_tree", "VERDICT OK"):
            self.assertIn(key, out)


if __name__ == "__main__":
    unittest.main()
