"""test_rules_hostile_input.py — 拿垃圾文件攻击每条判据：判据不许死（2026-12-12）。

闸门的可靠性前提是「判据自己不会崩」。如果某条规则读到二进制文件就抛异常，
整个 toollint 会 rc=2 停在那儿，而 rc=2 在钩子里等于「没判」——比判红更危险。
本文件给每条规则喂：二进制垃圾 / 空文件 / 语法错误 / 非 UTF-8 字节 / 1MB 超大 / 深嵌套。
要求：全部返回可迭代结果，不许抛。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


BAD_FILES = {
    "binary.py": bytes(range(256)) * 4,
    "empty.py": b"",
    "syntaxerr.py": b"def f(:\n    pass\n",
    "latin1.py": "x = '中文注释'\n".encode("gbk"),
    "huge.py": (b"x = 1\n" * 200_000),
    "deep.py": b"a = " + b"[" * 400 + b"]" * 400 + b"\n",
}


class RulesMustNotDie(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        for name, data in BAD_FILES.items():
            (self.root / name).write_bytes(data)

    def tearDown(self):
        self.td.cleanup()

    def _all_rules(self, root=None):
        root = root or self.root
        return [
            ("open_without_with", lambda: T.open_without_with(root)),
            ("inline_json_dump", lambda: T.inline_json_dump(root)),
            ("except_pass", lambda: T.except_pass(root)),
            ("dead_defs", lambda: T.dead_defs(root)),
            ("open_no_encoding", lambda: T.open_no_encoding(root)),
            ("mixed_return", lambda: T.mixed_return(root)),
            ("exit_in_library", lambda: T.exit_in_library(root)),
            ("check_unbound_names", lambda: __import__("toollint").check_unbound_names(root)),
            ("check_import_order", lambda: T.check_import_order(root)),
            ("check_dead_fallback", lambda: T.check_dead_fallback(root, only=None)
                if hasattr(T, "check_dead_fallback") else []),
        ]

    def test_every_rule_survives_garbage_tree(self):
        failures = []
        for name, fn in self._all_rules():
            try:
                out = fn()
                list(out)                    # 必须可迭代
            except Exception as e:           # noqa: BLE001 - 这里就是要抓住一切
                failures.append(f"{name}: {type(e).__name__}: {e}")
        self.assertEqual(failures, [], "判据在垃圾树上崩了：\n" + "\n".join(failures))

    def test_rules_report_nothing_wild_on_empty_tree(self):
        empty = self.root / "empty_tree"
        empty.mkdir()
        for name, fn in self._all_rules(empty):
            out = list(fn())
            self.assertEqual(out, [], f"{name} 在空目录上报了 {out}")

    def test_huge_file_is_not_silently_skipped(self):
        # 大文件里埋一个真违规：必须还能被看见（不能因为 >N KB 就跳过）
        big = self.root / "big_bad.py"
        big.write_text("import json\n" * 5000 + "json.dump({}, open('x.json', 'w'))\n", encoding="utf-8")
        hits = T.inline_json_dump(self.root)
        self.assertTrue(any(h[0] == "big_bad.py" for h in hits), "1MB 文件里的违规被静默漏掉了")


if __name__ == "__main__":
    unittest.main()
