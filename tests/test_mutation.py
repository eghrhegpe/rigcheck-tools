#!/usr/bin/env python3
"""tools/geometry/mutation.py 的自证：守卫自己也会撒谎，所以它必须被守卫。

要证明的四件事（对应 D-1 到 D-4）：
  D-1 目标不存在 → 必须报「反证写错了」，不能静默跳过
  D-2 目标出现多次 → 必须报（无法归因到某一处）
  D-3 正常注入：sha 变、回调期间文件确为注入态、退出后 sha 复原
  D-4 回调里抛异常 / 回调里又改了文件 → 仍必须恢复干净（不留残留）
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.geometry import mutation as M  # noqa: E402
from paths_hash import text_digest  # noqa: E402


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.f = self.tmp / "target.py"
        self.orig = "def f(x):\n    return max(x, 1)\n"
        self.f.write_text(self.orig, encoding="utf-8")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_D1_missing_target_raises(self):
        with self.assertRaises(M.MutationError) as cm:
            with M.inject(self.f, "min(x, 1)", "max(x, 1)"):
                pass
        self.assertIn("不存在", str(cm.exception))
        self.assertEqual(self.orig, self.f.read_text(encoding="utf-8"), "报错时文件不能被改")

    def test_D2_ambiguous_target_raises(self):
        self.f.write_text("a = max(1)\nb = max(2)\n", encoding="utf-8")
        with self.assertRaises(M.MutationError) as cm:
            with M.inject(self.f, "max(", "min("):
                pass
        self.assertIn("出现", str(cm.exception))
        self.assertIn("2 次", str(cm.exception))

    def test_D3_inject_then_restore(self):
        seen = {}
        with M.inject(self.f, "max(", "min(") as m:
            seen["during"] = self.f.read_text(encoding="utf-8")
            seen["sha_in"] = m.injected_sha
            m.assert_injected()
        self.assertIn("min(", seen["during"], "回调期间文件必须是注入态")
        self.assertNotEqual(text_digest(self.orig), seen["sha_in"])
        self.assertEqual(self.orig, self.f.read_text(encoding="utf-8"), "退出后必须复原")
        m.assert_restored()

    def test_D4_exception_still_restores(self):
        with self.assertRaises(RuntimeError):
            with M.inject(self.f, "max(", "min("):
                raise RuntimeError("回调炸了")
        self.assertEqual(self.orig, self.f.read_text(encoding="utf-8"), "异常路径也必须恢复")

    def test_D4b_callback_modified_file_still_restored(self):
        """回调里把文件改成第三种内容：退出时也必须回到注入前，而不是回到注入态。"""
        with M.inject(self.f, "max(", "min("):
            self.f.write_text("totally different\n", encoding="utf-8")
        self.assertEqual(self.orig, self.f.read_text(encoding="utf-8"))

    def test_D5_verify_reports_ineffective_mutation(self):
        """注入生效但测试没红 → 必须判定「反证无效」，而不是「通过」。"""
        m, ok, detail = M.verify(self.f, "max(", "min(", lambda: 0)   # 永远返回 0 = 测试全绿
        self.assertFalse(ok)
        self.assertIn("反证无效", detail)
        self.assertEqual(self.orig, self.f.read_text(encoding="utf-8"))

    def test_D6_verify_accepts_real_failure(self):
        m, ok, detail = M.verify(self.f, "max(", "min(", lambda: 1)
        self.assertTrue(ok)
        self.assertEqual(self.orig, self.f.read_text(encoding="utf-8"))

    def test_D7_equivalent_replacement_raises(self):
        with self.assertRaises(M.MutationError):
            with M.inject(self.f, "max(", "max("):
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
