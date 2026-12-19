"""test_json_inline_dump.py — `json.dump(x, open(p,"w"))` 应改 atomic 写（2026-12-12）。

形状：122 处 `json.dump(..., open(p, "w"))`——崩溃/断电时留下半截 JSON，
而账仓读数一旦半截，规则 16 会把整份读数判成「解析失败」（我们刚把它改成红）。
仓里已有 `rigcheck_util.write_json(path, obj, atomic=True)`，没有理由再手搓。
存量 122 处按文件计数冻结，只拦增量。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.lint import toollint_rules as T


class JsonInlineDump(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "bad.py").write_text(
            "import json\ndef f(p, o):\n    json.dump(o, open(p, 'w'), ensure_ascii=False)\n",
            encoding="utf-8")
        (self.root / "good.py").write_text(
            "import json\ndef g(p, o):\n    with open(p, 'w') as fh:\n        json.dump(o, fh)\n",
            encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def test_detects_inline_open_as_fp(self):
        hits = T.inline_json_dump(self.root)
        self.assertEqual([h[0] for h in hits], ["bad.py"], hits)

    def test_with_open_is_clean(self):
        self.assertNotIn("good.py", [h[0] for h in T.inline_json_dump(self.root)])

    def test_baseline_only_blocks_increase(self):
        r = T.check_inline_json_dump(self.root, frozen={"bad.py": 1})
        self.assertEqual(r["new"], [])
        (self.root / "bad.py").write_text(
            "import json\ndef f(p, o):\n    json.dump(o, open(p, 'w'))\n    json.dump(o, open(p + '2', 'w'))\n",
            encoding="utf-8")
        r2 = T.check_inline_json_dump(self.root, frozen={"bad.py": 1})
        self.assertEqual(len(r2["new"]), 1)

    def test_shrunk_is_reported(self):
        r = T.check_inline_json_dump(self.root, frozen={"bad.py": 5})
        self.assertIn("bad.py", r["shrunk"])


if __name__ == "__main__":
    unittest.main()
