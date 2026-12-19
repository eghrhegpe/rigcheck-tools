# -*- coding: utf-8 -*-
"""规则 19（test-exit）订正的判据快照（2026-12-09）。

现状快照：改前 `__main__: test_a(); test_b()` 一律被报红，但实测 assert 反掉后
子进程 rc=1（selftest 本就判得出 ✗）——属判据过严。本文件锁两个方向：
1) 直接调 test_* 且函数体内 assert/raise 未被吞 ⇒ 豁免；
2) main() 无退出码 / try 吞掉失败 ⇒ 仍报红。
"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.lint import toollint_rules as R


def _check(src: str):
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "test_sample.py").write_text(src, encoding="utf-8")
        return R.check_test_exit_code(Path(td))


class TestExitRule(unittest.TestCase):
    def test_assert_style_ok(self):
        src = ('def test_a():\n'
               '    assert 1 == 1, "x"\n\n'
               'if __name__ == "__main__":\n'
               '    test_a()\n'
               '    print("1/1 ok")\n')
        self.assertEqual(_check(src), [])

    def test_main_without_exit_still_red(self):
        src = ('def main():\n'
               '    return None\n\n'
               'if __name__ == "__main__":\n'
               '    main()\n')
        self.assertEqual(len(_check(src)), 1)

    def test_explicit_sys_exit_ok(self):
        src = ('import sys\n'
               'def main():\n'
               '    return 0\n\n'
               'if __name__ == "__main__":\n'
               '    sys.exit(main())\n')
        self.assertEqual(_check(src), [])

    def test_main_block_try_is_not_exempt(self):
        src = ('def test_a():\n'
               '    assert 1 == 1\n\n'
               'if __name__ == "__main__":\n'
               '    try:\n'
               '        test_a()\n'
               '    except AssertionError:\n'
               '        pass\n')
        self.assertEqual(len(_check(src)), 1)

    def test_assert_inside_swallowing_try_is_not_exempt(self):
        src = ('def test_a():\n'
               '    try:\n'
               '        assert 0\n'
               '    except AssertionError:\n'
               '        pass\n\n'
               'if __name__ == "__main__":\n'
               '    test_a()\n')
        self.assertEqual(len(_check(src)), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestExitRuleGeneral(unittest.TestCase):
    def test_main_with_assert_is_exempt(self):
        src = ('def main():\n'
               '    assert 1 == 1\n\n'
               "if __name__ == '__main__': main()\n")
        self.assertEqual(_check(src), [])

    def test_globals_loop_is_exempt(self):
        src = ('def test_a():\n'
               '    assert 1 == 1\n\n'
               'if __name__ == "__main__":\n'
               '    fns = [(k, v) for k, v in globals().items() if k.startswith("test_") and callable(v)]\n'
               '    for k, v in fns:\n'
               '        v()\n')
        self.assertEqual(_check(src), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
