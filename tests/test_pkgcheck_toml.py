# -*- coding: utf-8 -*-
"""pkgcheck 的 TOML 读取必须在 3.10 上也能跑（2026-12-13）

为什么要有：
    pyproject 声明 requires-python = ">=3.10"，CI 的 pkg job 特意跑 3.10 / 3.12 两头。
    而 pkgcheck 自己 `import tomllib` —— 那是 3.11 才有的标准库。
    实测 CI run 49112336770：3.12 leg 全绿，3.10 leg 的 pkgcheck 直接红（exit 1），
    run 级却显示 completed successfully —— 一条「最低承诺版本上必然红」的假自检。

口径：
    · 3.11+ → tomllib
    · 3.10  → tomli（pyproject 以 marker 依赖装上：tomli>=2 ; python_version < "3.11"）
    · 两者都没有 → 抛一条说清怎么装的话，而不是裸 ModuleNotFoundError
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from core import pkgcheck  # noqa: E402


class TestTomlLoader(unittest.TestCase):
    def test_loader_parses_pyproject(self):
        """本机能拿到解析器，且真能读出 dependencies（不是返回空 dict 糊过去）。"""
        toml = pkgcheck._toml_loader()
        py = toml.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("project", py)
        self.assertIn("dependencies", py["project"])

    def test_requires_python_declares_310(self):
        """前提本身要成立：3.10 是承诺的版本。若哪天降到 3.11，本测该一起删。"""
        toml = pkgcheck._toml_loader()
        py = toml.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("3.10", py["project"]["requires-python"])

    def test_tomli_fallback_when_no_tomllib(self):
        """屏蔽 tomllib 后再取：要么回退到 tomli，要么给一句能照做的报错。"""
        code = (
            "import sys; sys.modules['tomllib'] = None\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from core import pkgcheck\n"
            "try:\n"
            "    m = pkgcheck._toml_loader()\n"
            "    print('LOADER', m.__name__)\n"
            "except ModuleNotFoundError as e:\n"
            "    print('ERR', e)\n"
        )
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        line = out.stdout.strip().splitlines()[-1]
        if line.startswith("LOADER"):
            self.assertEqual(line.split()[-1], "tomli")
        else:
            self.assertIn("tomli", line, "报错没告诉人装 tomli，等于裸 ModuleNotFoundError")
            self.assertIn("3.11", line, "报错没解释为什么 3.11+ 不需要装")

    def test_self_check_still_reads_pyproject(self):
        """回退改动不许把自检改坏：本仓（3.12）仍 7 项全绿。"""
        res = pkgcheck.self_check(ROOT)
        bad = [c for c in res["checks"] if not c["ok"]]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
