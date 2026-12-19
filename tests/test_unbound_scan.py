# -*- coding: utf-8 -*-
"""unbound_scan 的口径：真 NameError 必抓，future 注解不误伤（2026-12-06）。

背景：toollint/unbound-name 在 mesh_topology.py 报 `Path` 未绑定——该文件有
`from __future__ import annotations`，注解是字符串、永不求值，属假红。
修完必须两边都钉住：真的一处不漏，假的也不能再报。
"""
import os
import tempfile
import unittest

from diagnostics.probes import unbound_scan
def scan(src):
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(src)
        p = f.name
    try:
        return unbound_scan.scan_file(p)
    finally:
        os.unlink(p)


class UnboundTest(unittest.TestCase):
    def test_real_unbound_is_caught(self):
        hits = scan("def f():\n    return fr\n")
        self.assertEqual([h[1] for h in hits], ["fr"])

    def test_future_annotation_not_flagged(self):
        hits = scan("from __future__ import annotations\n\ndef build(p: str | Path):\n    return p\n")
        self.assertEqual(hits, [])

    def test_annotation_without_future_is_flagged(self):
        # 没有 future 导入时注解在 def 时求值 → Path 未绑定就是真 NameError
        hits = scan("def build(p: str | Path):\n    return p\n")
        self.assertEqual([h[1] for h in hits], ["Path"])

    def test_annassign_future_not_flagged(self):
        hits = scan("from __future__ import annotations\n\nclass T:\n    a: Path = None\n")
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
