"""test_docs_meta.py — 索引翻方向后的判据网（ADR-006 选 A，纯 stdlib）。

盯四件事：

1. **头部是唯一人工位**：四行元数据解析、`seed` 幂等（已有头部不重写）、
   索引表没有行的件走「按用途读」长条兜底而不是抠正文首句。
2. **服役分族表可枚举**：段位/名单判定，`FORCE_ACTIVE` 点名例外优先——
   上一版按关键词猜服役，把 1005 这种普查件误判成「证据档案」，误判即失真。
3. **生成块与头部往返一致**：`docs-index` 渲染的行反解回来必须等于头部（截断由 `_lead` 决定），
   否则 `table --write` 会在两轮之间抖动。
4. **900 的「下一步」是投影不是手抄**：`_next_of` 只吃 status 的读数
   （`files.stage` / `outfit_stages` / `ADR_PENDING` / `POINTER_CANDIDATE`），没说的不猜。

跑法：`python _rigcheck\\run.py selftest --only docs_meta`
"""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import docs_meta  # noqa: E402
from infrastructure.docs import docgen         # noqa: E402

HEAD = """# 1005 · 某篇

> 一句话：这篇讲某件事的普查与结论
> 服役：证据
> 来源：本机实跑
> 状态：12-02 建

正文开始。
"""


class Headers(unittest.TestCase):
    def test_parse_and_stop_at_first_block(self):
        h = docs_meta.headers_of(HEAD)
        self.assertEqual(h["服役"], "证据")
        self.assertEqual(h["一句话"], "这篇讲某件事的普查与结论")
        # 正文里再出现同名键不该混进头部
        h2 = docs_meta.headers_of(HEAD + "\n> 一句话：第二处\n")
        self.assertEqual(h2["一句话"], "这篇讲某件事的普查与结论")

    # ---- 头部写法的容错边界（2026-12-08：从「只认 > key：」放宽到四种常见写法）----

    def test_bold_key_is_recognized(self):
        h = docs_meta.headers_of("# x\n\n> **一句话**：加粗键也算\n> **服役**：证据\n")
        self.assertEqual(h["一句话"], "加粗键也算")
        self.assertEqual(h["服役"], "证据")

    def test_bold_wrapping_whole_line_is_recognized(self):
        h = docs_meta.headers_of("# x\n\n> **一句话：** 冒号也被包进加粗\n> **服役：** 证据\n")
        self.assertEqual(h["一句话"], "冒号也被包进加粗")

    def test_no_quote_prefix_in_head_window(self):
        h = docs_meta.headers_of("# x\n\n一句话：没有 > 前缀\n服役：证据\n")
        self.assertEqual(h["一句话"], "没有 > 前缀")

    def test_dash_list_prefix_is_recognized(self):
        h = docs_meta.headers_of("# x\n\n- 一句话：列表写法\n- 服役：证据\n")
        self.assertEqual(h["一句话"], "列表写法")

    def test_front_matter_above_h1_is_recognized(self):
        """79x 这批把四行写在 H1 之上——只认 H1 之后会整批误判成缺头。"""
        text = ("> 一句话：前置元数据\n> 服役：证据\n> 来源：本机实跑\n> 状态：12-06 建\n\n"
                "# 792 · 标题\n\n正文。\n")
        h = docs_meta.headers_of(text)
        self.assertEqual(len(h), 4, h)

    def test_deep_blockquote_is_not_header(self):
        """正文深处（窗口外）的 `> 状态：` 不许冒充头部——否则缺头文档会白通过。"""
        text = "# x\n\n" + "正文行。\n" * 25 + "\n> 一句话：这是正文引用，不是头\n> 服役：证据\n"
        self.assertEqual({}, docs_meta.headers_of(text))

    def test_one_blank_between_keys_still_header(self):
        h = docs_meta.headers_of("# x\n\n> 一句话：隔一行\n\n> 服役：证据\n")
        self.assertEqual(h["一句话"], "隔一行")
        self.assertEqual(h["服役"], "证据")

    def test_two_blanks_end_the_block(self):
        h = docs_meta.headers_of("# x\n\n> 一句话：隔两行\n\n\n> 服役：证据\n")
        self.assertEqual(h["一句话"], "隔两行")
        self.assertNotIn("服役", h)

    def test_trailing_bold_in_value_is_stripped(self):
        h = docs_meta.headers_of("# x\n\n> 一句话：值也加粗**\n> 服役：证据\n")
        self.assertEqual(h["一句话"], "值也加粗")

    def test_seed_is_idempotent_and_prefers_index(self):
        with tempfile.TemporaryDirectory() as td:
            docs = Path(td)
            (docs / "README.md").write_text(
                "| 文档 | 是什么 | 来源 | 状态 |\n|---|---|---|---|\n"
                "| [`200-x.md`](200-x.md) | 索引里的说法 | 本机实跑 | 12-02 |\n"
                "| [`201-y.md`](201-y.md) | 另一个 | 读码 | 12-02 |\n", encoding="utf-8")
            for n in ("200-x.md", "201-y.md"):
                (docs / n).write_text(f"# {n}\n\n正文。\n", encoding="utf-8")
            r = docs_meta.seed(docs)
            self.assertEqual(len(r["added"]), 2)
            self.assertIn("索引里的说法", (docs / "200-x.md").read_text(encoding="utf-8"))
            self.assertEqual(docs_meta.service_default("200-x.md"), "证据")   # 200 段点名 = 逐资产试验
            r2 = docs_meta.seed(docs)
            self.assertEqual(r2["added"], [])                                  # 幂等，不覆盖人工改动

    def test_bullet_row_fallback_before_first_sentence(self):
        with tempfile.TemporaryDirectory() as td:
            docs = Path(td)
            (docs / "README.md").write_text(
                "- **问某事** → `219-z.md`（账/料总则：唯一存放处进库、可重跑 dump 出库）\n",
                encoding="utf-8")
            (docs / "219-z.md").write_text("# 219\n\n触发：用户质疑仓库变胖。方向选择时先拍了\n", encoding="utf-8")
            docs_meta.seed(docs)
            text = (docs / "219-z.md").read_text(encoding="utf-8")
            self.assertIn("账/料总则", text)
            self.assertNotIn("触发：用户质疑", text.splitlines()[2])   # 不该抠叙事首段当一句话


