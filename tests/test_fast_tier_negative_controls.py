# -*- coding: utf-8 -*-
"""fast 层 5 条规则的负控（2026-12-13，第五轮）：exit-code / test-exit / dead-fallback /
atomic-tmp / polygon-fan。

为什么挑这 5 条：它们在真树上的读数是「新增 0 / 存量 0」——**从来没报过一次**，
而账上又都写着「负控可造（待补）」。既没证明能报、也没真报过，是双盲。
这 5 条恰好都跑在每次 commit 的 fast 层，失效了也没人看得见（shim-copies 恒绿就是同一形态）。

每个用例集都钉两边：造违规必须报，合法写法不许报（误报一次规则就会被关掉）。
"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class _Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def _w(self, name, src):
        # 分层后脚本在族目录里（如 tools/asset/manifest.py），临时根下要先建目录
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(src, encoding="utf-8")


class ExitCodeContract(_Base):
    """规则 18：run.py 子进程调用的脚本里 `sys.exit("msg")` 的退出码是 1。"""

    def test_string_exit_in_called_script_reports(self):
        # 文件名必须是 run.py 真会子进程调用的脚本（清单来自 rigcheck_tools.TOOLS）
        self._w("tools/asset/manifest.py", "import sys\nif __name__ == '__main__':\n    sys.exit('校验失败')\n")
        hits = T.check_exit_code_contract(self.root)
        self.assertEqual([h[0] for h in hits], ["tools/asset/manifest.py"], hits)

    def test_numeric_exit_is_clean(self):
        self._w("tools/asset/manifest.py", "import sys\nif __name__ == '__main__':\n    sys.exit(2)\n")
        self.assertEqual(T.check_exit_code_contract(self.root), [])

    def test_relative_path_only_filter_works(self):
        self._w("tools/asset/manifest.py", "import sys\nif __name__ == '__main__':\n    sys.exit('校验失败')\n")
        hits = T.check_exit_code_contract(self.root, only=["tools/asset/manifest.py"])
        self.assertEqual([h[0] for h in hits], ["tools/asset/manifest.py"], hits)

    def test_standalone_cli_is_out_of_scope(self):
        # 人直接跑的独立 CLI 不在子进程契约里，不该报
        self._w("some_standalone.py", "import sys\nsys.exit('done')\n")
        self.assertEqual(T.check_exit_code_contract(self.root), [])


class TestExitCode(_Base):
    """规则 19：test_*.py 的 __main__ 必须把失败码传出去。"""

    def test_main_without_exit_reports(self):
        self._w("test_x.py",
                "def run():\n    return 1\n\nif __name__ == '__main__':\n    run()\n")
        hits = T.check_test_exit_code(self.root)
        self.assertEqual([h[0] for h in hits], ["test_x.py"], hits)

    def test_sys_exit_main_is_clean(self):
        self._w("test_x.py",
                "import sys\ndef main():\n    return 1\n\nif __name__ == '__main__':\n    sys.exit(main())\n")
        self.assertEqual(T.check_test_exit_code(self.root), [])

    def test_cases_list_loop_is_clean(self):
        # 2026-12-20：`CASES=[t1,...]; for c in CASES: c()` 失败会抛 assert ⇒ rc≠0。
        self._w("test_x.py",
                "def t_ok():\n    assert True\n\nCASES = [t_ok]\n"
                "if __name__ == '__main__':\n    for c in CASES:\n        c()\n")
        self.assertEqual(T.check_test_exit_code(self.root), [])

    def test_cases_loop_without_assert_still_reports(self):
        self._w("test_x.py",
                "def t_noop():\n    return None\n\nCASES = [t_noop]\n"
                "if __name__ == '__main__':\n    for c in CASES:\n        c()\n")
        self.assertTrue(T.check_test_exit_code(self.root))

    def test_main_calls_t_helpers_with_assert_is_clean(self):
        # 2026-12-20：main() 里逐个调本文件 t_*（uv 4 件实测），t_* 内 assert 失败会抛 ⇒ rc≠0。
        self._w("test_x.py",
                "def t_ok():\n    assert True\n\ndef main():\n    t_ok()\n    print('PASS')\n"
                "if __name__ == '__main__':\n    main()\n")
        self.assertEqual(T.check_test_exit_code(self.root), [])

    def test_main_calls_noop_helpers_still_reports(self):
        self._w("test_x.py",
                "def t_noop():\n    return None\n\ndef main():\n    t_noop()\n"
                "if __name__ == '__main__':\n    main()\n")
        self.assertTrue(T.check_test_exit_code(self.root))

    def test_unittest_main_is_clean(self):
        self._w("test_x.py",
                "import unittest\nif __name__ == '__main__':\n    unittest.main()\n")
        self.assertEqual(T.check_test_exit_code(self.root), [])


class DeadFallback(_Base):
    """规则 20：两种「兜底兜不住」的形态。"""

    def test_index_or_reports(self):
        self._w("a.py", "def f(seamy, cand):\n    return (seamy[0] or cand[0])['file']\n")
        self.assertIn("a.py", [h[0] for h in T.check_dead_fallback(self.root)])

    def test_get_default_dict_then_get_reports(self):
        self._w("b.py", "def f(d):\n    return d.get('k', {}).get('x')\n")
        self.assertIn("b.py", [h[0] for h in T.check_dead_fallback(self.root)])

    def test_single_index_or_is_legit(self):
        # 只有一侧取 [0] 不算死兜底（左空时右半会用上）
        self._w("c.py", "def f(seamy, fallback):\n    return seamy[0] or fallback\n")
        self.assertEqual(T.check_dead_fallback(self.root), [])

    def test_single_get_is_legit(self):
        # 只有一层 .get：默认 {} 只在缺键时生效，没有「再 .get」的空值风险
        self._w("d.py", "def f(d):\n    return d.get('k', {})\n")
        self.assertEqual(T.check_dead_fallback(self.root), [])


class AtomicTmpUnique(_Base):
    """规则 22：原子写的临时名是定值 → 并发互踩。"""

    def test_fixed_tmp_then_replace_reports(self):
        self._w("a.py", "import os\ndef w(p, s):\n    tmp = p + '.tmp'\n    open(tmp, 'w').write(s)\n    os.replace(tmp, p)\n")
        self.assertIn("a.py", [h[0] for h in T.check_atomic_tmp_unique(self.root)])

    def test_pid_suffixed_tmp_is_clean(self):
        self._w("b.py", "import os\ndef w(p, s):\n    tmp = p + '.tmp' + str(os.getpid())\n    open(tmp, 'w').write(s)\n    os.replace(tmp, p)\n")
        self.assertEqual(T.check_atomic_tmp_unique(self.root), [])

    def test_tmp_without_replace_is_out_of_scope(self):
        # 没有 rename 就不是「写临时再改名」这套 idiom
        self._w("c.py", "def w(p):\n    tmp = p + '.tmp'\n    open(tmp, 'w').write('x')\n")
        self.assertEqual(T.check_atomic_tmp_unique(self.root), [])


class PolygonFan(_Base):
    """规则 21：多边形面积按全部顶点对求和（应三角扇）。"""

    def test_all_pairs_with_cross_reports(self):
        self._w("a.py",
                "import numpy as np\n"
                "def area(pts):\n"
                "    s = 0\n"
                "    for i in range(len(pts)):\n"
                "        for j in range(i + 1, len(pts)):\n"
                "            s += np.cross(pts[i], pts[j])\n"
                "    return s\n")
        self.assertIn("a.py", [h[0] for h in T.check_polygon_area_fan(self.root)])

    def test_triangle_fan_with_adjacent_pair_is_clean(self):
        self._w("b.py",
                "import numpy as np\n"
                "def area(pts):\n"
                "    s = 0\n"
                "    for i in range(len(pts)):\n"
                "        for j in range(i + 1, len(pts)):\n"
                "            s += np.cross(pts[i], pts[i + 1])\n"
                "    return s\n")
        self.assertEqual(T.check_polygon_area_fan(self.root), [])

    def test_no_numpy_cross_is_out_of_scope(self):
        self._w("c.py",
                "def area(pts):\n"
                "    s = 0\n"
                "    for i in range(len(pts)):\n"
                "        for j in range(i + 1, len(pts)):\n"
                "            s += 1\n"
                "    return s\n")
        self.assertEqual(T.check_polygon_area_fan(self.root), [])


if __name__ == "__main__":
    unittest.main()
