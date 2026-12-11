# -*- coding: utf-8 -*-
"""规则 27（同模块同名不同签名）的判据测试（2026-12-11）。

这条判据是从一次真实事故升上来的：`riglib.py` 里 `clear_pose` / `render_still` 各被定义两次，
签名不同，Python 静默保留后一份 —— 46 处调用 TypeError，而 Blender 侧当时退 0，整套"一直绿"。
以前的护栏只写在测试里（`test_riglib_single_def.py`），只保 `riglib` 一个文件；
现在升进 `toollint`，保全部根级脚本。

测试要点：
1. 不同签名 → 必须报；
2. 同签名顺序重定义 → 不报（`hair_bind.find(x)` 那种合法覆盖）；
3. 分支内重定义 → 不报（平台分流/可选依赖是有意的）；
4. def 与 class 撞名 → 报（也是静默覆盖）；
5. 语法错误文件 → `unparsed` 非空，调用方要按 rc=2，不能读成合格。
"""
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
if not (HERE / "toollint.py").is_file():
    HERE = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402


def _scan(files: dict):
    """在临时目录摆文件后跑规则，返回 (hits, unparsed)。"""
    with tempfile.TemporaryDirectory() as td:
        d = pathlib.Path(td)
        for name, body in files.items():
            (d / name).write_text(body, encoding="utf-8")
        return toollint.check_def_drift(d)


class DefDriftTest(unittest.TestCase):
    def test_same_sig_twice_is_fine(self):
        hits, unparsed = _scan({"a.py": "def f(x, y=1):\n    return x\n\n\ndef f(x, y=1):\n    return y\n"})
        self.assertEqual((hits, unparsed), ([], []))

    def test_diff_sig_twice_is_red(self):
        hits, unparsed = _scan({"a.py": "def f(arm, keep_mode=False):\n    pass\n\n\ndef f(arm, flush=None):\n    pass\n"})
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["name"], "f")
        self.assertIn("keep_mode", hits[0]["sig_first"])
        self.assertIn("flush", hits[0]["sig_second"])
        self.assertEqual(unparsed, [])

    def test_branched_def_is_fine(self):
        hits, _ = _scan({"a.py": "import sys\n\nif sys.platform == 'win32':\n    def f(a):\n        pass\nelse:\n    def f(a, b):\n        pass\n"})
        self.assertEqual(hits, [])

    def test_def_then_class_same_name_is_red(self):
        hits, _ = _scan({"a.py": "def Box(a):\n    pass\n\n\nclass Box:\n    pass\n"})
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["name"], "Box")

    def test_syntax_error_is_unparsed_not_pass(self):
        hits, unparsed = _scan({"bad.py": "def f(:\n", "ok.py": "def g(a):\n    pass\n"})
        self.assertEqual(hits, [])
        self.assertEqual(len(unparsed), 1)
        self.assertIn("bad.py", unparsed[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
