"""test_docs_lint_evidence.py — 死证据指针闸门的判据网（R35-F4 / R36，2026-12-02）。

盯六件事：

1. **新死指针出红**：文档里写 `` `reports/x.json` `` 而该文件不在盘 → 报出。
2. **假阳性三类不报**：占位示例（`reports/xxx.json`）、文件名举例（`gate.json`）、
   命令参数（`--out-json reports/x.json`）——这三类都不是「指路」，不许红。
3. **机器侧基线已退休**（R37）：豁免只认文档自陈，没有名单兜底。
4. **自陈豁免（读者可见口径）**：文档自己在指针处说明「已出库/已转述」才放行——
   机器侧豁免与读者看到的是**同一句话**。
5. **自陈逐指针判定**：点名了 a 不能顺带放过同段的 b；未点名的整段自陈只认本行/前 1 行。
6. **兄弟裸名死链也报**：同一行清单里没重复写目录的裸名，点不开同样是死链（R37）。

为什么要有这条闸门：按 `docs/219` 的账/料判据，料（探针可重跑的 dump）不进库，
且 219 的清理**连文件一起删了**（实测 42 条 / 28 篇，本机 reports/ 下完全不存在）——
文档里写死的 `reports/*.json` 指针会变成既不在库也不在本机的死链。
死链一多，读者就无从判断两套互相矛盾的结论哪条作废——这正是 R35 这轮
「左右逻辑互搏」的结构面成因。

跑法：`python _rigcheck\\run.py selftest --only docs_lint`
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import docs_lint      # noqa: E402
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
ensure_utf8_stdio()


class DeadEvidenceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "_rigcheck" / "reports").mkdir(parents=True)
        (self.root / "docs").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _doc(self, rel: str, body: str) -> str:
        """写一篇文档，返回它在仓库里的相对路径。"""
        p = self.root / "docs" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
        return p.relative_to(self.root).as_posix()

    def _dead(self, doc_rel: str, body: str) -> list[str]:
        return docs_lint.dead_evidence(self.root, doc_rel, body)

    # ---- ① 新死指针出红 ----

    def test_dead_pointer_reported(self):
        body = "读数落 `_rigcheck/reports/r35_probe.json`，结论见此。\n"
        rel = self._doc("100-a.md", body)
        self.assertIn("r35_probe.json", self._dead(rel, body))

    def test_dead_directory_pointer_reported(self):
        body = "渲染证据 `reports/mirror_forensics/` 内 8 张对照图。\n"
        rel = self._doc("100-b.md", body)
        self.assertIn("mirror_forensics/", self._dead(rel, body))

    def test_existing_pointer_not_reported(self):
        (self.root / "_rigcheck" / "reports" / "alive.json").write_text("{}", encoding="utf-8")
        body = "读数落 `_rigcheck/reports/alive.json`。\n"
        rel = self._doc("100-c.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_existing_directory_pointer_not_reported(self):
        (self.root / "_rigcheck" / "reports" / "figs").mkdir()
        body = "渲染证据 `reports/figs/` 八张图。\n"
        rel = self._doc("100-d.md", body)
        self.assertEqual([], self._dead(rel, body))

    # ---- ② 假阳性三类不报 ----

    def test_placeholder_examples_not_reported(self):
        body = "示例：`reports/xxx.json`、`reports/xxx.png`、`reports/xx.txt`。\n"
        rel = self._doc("100-e.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_filename_illustration_not_reported(self):
        body = "读数文件是 `gate.json`（结构闸门产物，与 `gate_mm` 无关）。\n"
        rel = self._doc("100-f.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_command_argument_not_reported(self):
        body = "跑 `python _rigcheck/x.py --out-json reports/gen/out.json`。\n"
        rel = self._doc("100-g.md", body)
        self.assertEqual([], self._dead(rel, body))

    # ---- ②b 规则语境与 .work 活件（2026-12-08 补，实测两类假阳性）----

    def test_rule_context_paths_are_not_pointers(self):
        """`只认 reports/bindgate/`、`一律拒` 讲的是命名白名单，不是「去这儿看读数」。"""
        body = ("新增 `is_reports_under(rel, sub)`，`--register` 只认 `reports/bindgate/` "
                "与 `_rigcheck/reports/bindgate/`；`docs/`、`/tmp` 一律拒。\n")
        rel = self._doc("100-h.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_plain_context_word_does_not_excuse_dead_pointer(self):
        """反向控制：光有「口径」二字不算规则语境，真死指针照红。"""
        body = "口径见 `docs/219`；读数落 `reports/gone9.json`。\n"
        rel = self._doc("100-i.md", body)
        self.assertIn("gone9.json", self._dead(rel, body))

    def test_bare_name_backed_by_living_work_path(self):
        """本篇别处给了 `.work/trials/…` 的活路径时，上文裸名不算死链（1125 实测形态）。"""
        (self.root / "_rigcheck" / "reports" / "vp").mkdir()
        (self.root / "_rigcheck" / "reports" / "vp" / "ok.png").write_bytes(b"x")
        (self.root / "_rigcheck" / ".work" / "trials" / "t").mkdir(parents=True)
        (self.root / "_rigcheck" / ".work" / "trials" / "t" / "mouth_diag.json").write_text("{}", encoding="utf-8")
        body = ("可视化：`reports/vp/ok.png`；读数 `mouth_diag.json`。\n\n"
                "- 全路径：`_rigcheck/.work/trials/t/mouth_diag.json`\n")
        rel = self._doc("100-j.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_bare_name_without_living_work_path_still_dead(self):
        """同一形态但 `.work` 那份不在盘 → 裸名照红。"""
        (self.root / "_rigcheck" / "reports" / "vp2").mkdir()
        (self.root / "_rigcheck" / "reports" / "vp2" / "ok.png").write_bytes(b"x")
        body = ("可视化：`reports/vp2/ok.png`；读数 `mouth_missing.json`。\n\n"
                "- 全路径：`_rigcheck/.work/trials/t/mouth_missing.json`\n")
        rel = self._doc("100-k.md", body)
        self.assertIn("mouth_missing.json", self._dead(rel, body))

    # ---- ③ 机器侧基线已退休（2026-12-02，R37）----
    # 曾经有「存量基线只减不增」三条测试，现在整套机制退休了：
    # 豁免只认**文档正文自陈**——机器与读者读同一句话。

    # ---- ④ 自陈豁免（读者可见口径，2026-12-02）----
    # 关键性质：机器侧豁免与读者侧看到的是**同一句话**——
    # 文档自己说清了为什么点不开，闸门才放行；文档没写，闸门照红。

    def test_self_declared_exempts(self):
        body = "读数落 `_rigcheck/reports/gone.json`，该读数**已出库**（按 docs/219），结论按已转述读。\n"
        rel = self._doc("100-h.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_self_declared_on_previous_line_exempts(self):
        body = ("按 docs/219 账/料判据，料不进库、本机文件已删。\n"
                "读数落 `_rigcheck/reports/gone.json`。\n")
        rel = self._doc("100-i.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_no_self_declaration_still_red(self):
        """没有自陈 → 照红（自陈不能被默认成豁免）。"""
        body = "读数落 `_rigcheck/reports/gone.json`，结论见此。\n"
        rel = self._doc("100-j.md", body)
        self.assertIn("gone.json", self._dead(rel, body))

    def test_self_declaration_unregistered_wording_still_red(self):
        """未登记的自陈措辞不认——防止「自陈」被当成万能钥匙。"""
        body = "读数落 `_rigcheck/reports/gone.json`，这个文件不见了哈。\n"
        rel = self._doc("100-k.md", body)
        self.assertIn("gone.json", self._dead(rel, body))

    def test_self_declaration_is_doc_scoped(self):
        """自陈只对本文档生效——别的文档引用同一死指针照样红。"""
        body = "读数落 `_rigcheck/reports/gone.json`，该读数已出库（按 219）。\n"
        self._doc("100-l.md", body)
        other = "读数落 `_rigcheck/reports/gone.json`，结论见此。\n"
        self.assertIn("gone.json", self._dead("docs/999-other.md", other))

    def test_named_exemption_does_not_carry_to_sibling(self):
        """**逐指针判定**：同段两个指针、只点名了其中一个 → 另一个照红。

        这条是实测踩过的错（初版按「整篇一个布尔值」判自陈，
        「a 已出库」会顺带把同段的 b 也放过去）。
        """
        body = ("`_rigcheck/reports/a.json` 与 `_rigcheck/reports/b.json` 是两份读数。\n"
                "其中 a.json 已出库（按 219）。\n"
                "b.json 的结论见此。\n")
        rel = self._doc("100-o.md", body)
        dead = self._dead(rel, body)
        self.assertNotIn("a.json", dead)
        self.assertIn("b.json", dead)

    def test_unnamed_exemption_does_not_reach_next_line(self):
        """整段自陈（没点名具体文件）只认本行/前 1 行——不越界到下一行。"""
        body = ("读数落 `_rigcheck/reports/gone.json`。\n"
                "（该读数已出库，按 219）\n")
        rel = self._doc("100-p.md", body)
        self.assertIn("gone.json", self._dead(rel, body))

    def test_unnamed_exemption_does_not_reach_two_lines_above(self):
        """前 2 行的自陈不算——窗口只有本行 + 前 1 行。"""
        body = ("按 219，该读数已出库。\n"
                "中间隔了一行无关的话。\n"
                "读数落 `_rigcheck/reports/gone.json`。\n")
        rel = self._doc("100-q.md", body)
        self.assertIn("gone.json", self._dead(rel, body))

    def test_named_exemption_reaches_next_line(self):
        """点名豁免允许窗口前后各 1 行（「其中 a.json 已出库」接在下一行是常见写法）。"""
        body = ("读数落 `_rigcheck/reports/gone.json`。\n"
                "（gone.json 该读数已出库，按 219）\n")
        rel = self._doc("100-r.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_collective_exemption_covers_both(self):
        """集合式自陈（「这两个读数都已出库」）覆盖本段全部读数——人读得懂，机器也认。"""
        body = ("按 219，这两个读数都已出库。\n"
                "读数落 `_rigcheck/reports/a.json` 与 `_rigcheck/reports/b.json`。\n")
        rel = self._doc("100-s.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_named_both_in_one_line_exempts_both(self):
        """一行里逐个点名两个（`a.json / b.json 均已出库`）→ 两个都豁免。"""
        body = ("- 探针：`_rigcheck/reports/a.json`、`_rigcheck/reports/b.json`"
                "（a.json / b.json 均已出库，按 219）。\n")
        rel = self._doc("100-t.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_stem_naming_exempts(self):
        """省略扩展名的点名（`q1/q2/q3 已出库`）也算点名——人读得懂。"""
        body = ("读数 `_rigcheck/reports/q1.json`、`_rigcheck/reports/q2.json`"
                "（q1/q2 已出库，按 219）。\n")
        rel = self._doc("100-u.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_collective_does_not_reach_unpointed_next_line(self):
        """下一行的集合式自陈 + 本行两个未点名指针 → 两个都红（不越界）。"""
        body = ("- 探针：`_rigcheck/reports/a.json`、`_rigcheck/reports/b.json`。\n"
                "（该行读数已出库，按 219）\n")
        rel = self._doc("100-v.md", body)
        dead = self._dead(rel, body)
        self.assertIn("a.json", dead)
        self.assertIn("b.json", dead)

    def test_same_line_bracket_declaration_does_not_carry_to_sibling(self):
        """R38-F11 回归钉：同句两指针、只在 a 的括号里自陈 → b 照红。

        旧判据把当前指针的路径还原成裸名留在残文里，`_named_in` 对当前指针
        恒真 ⇒ 「本行有措辞」就豁免同行全部指针。
        """
        body = "读数：`reports/dead_ff_a.json`（已出库）、`reports/dead_ff_b.json`\n"
        rel = self._doc("100-ff.md", body)
        dead = self._dead(rel, body)
        self.assertIn("dead_ff_b.json", dead)
        self.assertNotIn("dead_ff_a.json", dead)

    def test_collective_inside_bracket_does_not_cover_outside_name(self):
        """R38-F24 回归钉：集合词「均已」写在 a 的括号里 → 括号外的 b 照红。"""
        body = "读数：`reports/dead_gg_a.json`（均已出库）、`reports/dead_gg_b.json`\n"
        rel = self._doc("100-gg.md", body)
        dead = self._dead(rel, body)
        self.assertIn("dead_gg_b.json", dead)
        self.assertNotIn("dead_gg_a.json", dead)

    def test_collective_outside_brackets_still_covers_both(self):
        """集合词在括号外、与两个指针同句 → 两个都豁免（既有约定，别修过头）。"""
        body = ("读数落 `reports/dead_hh_a.json` 与 `reports/dead_hh_b.json`，"
                "这两个读数均已出库。\n")
        rel = self._doc("100-hh.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_path_is_not_a_naming(self):
        """⚠ 回归钉：指针**自己的路径**不算点名。

        否则 `reports/p2.json` 这个路径天然含 `p2.json`，同行 `p1.json` 一自陈
        就把 p2 也放过（2026-12-02 实测踩到）。
        """
        body = ("`_rigcheck/reports/a.json` 与 `_rigcheck/reports/b.json` 是两份读数。\n"
                "其中 a.json 已出库（按 219）。\n"
                "b.json 的结论见此。\n")
        rel = self._doc("100-w.md", body)
        dead = self._dead(rel, body)
        self.assertNotIn("a.json", dead)
        self.assertIn("b.json", dead)

    def test_backticked_wording_counts(self):
        """⚠ 回归钉：自陈措辞带反引号也算数。

        文档真会写「按 `docs/219` 账/料判据」——措辞表登记的是「按 docs/219」
        （无反引号），不剥反引号就漏认，于是「明明写了已出库」的文档被误报死链
        （2026-12-02 实测踩到 docs/125 L137）。
        """
        body = ("机读读数 `reports/gone.json` 已按 `docs/219` 账/料判据出库（料不进库）。\n")
        rel = self._doc("100-x.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_naming_survives_path_stripping(self):
        """⚠ 回归钉：剥路径时不能把点名信息一起剥掉。

        剥得太狠（连文件名一起剥）→ 残文里什么都不剩 → 真点名反而认不出来
        （2026-12-02 实测踩到 docs/125 L137）。
        """
        body = ("机读读数 `reports/gone.json` 已按 `docs/219` 账/料判据出库（料不进库），"
                "现存可点证据为 `reports/gone_pics/` 内 8 张对照图。\n")
        # R38-F11 修正：这句里的 gone_pics/ 是**现存**证据，夹具里必须真的建出来。
        # 旧判据「同行有措辞就豁免所有指针」把它一起吞了，所以夹具一直没建也不红——
        # 那是 bug 掩盖，不是夹具正确。
        (self.root / "_rigcheck" / "reports" / "gone_pics").mkdir()
        rel = self._doc("100-y.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_header_declaration_covers_body_pointer(self):
        """⚠ 回归钉：**文档头部声明**覆盖正文引用同一指针。

        头部「来源」行是全文的源头声明（也是 `docs/README.md` 索引生成块的人工源）——
        那里说清「本篇读数已出库」后，正文各处引用同一读数不必重复自陈
        （2026-12-02 实测：docs/184 头部已声明，正文 §实测表里同一指针却照样红）。
        """
        body = ("> 一句话：白模进门两件新判据。\n"
                "> 服役：现役\n"
                "> 来源：本机实跑（读数落 `reports/joint_loops_2026-12-01/`，"
                "该机读读数按 `docs/219` 已出库（料不进库）、结论按已转述读）\n"
                "> 状态：现役\n"
                "\n"
                "## 实测表\n"
                "读数落 `_rigcheck/reports/joint_loops_2026-12-01/`。\n")
        rel = self._doc("100-z.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_header_declaration_must_name_the_pointer(self):
        """⚠ 回归钉：头部只笼统说「读数已出库」→ **不豁免**正文指针。

        否则头部一句泛化声明就能把全文所有指针一起放过——
        那等于回到机器侧静默豁免的老毛病（R36-F1 的核心结论）。
        """
        body = ("> 来源：本机实跑（读数按 `docs/219` 已出库，料不进库）。\n"
                "\n"
                "读数落 `_rigcheck/reports/gone.json`。\n")
        rel = self._doc("100-aa.md", body)
        self.assertIn("gone.json", self._dead(rel, body))

    # ---- ⑤ 兄弟裸名指针（2026-12-02 实测补的盲区，R37）----
    # 上一版闸门只认带 `reports/` 前缀的指针，于是这种写法完全看不见：
    #   读数：`_rigcheck/reports/a.json`、`b.json`、`c.json`
    # b/c 是**同一份清单里的兄弟**（没重复写目录），读者照样要点开。

    def test_sibling_bare_name_reported(self):
        """同一行的兄弟裸名不在盘 → 出红（前一版闸门完全看不见这类死链）。"""
        (self.root / "_rigcheck" / "reports" / "a.json").write_text("{}", encoding="utf-8")
        body = ("读数：`_rigcheck/reports/a.json`、`b.json`。\n")
        rel = self._doc("100-ab.md", body)
        self.assertIn("b.json", self._dead(rel, body))

    def test_sibling_bare_name_alive_not_reported(self):
        """兄弟裸名在盘 → 不报。"""
        rep = self.root / "_rigcheck" / "reports"
        (rep / "a.json").write_text("{}", encoding="utf-8")
        (rep / "b.json").write_text("{}", encoding="utf-8")
        body = ("读数：`_rigcheck/reports/a.json`、`b.json`。\n")
        rel = self._doc("100-ac.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_sibling_resolves_against_directory_pointer(self):
        """目录型指针 → 同目录下的兄弟名。"""
        rep = self.root / "_rigcheck" / "reports"
        (rep / "e1").mkdir()
        (rep / "e1" / "fix.json").write_text("{}", encoding="utf-8")
        body = ("根 `reports/e1/` 非空：`fix.json`。\n")
        rel = self._doc("100-ad.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_sibling_without_reports_pointer_not_flagged(self):
        """⚠ 回归钉：**行内没有 reports 指针时不认裸名**。

        否则 `asset.json` / `contract.json` 这类通用名会被全仓误判成死链
        （实测这类名字满仓都是）。
        """
        body = ("交付件 `congyu_animated.glb`，读数见 `asset.json`。\n")
        rel = self._doc("100-ae.md", body)
        self.assertEqual([], self._dead(rel, body))

    def test_sibling_clause_scope_isolates_named_one(self):
        """⚠ 回归钉：**按小句作用域**判自陈——点名一个不豁免并列的兄弟。

        「原 `a.json` 已出库、文件已删）、`b.json`、`c.json`」里，
        「已出库」只覆盖紧挨着它的 a；b/c 照红（实测 docs/201 L13）。
        """
        (self.root / "_rigcheck" / "reports" / "a.json").write_text("{}", encoding="utf-8")
        body = ("读数：`_rigcheck/reports/a.json`（原 `a.json` 已按 docs/219 出库、文件已删）、"
                "`b.json`、`c.json`\n")
        rel = self._doc("100-af.md", body)
        dead = self._dead(rel, body)
        # a.json 在盘 → 不报；b/c 都在盘上不存在 → 两条都该红
        self.assertNotIn("a.json", dead)
        self.assertIn("b.json", dead)
        self.assertIn("c.json", dead)

    def test_sibling_clause_scope_exempts_only_named(self):
        """点名的那一个被豁免——同段的兄弟照红（逐指针判定）。"""
        (self.root / "_rigcheck" / "reports").mkdir(parents=True, exist_ok=True)
        body = ("读数：`_rigcheck/reports/live.json`（原 `a.json` 已按 docs/219 出库、文件已删）、"
                "`b.json`\n")
        (self.root / "_rigcheck" / "reports" / "live.json").write_text("{}", encoding="utf-8")
        rel = self._doc("100-ai.md", body)
        dead = self._dead(rel, body)
        self.assertNotIn("a.json", dead)
        self.assertIn("b.json", dead)

    def test_sibling_clause_split_keeps_path_intact(self):
        """⚠ 回归钉：小句切分**不能按 `/` 切**——那是路径分隔符。

        按 `/` 切会把「已随 `docs/219` 出库」劈成两半，措辞落进碎片里认不出
        （实测 docs/152 L163）。
        """
        (self.root / "_rigcheck" / "reports" / "a.json").write_text("{}", encoding="utf-8")
        body = ("读数：`_rigcheck/reports/a.json`，原 `b.png` 已随 `docs/219` 出库、不再在库。\n")
        rel = self._doc("100-ag.md", body)
        self.assertEqual([], self._dead(rel, body))

    # ---- ⑥ 基线已退休（2026-12-02，R37）----

    def test_baseline_is_retired(self):
        """⚠ 回归钉：机器侧冻结名单**已清空并退休**。

        它豁免了机器、读者看到的还是死指针（R36 的核心结论）。
        现在豁免只认「文档正文自陈」——机器与读者读同一句话。
        """
        self.assertEqual(0, len(docs_lint.DEAD_EVIDENCE_BASELINE),
                         "死证据基线已退休——非空说明有人又往里塞条目")

    def test_new_dead_pointer_is_red_without_baseline(self):
        """退役后新增死指针一律出红（没有名单兜底）。"""
        body = "读数落 `_rigcheck/reports/gone.json`，结论见此。\n"
        rel = self._doc("100-ah.md", body)
        self.assertIn("gone.json", self._dead(rel, body))


class DocNumberRefTest(unittest.TestCase):
    """R38-F26 回归钉：4 位编号（docs/1000+）的引用必须被认出来。

    旧正则 `\\d{3}` 只收三位 ⇒ 36 处 `docs/1001` 之类的裸引用**从不被检查**，
    文档被删也不会红。放宽到 `\\d{3}` 或 `1\\d{3}`（不认 2026-12-01 这类日期、
    不认 8123 这类端口号）。
    """

    def test_four_digit_tokens_recognized(self):
        body = "见 `1001` 与 `1001-multi_outfit_delivery_schema_2026-12-01.md`。"
        toks = [m.group(1) for m in docs_lint.RE_REF_BT.finditer(body)]
        self.assertIn("1001", toks)
        self.assertIn("1001-multi_outfit_delivery_schema_2026-12-01.md", toks)

    def test_date_and_port_not_mistaken_for_doc_numbers(self):
        body = "端口 `8123`；日期 `2026-12-01`；另一个 `2026-12-01b`。"
        toks = [m.group(1) for m in docs_lint.RE_REF_BT.finditer(body)]
        self.assertEqual([], toks)

    def test_resolve_four_digit_and_section_suffix(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "1001-foo_bar.md").write_text("# x\n", encoding="utf-8")
            idx = docs_lint._doc_index(d)
            self.assertEqual(docs_lint._resolve("1001", idx), "1001-foo_bar.md")
            self.assertEqual(docs_lint._resolve("1001-S2", idx), "1001-foo_bar.md")
            self.assertIsNone(docs_lint._resolve("1009", idx))


class EvidenceCitedInEntriesTest(unittest.TestCase):
    """⑦ 提醒「证据件被现役入口点名」的匹配口径（2026-12-17 收窄）：只认文档引用，不认正文裸数字。"""

    def test_real_ref_styles_hit(self):
        for ent, num in (
            ("见 docs/1003 说明", "1003"),
            ("判据在 `1031` 里", "1031"),
            ("`1003-part_split_bind_guide_2026-12-02.md` 有表", "1003"),
            ("`755 小春换 Tripo`", "755"),
            ("读 712 §落地四", "712"),
            ("《1141》", "1141"),
            ("（1022）", "1022"),
            ("见 127 的判据", "127"),
            ("见 `docs/001 / 119 / 712`", "712"),
        ):
            self.assertTrue(docs_lint._cited_as_doc(ent, num), (ent, num))

    def test_bare_numbers_do_not_hit(self):
        for ent, num in (
            ("分辨率 1024×1024，约 0.6 MB", "1024"),
            ("DeepSeek 娘（1051 mm）", "1051"),
            ("约 100% 的件", "100"),
            ("2026-12-17 收口", "2026"),
            ("- 001–099 核心手册冻结区（3 篇）", "3"),
            ("| 148 件 HEAT ok 148 |", "148"),
        ):
            self.assertFalse(docs_lint._cited_as_doc(ent, num), (ent, num))

    def test_date_named_docs_skipped_and_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            docs = Path(d)
            (docs / "2026-12-15-asset_acceptance_matrix.md").write_text(
                "# x\n\n> 一句话：x\n> 服役：证据\n> 来源：x\n> 状态：x\n", encoding="utf-8")
            (docs / "1003-x.md").write_text(
                "# x\n\n> 一句话：x\n> 服役：证据\n> 来源：x\n> 状态：x\n", encoding="utf-8")
            (docs / "1022-y.md").write_text(
                "# x\n\n> 一句话：x\n> 服役：现役\n> 来源：x\n> 状态：x\n", encoding="utf-8")
            got = docs_lint._evidence_cited_in_entries("2026-12-17 见 docs/1003、docs/1003 与 docs/1022", docs)
            self.assertEqual(got, ["1003"])


if __name__ == "__main__":
    unittest.main()
