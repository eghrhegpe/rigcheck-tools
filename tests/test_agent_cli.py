# -*- coding: utf-8 -*-
"""agent_cli 的回归：无 MCP 客户端时，兄弟会话用 CLI 也能拿到和 MCP 一样的结构化结果。

负控重点：
  · search --json 是合法 JSON 且字段与 agent_api.tools_search 一致；
  · pairs 的 --min-w 是严格大于、--part 过滤生效；
  · 无命中 / 文件不存在 → rc=1 且文案含提示（不能静默 0）；
  · specs 列出 7 个工具且只读注解正确。
"""
import csv
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from agent import agent_cli as CLI  # noqa: E402

_ROWS = [
    (4, 0, 10, 11, 22.0, 21.5),
    (0, 4, 12, 13, 8.0, 18.5),
    (1, 6, 14, 15, 9.0, 13.0),
]


def _run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = CLI.main(argv)
    return rc, buf.getvalue()


class TestAgentCli(unittest.TestCase):
    def test_search_json(self):
        rc, out = _run(["search", "截面", "高亮", "--limit", "2", "--json"])
        self.assertEqual(rc, 0)
        d = json.loads(out)
        self.assertTrue(d["ok"])
        self.assertEqual(d["hits"][0]["name"], "mesh_figure")

    def test_search_family_and_negation(self):
        rc, out = _run(["search", "cluster", "--family", "skirt", "--limit", "3", "--json"])
        self.assertEqual(rc, 0)
        d = json.loads(out)
        self.assertTrue(d["ok"])
        self.assertTrue(all(h["file"].startswith("skirt/") for h in d["hits"]))
        rc2, out2 = _run(["search", "穿模", "--exclude", "层叠", "--limit", "3"])
        self.assertEqual(rc2, 0)
        self.assertIn("命中", out2)
        rc3, out3 = _run(["search", "穿模 -层叠", "--limit", "2", "--json"])
        self.assertEqual(rc3, 0)
        self.assertTrue(all("层叠" not in h["purpose"] for h in json.loads(out3)["hits"]))

    def test_search_miss_rc1(self):
        rc, out = _run(["search", "绝不存在的词条zzz"])
        self.assertEqual(rc, 1)
        self.assertIn("无命中", out)

    def test_pairs_filter_strict(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "p.csv")
            with open(p, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["pair", "part_a", "part_b", "face_a", "face_b", "old_depth_mm", "true_depth_w_mm"])
                for i, r in enumerate(_ROWS):
                    w.writerow([i] + list(r))
            rc, out = _run(["pairs", p, "--min-w", "13", "--json"])
            self.assertEqual(rc, 0)
            d1 = json.loads(out)
            self.assertEqual(d1["matched_pairs"], 2)   # 13.0 被严格大于排除
            rc2, out2 = _run(["pairs", p, "--part", "4", "--min-w", "13", "--limit", "1"])
            self.assertEqual(rc2, 0)
            self.assertIn("命中 2 对", out2)      # part_a=4 或 part_b=4 都算命中
            self.assertIn("#4 × #0", out2)
            self.assertEqual(out2.count("true_w"), 1)   # --limit 1 只打一行

    def test_pairs_missing_file(self):
        rc, out = _run(["pairs", "/no/such/file.csv"])
        self.assertEqual(rc, 1)
        self.assertIn("找不到", out)

    def test_evidence_and_specs(self):
        # 用临时 rigcheck-assets 树测口径（CI 资源区是 --sparse 只落 说明.md，没有 .work）
        import shutil
        from pathlib import Path
        root = tempfile.mkdtemp()
        old = CLI.API.ROOT
        try:
            d = os.path.join(root, "rigcheck-assets", "char", ".work", "s3_probe_demo")
            os.makedirs(d)
            for n in ("a.csv", "b.json", "c.png", "d.md"):
                with open(os.path.join(d, n), "w", encoding="utf-8") as fh:
                    fh.write("x")
            CLI.API.ROOT = Path(root)
            rc, out = _run(["evidence", "--json"])
        finally:
            CLI.API.ROOT = old
            shutil.rmtree(root, ignore_errors=True)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["count"], 1)
        rc2, out2 = _run(["specs", "--json"])
        self.assertEqual(rc2, 0)
        rows = json.loads(out2)
        self.assertEqual(len(rows), 8)
        by = {r["name"]: r["annotations"] for r in rows}
        self.assertTrue(by["rigcheck_tools_search"]["readOnlyHint"])
        self.assertTrue(by["rigcheck_docs_search"]["readOnlyHint"])
        self.assertFalse(by["rigcheck_si_split"]["readOnlyHint"])


if __name__ == "__main__":
    unittest.main()
