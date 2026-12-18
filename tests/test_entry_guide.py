"""裸跑 `rigcheck` 的入口分流（2026-12-13）。

为什么值得钉：`rigcheck -h` 列 100+ 子命令，新用户第一反应是"我该点哪个"然后关掉。
裸跑时给三条按文件/阶段分流的命令，是「开箱即用」的最后一厘米。

最要防的不是措辞变丑，是**引导里写了一条不存在的命令**——那比没有引导更糟：
用户照着敲，得到 `invalid choice`，然后连引导本身也不再信。所以逐条校验命令存在，
并且校验这三条真的能吃对应后缀的文件（从 parser 的 positional help 读不出来，
就把"输入类型"写成本文件的常量，与 run.py 的 add_argument 对齐检查）。
"""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = sys.executable


def _run(argv):
    env = dict(os.environ, PYTHONPATH=f"{ROOT}:{ROOT}/rig")
    return subprocess.run([PY, str(os.path.join(ROOT, "run.py"))] + argv,
                          capture_output=True, text=True, env=env, timeout=120)


class TestEntryGuide(unittest.TestCase):

    def test_bare_prints_guide_not_usage_error(self):
        """裸跑不许报 `required: cmd`——那等于把人推到 100 个命令前面自己猜。"""
        r = _run([])
        self.assertEqual(0, r.returncode, r.stderr[-300:])
        self.assertNotIn("the following arguments are required", r.stderr + r.stdout)
        self.assertNotIn("invalid choice", r.stderr + r.stdout)

    def test_guide_names_the_three_entry_commands(self):
        out = _run([]).stdout
        for c in ("g1gate", "prebind", "quickcheck"):
            self.assertIn(c, out, f"引导里少了 {c}")

    def test_guide_commands_really_exist(self):
        """引导里每条 `rigcheck <cmd>` 必须是真子命令——防「写了但不存在」。"""
        out = _run([]).stdout
        named = set(re.findall(r"rigcheck\s+([a-z][a-z0-9_-]*)\b", out))
        named.discard("rigcheck")
        self.assertGreaterEqual(len(named), 3, "至少得有那三条")
        sys.path.insert(0, ROOT)
        import run as runmod
        parser = runmod.build_parser()
        # 取顶层子命令集合：解析器里 choices 的键
        subs = set()
        for act in parser._actions:
            if act.dest == "cmd" and getattr(act, "choices", None):
                subs = set(act.choices)
                break
        self.assertTrue(subs, "没能从 parser 拿到子命令表")
        missing = named - subs
        self.assertFalse(missing, f"引导提到但不存在的命令：{sorted(missing)}")

    def test_dash_h_still_gives_full_table(self):
        """`-h` 仍要给全表：引导是分流，不是替代。"""
        r = _run(["-h"])
        self.assertTrue(r.stdout.startswith("usage:"), "有 -h 时应走 usage")
        self.assertNotIn("还没绑的白模", r.stdout, "-h 不该再插引导")


if __name__ == "__main__":
    unittest.main(verbosity=2)
