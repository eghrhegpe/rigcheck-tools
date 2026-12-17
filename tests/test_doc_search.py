# -*- coding: utf-8 -*-
"""docs_search 的回归：文档正文检索（根入口 + docs/ + .agents/skills）。

钉住的判据（对应「证据层从标题可查升级到正文可查」）：
  1. 正文命中，不只标题；命中带回 doc_id / claim / 行号 / 摘录；
  2. 默认 scope=active 不进 `_archive/`；scope=all 收录并标 archived；scope=archive 只查归档；
  3. 短 ASCII/数字词按词边界匹配（"45" 不吃 "145mm/2045"），"0.9%" 不吃 "10.9%"；
  4. AND 语义 + `-词` 排除 + limit/offset/truncated；
  5. 标题/头部命中排在正文命中之前；同文件内多词同一行优先做摘录；
  6. 空关键词 / 无命中 / 非法 scope → ok=False + 可读 error，不抛裸异常；
  7. CLI `docs` 子命令与 API 同口径；MCP 工具清单含 rigcheck_docs_search。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from agent import agent_api as A  # noqa: E402
from agent import agent_cli as CLI  # noqa: E402

_FILES = {
    "docs/017-threshold.md": (
        "# 017 · 阈值手册\n"
        "\n"
        "> 一句话：**形变阈值** = 身高 × 0.9%，gate 线唯一口径\n"
        "> 服役：现役\n"
        "\n"
        "## 使用\n"
        "正文提到 45° 弯折与 UV 岛 200 闸门。\n"
    ),
    "docs/2026-12-12-bind_diag.md": (
        "# 绑定诊断记录\n"
        "> 一句话：一次诊断\n"
        "## 实测\n"
        "这次实测发现身高 0.9% 的阈值在裙摆上不适用，需要 45° 对照，这里和别的事情无关。\n"
        "另外只在这行提到 裙摆 两个字。\n"
    ),
    "docs/sub/c-note.md": (
        "# 子目录笔记\n"
        "只出现一次的词：鲸落观测。\n"
    ),
    "docs/bad-ascii.md": (
        "# 数字边界样本\n"
        "这里有 145mm 与 2045 两个数，还有 10.9% 的旧值；没有目标单位。\n"
    ),
    "docs/_archive/old.md": (
        "# 旧阈值卷\n"
        "> 一句话：旧口径\n"
        "归档件里也写了 0.9% 与 45°。\n"
    ),
    ".agents/skills/demo/SKILL.md": (
        "# 演示技能\n"
        "技能词：绑定阶梯。\n"
    ),
    "docs/clearance-demo.md": (
        "# clearance 样本\n"
        "这里有 clearance 字样的正文。\n"
    ),
}


def _build(root):
    for rel, text in _FILES.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)


class TestDocsSearchApi(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        _build(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_body_hit_with_metadata(self):
        o = A.docs_search("身高 0.9%", root=self.root)
        self.assertTrue(o["ok"], o.get("error"))
        self.assertGreaterEqual(o["total"], 2)
        top = o["hits"][0]
        self.assertTrue(top["path"].endswith("017-threshold.md"), top["path"])
        self.assertEqual(top["doc_id"], "017")
        self.assertIn("形变阈值", top["claim"])
        self.assertIn("0.9%", top["snippet"]["text"])
        self.assertIsInstance(top["snippet"]["line"], int)
        self.assertGreaterEqual(top["snippet"]["line"], 1)
        self.assertFalse(top["archived"])
        paths = [h["path"] for h in o["hits"]]
        self.assertTrue(any(p.endswith("bind_diag.md") for p in paths), paths)
        json.dumps(o, ensure_ascii=False)   # 必须可直接序列化

    def test_scope_active_vs_all_vs_archive(self):
        o = A.docs_search("0.9%", root=self.root)
        self.assertFalse(any("_archive" in h["path"] for h in o["hits"]))
        self.assertEqual(o["scope"], "active")
        o_all = A.docs_search("0.9%", root=self.root, scope="all")
        self.assertTrue(o_all["ok"])
        arch = [h for h in o_all["hits"] if "_archive" in h["path"]]
        self.assertEqual(len(arch), 1)
        self.assertTrue(arch[0]["archived"])
        self.assertGreater(o_all["total"], o["total"])
        o_arc = A.docs_search("0.9%", root=self.root, scope="archive")
        self.assertTrue(o_arc["ok"])
        self.assertTrue(all("_archive" in h["path"] for h in o_arc["hits"]))
        self.assertEqual(o_arc["total"], 1)

    def test_ascii_boundary(self):
        o = A.docs_search("45", root=self.root)
        paths = [h["path"] for h in o["hits"]]
        self.assertFalse(any("bad-ascii.md" in p for p in paths), paths)
        # "0.9%" 不吃 10.9%
        o2 = A.docs_search("0.9%", root=self.root)
        self.assertFalse(any("bad-ascii.md" in h["path"] for h in o2["hits"]))
        self.assertTrue(o2["ok"])
        # 带 ° 的整词仍能命中
        o3 = A.docs_search("45°", root=self.root)
        self.assertTrue(o3["ok"])
        self.assertGreaterEqual(o3["total"], 2)

    def test_and_and_exclusion(self):
        o = A.docs_search("裙摆 45°", root=self.root)
        self.assertTrue(o["ok"])
        self.assertEqual(o["total"], 1)
        self.assertTrue(o["hits"][0]["path"].endswith("bind_diag.md"))
        # 同文件多个词不在同一行时，摘录取命中词最多的行
        self.assertIn("45°", o["hits"][0]["snippet"]["text"])
        o2 = A.docs_search("阈值 -裙摆", root=self.root)
        self.assertTrue(o2["ok"])
        paths = [h["path"] for h in o2["hits"]]
        self.assertFalse(any("bind_diag.md" in p for p in paths), paths)
        self.assertTrue(any("017-threshold.md" in p for p in paths), paths)

    def test_skills_and_synonym_fallback(self):
        o = A.docs_search("技能词", root=self.root)
        self.assertTrue(o["ok"])
        self.assertTrue(o["hits"][0]["path"].endswith(".agents/skills/demo/SKILL.md"))
        # 中文词无原始命中时，走既有同义词表（穿模 → clearance/intersect/penetration）
        o2 = A.docs_search("穿模", root=self.root)
        self.assertTrue(o2["ok"], o2.get("error"))
        self.assertTrue(any(h["path"].endswith("clearance-demo.md") for h in o2["hits"]))
        self.assertIn("expanded", o2)

    def test_pagination(self):
        o = A.docs_search("0.9%", root=self.root, limit=1, offset=0)
        self.assertTrue(o["ok"])
        self.assertEqual(o["shown"], 1)
        self.assertGreater(o["total"], 1)
        self.assertTrue(o["truncated"])
        o2 = A.docs_search("0.9%", root=self.root, limit=1, offset=1)
        self.assertEqual(o2["offset"], 1)
        self.assertNotEqual(o["hits"][0]["path"], o2["hits"][0]["path"])
        o3 = A.docs_search("0.9%", root=self.root, limit=50, offset=0)
        self.assertFalse(o3["truncated"])

    def test_errors(self):
        self.assertFalse(A.docs_search("")["ok"])
        self.assertIn("用法", A.docs_search("")["error"])
        miss = A.docs_search("绝不存在的词条zzz", root=self.root)
        self.assertFalse(miss["ok"])
        self.assertIn("无命中", miss["error"])
        bad = A.docs_search("阈值", root=self.root, scope="nope")
        self.assertFalse(bad["ok"])
        self.assertIn("scope", bad["error"])

    def test_root_entry_docs_indexed(self):
        """根入口（AGENTS/llms.txt 等）是分层的第一跳，正文检索不能只到 docs/。"""
        root = tempfile.mkdtemp()
        try:
            for rel, text in {
                "AGENTS.md": "# AGENTS\n写共享权威台账需明确授权。\n",
                "llms.txt": "# 地图\n仓库地图词：鲸落入口。\n",
                "docs/_archive/old.md": "# 旧卷\nrootonly 归档词。\n",
            }.items():
                fp = os.path.join(root, rel)
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                with open(fp, "w", encoding="utf-8") as fh:
                    fh.write(text)
            o = A.docs_search("共享权威台账", root=root)
            self.assertTrue(o["ok"], o.get("error"))
            self.assertEqual(o["hits"][0]["path"], "AGENTS.md")
            self.assertEqual(o["hits"][0]["archived"], False)
            self.assertTrue(A.docs_search("鲸落入口", root=root)["ok"])
            # 根入口不是归档件：scope=archive 只能看到 _archive/；scope=all 两者都在
            arc = A.docs_search("rootonly", root=root, scope="archive")
            self.assertTrue(arc["ok"])
            self.assertTrue(arc["hits"][0]["archived"])
            self.assertFalse(A.docs_search("鲸落入口", root=root, scope="archive")["ok"])
            all_o = A.docs_search("rootonly", root=root, scope="all")
            self.assertTrue(all_o["ok"])
            self.assertTrue(all_o["hits"][0]["archived"])
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_header_beats_body(self):
        o = A.docs_search("阈值 手册", root=self.root)
        self.assertTrue(o["ok"])
        # 017 标题/头部同时命中 → 应排第一
        self.assertTrue(o["hits"][0]["path"].endswith("017-threshold.md"))


class TestDocsSearchSurfaces(unittest.TestCase):
    def test_cli_docs_json(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = CLI.main(["docs", "身高", "0.9%", "--limit", "3", "--json"])
        self.assertEqual(rc, 0)
        d = json.loads(buf.getvalue())
        self.assertTrue(d["ok"])
        self.assertGreaterEqual(d["total"], 1)
        self.assertTrue(all("snippet" in h for h in d["hits"]))
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = CLI.main(["docs", "绝不存在的词条zzz"])
        self.assertEqual(rc2, 1)
        self.assertIn("无命中", buf2.getvalue())
        buf3 = io.StringIO()
        with redirect_stdout(buf3):
            rc3 = CLI.main(["docs", "身高", "0.9%", "--limit", "2"])
        self.assertEqual(rc3, 0)
        self.assertIn("命中", buf3.getvalue())
        self.assertIn("L", buf3.getvalue())

    def test_title_index_covers_decisions_and_root(self):
        """tools_search 里的 docs 标题检索要与 active 语料同口径：decisions/claims 不再缺席。"""
        A._DOC_INDEX_CACHE.clear()
        idx = dict(A._doc_index())
        self.assertIn("AGENTS.md", idx)
        self.assertTrue(any(k.startswith("docs/decisions/") for k in idx), list(idx)[:5])
        self.assertFalse(any("_archive" in k for k in idx))

    def test_title_index_cache_invalidates_on_new_file(self):
        """长驻进程里新增文档后，标题索引要刷新（不能只靠重启）。"""
        root = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(root, "docs"), exist_ok=True)
            with open(os.path.join(root, "docs", "a.md"), "w", encoding="utf-8") as fh:
                fh.write("# 甲文档\n")
            A._DOC_INDEX_CACHE.clear()
            idx1 = dict(A._doc_index(root))
            self.assertEqual(idx1.get("docs/a.md"), "甲文档")
            with open(os.path.join(root, "docs", "b.md"), "w", encoding="utf-8") as fh:
                fh.write("# 乙文档\n")
            idx2 = dict(A._doc_index(root))
            self.assertEqual(idx2.get("docs/b.md"), "乙文档")
        finally:
            shutil.rmtree(root, ignore_errors=True)
            A._DOC_INDEX_CACHE.clear()

    def test_mcp_specs_has_docs_search(self):
        specs = A.tool_specs()
        self.assertEqual(len(specs), 8)
        by = {s["name"]: s["annotations"] for s in specs}
        self.assertIn("rigcheck_docs_search", by)
        self.assertTrue(by["rigcheck_docs_search"]["readOnlyHint"])
        self.assertEqual(by["rigcheck_docs_search"]["destructiveHint"], False)


if __name__ == "__main__":
    unittest.main()