STRUCT = """# 1005 · 某篇

> 主张：结构化头把主张、前提、证据与边界写成固定字段
> 类型：实测
> 前提：仅本次试点的三篇文档
> 证据：本机实跑，测试夹具
> 边界：不覆盖旧的自由文本头部
> 服役：证据
> 状态：12-17 建

正文开始。
"""


class StructuredHeaders(unittest.TestCase):
    def test_parse_and_accessors(self):
        h = docs_meta.headers_of(STRUCT)
        self.assertTrue(docs_meta.is_structured(h))
        self.assertEqual(docs_meta.claim_of(h), "结构化头把主张、前提、证据与边界写成固定字段")
        self.assertEqual(docs_meta.evidence_of(h), "本机实跑，测试夹具")
        self.assertEqual(docs_meta.missing_keys(h), [])

    def test_missing_structured_field_is_reported(self):
        text = STRUCT.replace("> 边界：不覆盖旧的自由文本头部\n", "")
        h = docs_meta.headers_of(text)
        self.assertEqual(docs_meta.missing_keys(h), ["边界"])

    def test_mixed_legacy_and_structured_is_incomplete(self):
        text = "# x\n\n> 主张：混写\n> 服役：证据\n> 来源：旧头来源\n> 状态：x\n"
        h = docs_meta.headers_of(text)
        self.assertIn("类型", docs_meta.missing_keys(h))
        self.assertIn("证据", docs_meta.missing_keys(h))

    def test_bad_type_is_problem_but_legacy_still_passes(self):
        from infrastructure.docs import docs_lint
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            docs = root / "docs"
            docs.mkdir()
            (docs / "001-bad.md").write_text(
                STRUCT.replace("1005", "001").replace("类型：实测", "类型：断言"), encoding="utf-8")
            pr, long_one = docs_lint._lint_header(docs / "001-bad.md", root,
                                                  (docs / "001-bad.md").read_text(encoding="utf-8"))
            self.assertTrue(any("头部类型" in p for p in pr), pr)
            (docs / "001-bad.md").write_text(
                STRUCT.replace("1005", "001").replace("边界：不覆盖旧的自由文本头部", "边界：—"),
                encoding="utf-8")
            pr3, _ = docs_lint._lint_header(docs / "001-bad.md", root,
                                            (docs / "001-bad.md").read_text(encoding="utf-8"))
            self.assertTrue(any("为空/占位" in p for p in pr3), pr3)
            # 旧四行头不受结构化必需字段约束
            (docs / "003-legacy.md").write_text(
                "# 003\n\n> 一句话：旧头仍然可以解析\n> 服役：证据\n> 来源：本机实跑\n> 状态：x\n",
                encoding="utf-8")
            pr2, _ = docs_lint._lint_header(docs / "003-legacy.md", root,
                                            (docs / "003-legacy.md").read_text(encoding="utf-8"))
            self.assertEqual(pr2, [])


