# -*- coding: utf-8 -*-
"""test_verdicts.py — 判词词表的契约测试。

本仓 `verdict` 键 599 处、抽出 83 个自由 label（PASS/SPLIT_FAIL/PASS_WITH_LIMITS/
EYEDIAG_OK/MONOLITH…）。词表不封闭的后果不是"看不懂"，是**不可聚合**：
没法一句话回答"过去 45 轮里各类失败各占几成"。

这里不要求立刻改写 83 处调用点，只要求：
  1. 任何 label 都能归到 5 类（PASS/WARN/FAIL/ERROR/SKIP），且**不许落到 UNKNOWN**；
  2. 归一化是前缀驱动的——新人加 `EYEDIAG_FAIL` / `SPLIT_FAIL_AGAIN` 也自动归类，
     不需要回来改表（避免把词表变成新的门）；
  3. 全仓现有 label 必须 100% 覆盖（扫源码，不是手抄）。
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.gate import verdicts as V  # noqa: E402

LABEL_RE = re.compile(r'verdict["\']?\s*[:=]\s*["\']([A-Z][A-Z0-9_]{2,})["\']')


def repo_labels() -> dict[str, int]:
    out: dict[str, int] = {}
    for f in HERE.rglob("*.py"):
        # 路径统一成正斜杠再判前缀：Windows 上 str(f) 是 "C:\\...\tests\\x.py"，
        # 按 "/tests/" 判永远不成立 → 测试目录被扫进去，labels 多出一批（本地假红）。
        rel = f.as_posix()
        if "/tests/" in rel or "/archive/" in rel:
            continue
        t = f.read_text(encoding="utf-8", errors="ignore")
        for m in LABEL_RE.finditer(t):
            out[m.group(1)] = out.get(m.group(1), 0) + 1
    return out


class Mapping(unittest.TestCase):
    def test_five_classes_only(self):
        self.assertEqual(set(V.CLASSES), {"PASS", "WARN", "FAIL", "ERROR", "SKIP"})

    def test_known_labels(self):
        cases = {"PASS": "PASS", "OK": "PASS", "FAIL": "FAIL", "WARN": "WARN",
                 "SPLIT_FAIL": "FAIL", "SPLIT_FAIL_REGEN": "FAIL", "SPLIT_PASS": "PASS",
                 "PASS_WITH_LIMITS": "WARN", "EYEDIAG_OK": "PASS", "MONOLITH": "WARN",
                 "NO_JUDGE": "SKIP", "UNTESTED": "SKIP", "GUARD_BLOCKED": "ERROR",
                 "DIRECT": "PASS", "REPAIR": "WARN", "BLOCK": "ERROR",
                 "CONSISTENT": "PASS", "MISMATCH": "FAIL"}
        for label, want in cases.items():
            self.assertEqual(V.normalize(label), want, label)

    def test_prefix_drives_new_labels(self):
        """新人加判词不该回来改表——前缀命中就归好类。"""
        for label, want in {"EYEDIAG_FAIL": "FAIL", "SPLIT_FAIL_AGAIN": "FAIL",
                            "PASS_PARTIAL": "PASS", "ERROR_TIMEOUT": "ERROR",
                            "SKIP_ENV": "SKIP"}.items():
            self.assertEqual(V.normalize(label), want, label)

    def test_exit_codes(self):
        self.assertEqual(V.exit_code("PASS"), 0)
        self.assertEqual(V.exit_code("PASS_WITH_LIMITS"), 0)
        self.assertEqual(V.exit_code("FAIL"), 1)
        self.assertEqual(V.exit_code("ERROR"), 1)
        self.assertEqual(V.exit_code("NO_JUDGE"), 2)

    def test_repo_labels_are_all_mapped(self):
        labels = repo_labels()
        self.assertGreaterEqual(len(labels), 60, f"抽取到 {len(labels)} 个 label，样本异常")
        unknown = [k for k in labels if V.normalize(k) == "UNKNOWN"]
        self.assertEqual(unknown, [], f"未归类判词：{unknown}")

    def test_aggregate_gives_counts_per_class(self):
        agg = V.aggregate({"PASS": 3, "SPLIT_FAIL": 2, "PASS_WITH_LIMITS": 1})
        self.assertEqual(agg, {"PASS": 3, "FAIL": 2, "WARN": 1, "ERROR": 0, "SKIP": 0})


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
