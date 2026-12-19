"""冻结名单裁剪（D12）的判据：删的是「已不再起作用」的条目，不是任意豁免。

失败模式（2026-12-09 实测）：名单只减不增，写的时候是 328 条，半年后 111 条里只剩 16 条
还在拦东西，其余 95 条豁免的是早已归档的散件。名单越松，红只对名单外生效——
「没红」越来越不代表「没问题」。所以裁剪必须是可执行、可复验的动作，而不是手改。

本测试锁三件事：只删命中值的元素行（注释/其他条目原样保留）、`+=` 增量块同等处理、
与括号同行或跨行的元素不硬删（宁可跳过也不破坏文件结构）。
"""
import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.lint import freeze_prune as fp  # noqa: E402

SAMPLE = '''"""?doc"""
FROZEN = [
    # 这条注释必须活下来
    "a.png",
    "b.png",
]
FROZEN += [
    # 增量块里的注释也要活下来
    "c.png",
    "d.png",
]
'''


class ItemLines(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = self.tmp / "baseline.py"
        self.p.write_text(SAMPLE, encoding="utf-8")

    def test_single_block_and_augassign(self):
        lines, skipped = fp.item_lines(self.p, "FROZEN", {"a.png", "d.png"})
        self.assertEqual(skipped, [])
        self.assertEqual(len(lines), 2)

    def test_prune_keeps_comments_and_other_entries(self):
        res = fp.prune(self.p, "FROZEN", {"a.png", "c.png"}, write=True)
        self.assertEqual(res["removable_lines"], 2)
        self.assertTrue(res["written"])
        src = self.p.read_text(encoding="utf-8")
        self.assertIn("# 这条注释必须活下来", src)
        self.assertIn("# 增量块里的注释也要活下来", src)
        tree = ast.parse(src)                      # 删完仍是合法 Python
        vals = []
        for st in tree.body:
            if isinstance(st, ast.Assign):
                vals += [e.value for e in st.value.elts]
            elif isinstance(st, ast.AugAssign):
                vals += [e.value for e in st.value.elts]
        self.assertEqual(sorted(vals), ["b.png", "d.png"])

    def test_value_not_present_is_noop(self):
        res = fp.prune(self.p, "FROZEN", {"nope.png"}, write=True)
        self.assertEqual(res["removable_lines"], 0)
        self.assertFalse(res["written"])
        self.assertEqual(self.p.read_text(encoding="utf-8"), SAMPLE)

    def test_same_line_as_bracket_is_skipped(self):
        q = self.tmp / "inline.py"
        q.write_text('F = ["x.png", "y.png"]\n', encoding="utf-8")
        lines, skipped = fp.item_lines(q, "F", {"x.png"})
        self.assertEqual(lines, [])
        self.assertEqual(len(skipped), 1)
        res = fp.prune(q, "F", {"x.png"}, write=True)
        self.assertFalse(res["written"])
        self.assertEqual(q.read_text(encoding="utf-8"), 'F = ["x.png", "y.png"]\n')

    def test_frozenset_wrapper(self):
        q = self.tmp / "fs.py"
        q.write_text('F = frozenset(\n[\n    "x.png",\n])\n', encoding="utf-8")
        lines, _ = fp.item_lines(q, "F", {"x.png"})
        self.assertEqual(len(lines), 1)


class Verdict(unittest.TestCase):
    def test_thresholds(self):
        ok = [{"gone_rate": 0.1}, {"gone_rate": 0.2}]
        yellow = [{"gone_rate": 0.2}, {"gone_rate": 0.6}]
        red = [{"gone_rate": 0.1}, {"gone_rate": 0.86}]
        self.assertEqual(fp.verdict_of(ok), "OK")
        self.assertEqual(fp.verdict_of(yellow), "YELLOW")
        self.assertEqual(fp.verdict_of(red), "RED")
        self.assertEqual(fp.verdict_of([]), "OK")


if __name__ == "__main__":
    unittest.main()