class ServiceTable(unittest.TestCase):
    def test_families(self):
        cases = {
            # 2026-12-08 收口：默认值翻证据；只有 ACTIVE 点名 + 001–099 核心手册是现役
            "017-GLOSSARY.md": "现役",       "002-ASSET_STANDARD.md": "现役",
            "200-ch_congyu.md": "证据",      "300-matsuri.md": "证据",
            "603-x.md": "证据",              "703-x.md": "证据",
            "709-x.md": "证据",              "105-defect_viewer.md": "证据",
            "212-texture_review_gui_pane.md": "证据", "214-reports_disk_cleanup.md": "证据",
            "219-reports_ledger_vs_dump.md": "证据",  "1000-x.md": "证据",
            "1007-目视判定执行规范.md": "现役",       # 在 ACTIVE.md 必读里
            "1141-a2_quantified_acceptance_2026-12-07.md": "证据",
        }
        for name, want in cases.items():
            self.assertEqual(docs_meta.service_default(name), want, f"{name} 分族判错")


class IndexRoundTrip(unittest.TestCase):
    def test_render_round_trips_the_headers(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            docs = root / "docs"        # _render_docs_index 走 root/docs，别把件放散
            docs.mkdir()
            (docs / "README.md").write_text("# 索引\n", encoding="utf-8")
            (docs / "001-a.md").write_text(HEAD.replace("1005", "001").replace("证据", "现役"),
                                           encoding="utf-8")
            (docs / "200-b.md").write_text(HEAD.replace("1005", "200"), encoding="utf-8")
            (docs / "300-c.md").write_text(STRUCT.replace("1005", "300"), encoding="utf-8")
            block = docgen._render_docs_index(root, {})
            # 生成行反解回来必须等于头部（经 `_lead` 截断）——否则 table --write 两轮之间会抖
            rows = docs_meta.index_rows(block)
            self.assertEqual(sorted(rows), ["001-a.md", "200-b.md", "300-c.md"])
            for name in rows:
                h = docs_meta.headers_of((docs / name).read_text(encoding="utf-8"))
                self.assertEqual(rows[name][0], docgen._lead(docs_meta.claim_of(h)))
                self.assertEqual(rows[name][1], docs_meta.evidence_of(h))
            self.assertIn("合计", block)

    def test_lead_cuts_at_punctuation(self):
        s = "第一句到一百五十字左右结束。" + "续" * 200
        out = docgen._lead(s, limit=40)
        self.assertTrue(out.endswith("…"))
        self.assertLessEqual(len(out), 42)
        self.assertLessEqual(len(docgen._lead("短句不裁", 40)), 5)


class NextProjection(unittest.TestCase):
    def _rec(self, **kw):
        base = {"flags": [], "pending_decisions": [], "candidates": [],
                "outfit_stages": {}, "stage_ledger": None, "pointer": None}
        base.update(kw)
        return base

    def test_stage_plus_adr_and_candidate(self):
        rec = self._rec(stage_ledger="S4", pointer=4,
                        pending_decisions=[{"adr": "ADR-002"}],
                        flags=[{"code": "POINTER_CANDIDATE", "level": "yellow", "msg": ""}])
        self.assertEqual(docgen._next_of(rec), "S4 → 进 S5；候选件待翻指针；ADR-002 待拍板")

    def test_no_ledger_says_so(self):
        self.assertIn("未出库", docgen._next_of(self._rec()))

    def test_half_stage(self):
        self.assertEqual(docgen._next_of(self._rec(stage_ledger="S3.5")), "S3.5 → 进 S4")

    def test_outfit_stages_listed(self):
        got = docgen._next_of(self._rec(stage_ledger="S5", outfit_stages={"校服": "S4", "神刀服": "S4"}))
        self.assertIn("服装层 校服 S4、神刀服 S4", got)


class Tree(unittest.TestCase):
    def test_real_tree_has_headers_everywhere(self):
        problems, _ = docs_meta.validate(docs_meta.DOCS)
        self.assertEqual(problems, [], f"真实 docs 树头部不齐全：{problems[:4]}")

    def test_index_block_exists_in_readme(self):
        # 2026-12-08：全量表迁出根入口，住 docs/_archive/INDEX.md（README 只留一句链接）
        t = (docs_meta.DOCS / "_archive" / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("<!-- auto:docs-index -->", t)
        body = t.split("<!-- auto:docs-index -->", 1)[1].split("<!-- /auto", 1)[0]
        n_rows = len(re.findall(r"^\| \[`", body, re.M))
        n_docs = len([p for p in docs_meta.DOCS.glob("*.md") if p.name != "README.md"])
        self.assertGreaterEqual(n_rows, n_docs - 1)   # INDEX 是 HEAD 快照，允许 1 篇未落盘差


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio; ensure_utf8_stdio()   # GBK 控制台下 ✓⚠→ 抛 UnicodeEncodeError（docs/143 修复 #6）
    import os
    os.chdir(HERE.parent)
    unittest.main(verbosity=2)
