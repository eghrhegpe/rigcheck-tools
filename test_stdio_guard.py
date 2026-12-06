# -*- coding: utf-8 -*-
"""toollint 规则 6（stdio-guard）的口径：注释里的 →×✓ 不算「打印」 （2026-12-06）。

背景：test_clav_yoke.py 的注释写「z=0.70 切一刀 → 24.98×」，被判成直跑打印 → 假红。
修法是把判据从「文件里出现该字符」收窄到「print/stdout.write 的实参里出现」。
"""
import tempfile
import unittest
from pathlib import Path

import toollint


def hits_for(src, name="zz_probe.py"):
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / name).write_text(src, encoding="utf-8")
        return toollint.check_stdio_guard(d)


class StdioGuardTest(unittest.TestCase):
    def test_print_of_check_mark_is_caught(self):
        self.assertEqual(hits_for('if __name__ == "__main__":\n    print("✓ ok")\n'), ["zz_probe.py"])

    def test_comment_only_symbol_is_not_a_hit(self):
        src = '# 反例：切一刀 → 24.98×\nif __name__ == "__main__":\n    print("ok")\n'
        self.assertEqual(hits_for(src), [])

    def test_guarded_file_is_not_a_hit(self):
        src = 'if __name__ == "__main__":\n    print("✓")\n    ensure_utf8_stdio()\n'
        self.assertEqual(hits_for(src), [])

    def test_assert_message_symbol_is_not_printed(self):
        src = 'if __name__ == "__main__":\n    assert 1, "→ 失败"\n'
        self.assertEqual(hits_for(src), [])


if __name__ == "__main__":
    unittest.main()
