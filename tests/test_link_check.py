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

from tools.gate import link_check  # noqa: E402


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


class ArchRefs(unittest.TestCase):
    """第三条判据：`_rigcheck/<名>.py` 形态（从仓库根拼）。

    前两条判据只认 `HERE / "x.py"` 与裸字面量，test_gate_regression 里 4 处
    `os.path.join(ROOT, "_rigcheck/bind_flow.py")` 因此一直没被报。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = self.tmp.name
        _make(self.t, "part/part_sheet.py", "print('sheet')\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_root_prefixed_break_is_reported(self):
        _make(self.t, "caller.py", '''\
            import os, subprocess, sys
            subprocess.run([sys.executable, os.path.join(ROOT, "_rigcheck/part_sheet.py")])
            ''')
        rows = link_check.arch_refs(self.t)
        self.assertEqual([(r["name"], r["kind"]) for r in rows], [("part_sheet.py", "arch")], rows)

    def test_fixture_name_is_not_reported(self):
        """哪里都不存在的名字 = 夹具假名（foo.py / gone.py），不报。"""
        _make(self.t, "caller2.py", 'P = "_rigcheck/no_such_probe.py"\n')
        self.assertEqual(link_check.arch_refs(self.t), [])

    def test_comment_and_docstring_are_not_reported(self):
        """注释不是 AST 节点；模块 docstring 单独排除。"""
        _make(self.t, "caller3.py", '''\
            """见 _rigcheck/part_sheet.py"""
            # 也见 _rigcheck/part_sheet.py
            X = 1
            ''')
        self.assertEqual(link_check.arch_refs(self.t), [])


class SameDirJoin(unittest.TestCase):
    """同目录拼接断链：赋值行和执行点隔多远都要报（bind_flow 实测隔 12 行）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = self.tmp.name
        _make(self.t, "part/part_sheet.py", "print('sheet')\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_cross_family_same_dir_join_is_reported(self):
        _make(self.t, "bind/bind_flow.py", '''\
            import os, subprocess, sys
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "part_sheet.py")
            x = 1
            x = 2
            subprocess.run([sys.executable, script])
            ''')
        rows = link_check.same_dir_joins(self.t)
        self.assertEqual([(r["name"], r["kind"]) for r in rows],
                         [("part_sheet.py", "same_dir")], rows)
        self.assertEqual(rows[0]["moved_to"], "part/part_sheet.py")

    def test_same_dir_existing_file_is_not_reported(self):
        _make(self.t, "part/part_join.py", '''\
            import os
            a = os.path.join(os.path.dirname(os.path.abspath(__file__)), "part_sheet.py")
            ''')
        self.assertEqual(link_check.same_dir_joins(self.t), [])

    def test_subdir_join_is_not_reported(self):
        """带子目录的写法（HERE / "anim" / "x.py"）不是同目录拼接。"""
        _make(self.t, "foot_roll_probe.py", '''\
            import os
            a = os.path.join(os.path.dirname(os.path.abspath(__file__)), "anim", "part_sheet.py")
            ''')
        self.assertEqual(link_check.same_dir_joins(self.t), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
