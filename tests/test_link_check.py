# -*- coding: utf-8 -*-
"""link_check 的判据回归：搬迁断链喷三次假阳，每次都是判据少了一条。

三次误报（真实数据）：
  1. 已走 `registry.find_script` 的点——只认字面量，把"已修"报成"没修"；
  2. `tests/test_toollint_dual_host.py` 里写进夹具字符串的 `pose_canonical.py`；
  3. `part/part_join.py` 用 `join(dirname(__file__), "part_join_audit.py")`——
     调用方自己就在 part/，这个 join 本来就是对的。
"""
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
sys.path[:0] = [str(_ROOT)]

import link_check  # noqa: E402


def _make(tmp, rel, body):
    p = Path(tmp, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return p


class LinkCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        # 一个合格的族目录：目录内脚本都以 `part_` 开头
        _make(t, "part/part_sheet.py", "print('sheet')\n")
        _make(t, "part/part_join.py", '''\
            import os, subprocess, sys
            a = os.path.join(os.path.dirname(os.path.abspath(__file__)), "part_sheet.py")
            subprocess.run([sys.executable, a])
            ''')
        _make(t, "root_tool.py", "print('root')\n")
        self.t = t

    def tearDown(self):
        self.tmp.cleanup()

    def _scan(self):
        return link_check.scan(self.t)

    def test_same_dir_join_is_not_a_link_break(self):
        """调用方在族目录里，join(__file__, 同目录脚本) 是对的。"""
        self.assertEqual(self._scan(), [])

    def test_root_path_break_is_reported(self):
        """根级脚本拼族目录镜像是断链。"""
        _make(self.t, "caller.py", '''\
            import os, subprocess, sys
            subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "part_sheet.py")])
            ''')
        rows = self._scan()
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["name"], "part_sheet.py")
        self.assertEqual(rows[0]["moved_to"], "part/part_sheet.py")

    def test_resolved_call_is_not_reported(self):
        """已经走 find_script 的不报。"""
        _make(self.t, "caller2.py", '''\
            import os, subprocess, sys, registry
            subprocess.run([sys.executable, str(registry.find_script(os.getcwd(), "part_sheet.py"))])
            ''')
        self.assertEqual(self._scan(), [])

    def test_fixture_string_is_not_reported(self):
        """写进测试夹具字符串的路径不算执行点。"""
        _make(self.t, "tests/test_x.py", '''\
            from pathlib import Path
            def test_it():
                Path("f").write_text('import subprocess\\nsubprocess.run(["blender", "-P", "part_sheet.py"])\\n')
            ''')
        self.assertEqual(self._scan(), [])

    def test_init_py_ignored(self):
        _make(self.t, "caller3.py", '''\
            import subprocess, sys
            subprocess.run([sys.executable, "__init__.py"])
            ''')
        self.assertEqual(self._scan(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
