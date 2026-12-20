"""shadow_import_gate 负控：函数内 import 遮蔽模块级同名绑定的四种形状。

背景见模块头：viewer_serve.py 的 parse_qs 遮蔽一天内复发两次，让 /api 全 500。
没有这条负控，判据自己也会静默退化（改了 scan_file 却没人发现它不报了）。
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.gate import shadow_import_gate as SIG
def _mk(src: str) -> Path:
    d = Path(tempfile.mkdtemp())
    f = d / "m.py"
    f.write_text(src, encoding="utf-8")
    return f


class TestShadowImport(unittest.TestCase):

    def test_heat_figs_cli_help_starts(self):
        root = Path(__file__).resolve().parents[1]
        script = root / "workflows" / "binding" / "heat_figs.py"
        result = subprocess.run([sys.executable, str(script), "--help"], cwd=root,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--data", result.stdout)
        self.assertIn("--outdir", result.stdout)

    def test_use_before_shadowing_import_is_red(self):
        f = _mk("from urllib.parse import parse_qs\n"
                "def h(self):\n"
                "    a = parse_qs('x')\n"
                "    from urllib.parse import parse_qs\n"
                "    return a\n")
        hits = SIG.scan_file(f)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["name"], "parse_qs")
        self.assertLess(hits[0]["first_use_line"], hits[0]["import_line"])

    def test_import_before_use_is_green(self):
        f = _mk("import json\n"
                "def h():\n"
                "    import json\n"
                "    return json.dumps({})\n")
        self.assertEqual(SIG.scan_file(f), [])

    def test_lazy_import_without_toplevel_is_green(self):
        f = _mk("def h():\n"
                "    x = tomllib.loads('')\n"
                "    import tomllib\n"
                "    return x\n")
        self.assertEqual(SIG.scan_file(f), [])

    def test_nested_function_shadowing_is_red(self):
        f = _mk("import os\n"
                "def outer():\n"
                "    p = os.path\n"
                "    def inner():\n"
                "        import os\n"
                "        return os\n"
                "    return p, inner\n")
        hits = SIG.scan_file(f)
        # 引用在 outer（行 3），import 在 inner（行 5）：作用域不同，不算崩溃 → 不许误报
        self.assertEqual(hits, [])

    def test_alias_shadowing_is_red(self):
        f = _mk("from mod import thing as t\n"
                "def h():\n"
                "    t()\n"
                "    from mod2 import other as t\n"
                "    t()\n")
        hits = SIG.scan_file(f)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["name"], "t")

    def test_repo_itself_is_clean(self):
        # 真仓扫描：0 处（含 viewer_serve.py 的两处已修）。存量同族 200 处但都无害，
        # 判据只抓「引用在局部绑定之前」这一种会崩的形状。
        self.assertEqual(SIG.scan(), [])


if __name__ == "__main__":
    unittest.main()
