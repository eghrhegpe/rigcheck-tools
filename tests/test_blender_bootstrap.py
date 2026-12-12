"""test_blender_bootstrap.py — 模拟 `blender -P script.py` 的 sys.path，验自举写法。

Blender 跑 `-P script.py` 时，脚本所在目录**不在** sys.path 上（它自己的二进制目录在）。
2026-12-12：另一会话把 104 个脚本批量改成 `from rigcheck_util import write_json`，
其中 25 个 Blender 脚本没自举 → `ModuleNotFoundError`，脚本起不来。
本测试用 `python -c "exec(open(p).read())"` + 另一个 cwd 复现同一条件（此时 sys.path[0] 是 cwd，不是脚本目录）。
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BODY = (
    "print('MOD_OK')\n"
)

BAD = "from companion import ping\nprint(ping())\n"
GOOD = (
    "import os as _os, sys as _sys\n"
    "_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))\n"
    "from companion import ping\n"
    "print(ping())\n"
)


class BlenderBootstrap(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.proj = Path(self.td.name) / "proj"
        self.proj.mkdir()
        (self.proj / "companion.py").write_text("def ping():\n    return 'pong'\n", encoding="utf-8")
        self.other = Path(self.td.name) / "other"
        self.other.mkdir()

    def tearDown(self):
        self.td.cleanup()

    def _run(self, src):
        script = self.proj / "script.py"
        script.write_text(src, encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-c",
             f"g={{'__file__': r'{script}', '__name__': '__main__'}}; "
             f"exec(compile(open(r'{script}').read(), r'{script}', 'exec'), g)"],
            cwd=str(self.other), capture_output=True, text=True,
        )

    def test_without_bootstrap_fails_like_blender(self):
        r = self._run(BAD)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ModuleNotFoundError", r.stderr)

    def test_bootstrap_makes_it_importable(self):
        r = self._run(GOOD)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pong", r.stdout)


if __name__ == "__main__":
    unittest.main()
