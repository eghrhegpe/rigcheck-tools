"""test_layout_audit.py — 资产区结构摸底判据的期望值回归（纯 stdlib，2026-12-03）。

盯两件事，判据错的方向各对应一件：

1. **漏报**：结构歪了还报绿，人 / 脚本 / 未来的 AI 继续按歪的树干活。
   → 每条判据一组「该响」用例（A1/A2/B1/B2/B3/B4/B5/B6/C2/D1/E1/E3）。
2. **误报**：每次摸底刷一屏红，就没人再看。三条实测过的误报都留了钉子：
   - `B4` 初版把同目录 `x.blend`+`x.glb` 当成重名，8 个资产全中；
   - `B2` 初版要求文件名带服装 token，但 9/12 个资产只有一套服装
     （`unicorn_girl_rigged` 本来就没必要写「常服」）→ 单服装改为「唯一服装推断归属」；
   - `B2` 也不该要求人先手写 `outfits_alias`：`files.outfits.<服装>.glb` 指针
     指向 `congyu_school_v4.glb` 本身就是「校服↔school」的证据，直接抽 token 即可。

跑法：python _rigcheck\\run.py selftest --only layout_audit
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.gate import layout_audit as la  # noqa: E402


def _touch(p: Path, data: bytes = b"x") -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def asset(self, name: str, doc=None) -> Path:
        """doc=None → 不写 asset.json（模拟未入库资产）。"""
        d = self.root / name
        d.mkdir(parents=True)
        if doc is not None:
            (d / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return d

    @staticmethod
    def codes(rec) -> set:
        return {i["code"] for i in rec["issues"]}

    def run_main(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = la.main([str(self.root), *args])
        return rc, buf.getvalue()


class TestGreen(_Base):
    def test_clean_layered_asset_is_green(self):
        """目标形态：服装分层 + 生成源在服装下 + 绑定工作区带线名"""
        d = self.asset("千恋万花-丛雨", {})   # 有 asset.json，才可能全绿
        _touch(d / "校服" / "参考图" / "立绘.png")
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "congyu_school.glb")
        _touch(d / "校服" / "绑定工作区（tripo-p2.0）" / "congyu_school_v4.glb")
        rec = la.audit_asset(d)
        self.assertEqual(self.codes(rec), set(), rec["issues"])
        self.assertEqual(rec["outfits"], ["校服"])
        self.assertEqual(rec["bind_files"], 1)

    def test_main_green_tree_exit_zero(self):
        d = self.asset("某资产", {})
        _touch(d / "常服" / "参考图" / "a.png")
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "changfu.glb")
        _touch(d / "常服" / "绑定工作区（tripo-p2.0）" / "changfu_v1.glb")
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        self.assertIn("硬问题 0 条", out)


class TestA(_Base):
    def test_a1_no_asset_json(self):
        d = self.root / "某资产"
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "a.glb")
        rec = la.audit_asset(d)
        self.assertIn("A1", self.codes(rec))
        self.assertEqual([i["level"] for i in rec["issues"] if i["code"] == "A1"], ["hard"])

    def test_a2_gen_src_at_asset_level(self):
        """真树 9/12 个资产是这种：服装层有，生成源却挂在资产级"""
        d = self.asset("千恋万花-蕾娜")
        _touch(d / "和服" / "参考图" / "a.png")
        _touch(d / "生成源（混元3d-3.0）" / "leina.glb")
        rec = la.audit_asset(d)
        self.assertIn("A2", self.codes(rec))
        self.assertNotIn("C1", self.codes(rec))   # 有服装层 → 报 A2 不报 C1
        self.assertEqual((rec["gen_dirs"], rec["gen_in_outfit"]), (1, 0))

    def test_c1_gen_src_without_outfit_layer(self):
        d = self.asset("扁平资产")
        _touch(d / "生成源（tripo3d-p2）" / "a.glb")
        rec = la.audit_asset(d)
        self.assertIn("C1", self.codes(rec))
        self.assertIn("A3", self.codes(rec))


class TestTokens(_Base):
    def test_tokens_derived_from_pointer_not_hand_written(self):
        """指针即证据：校服→congyu_school_v4 → token 里必须有 school"""
        d = self.asset("千恋万花-丛雨", {"files": {"outfits": {
            "校服": {"glb": "千恋万花-丛雨/绑定成品/congyu_school_v4.glb"},
            "神刀服": {"glb": "千恋万花-丛雨/绑定成品/congyu_jindoufu_v4.glb"}}}})
        toks = la.outfit_tokens(d, ["校服", "神刀服"])
        self.assertIn("school", toks["校服"])
        self.assertIn("jindoufu", toks["神刀服"])
        self.assertNotIn("congyu", toks["校服"])      # 角色前缀被共有段减掉
        self.assertNotIn("v4", toks["校服"])          # 版本号不是 token

    def test_stop_tokens_keep_line_words_out(self):
        """阶段/线词不能冒充服装 token：matsuri_casual_tripo → casual，不含 tripo"""
        d = self.asset("千恋万花-常陆茉子", {"files": {"outfits": {
            "忍者服": {"glb": "x/matsuri_ninja_v4_rigged.glb"},
            "休闲服": {"glb": "x/matsuri_casual_tripo.glb"}}}})
        toks = la.outfit_tokens(d, ["忍者服", "休闲服"])
        self.assertIn("ninja", toks["忍者服"])
        self.assertIn("casual", toks["休闲服"])
        self.assertNotIn("tripo", toks["休闲服"])

    def test_explicit_alias_still_accepted(self):
        """显式 outfits_alias 仍可用（指针缺失时的兜底），且能静音归属"""
        d = self.asset("丛雨", {"outfits_alias": {"校服": "school", "神刀服": "jindoufu"}})
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "神刀服" / "生成源（tripo3d-p2）" / "b.glb")
        _touch(d / "绑定成品" / "congyu_school_v4.glb")
        _touch(d / "绑定成品" / "congyu_jindoufu_v4.glb")
        rec = la.audit_asset(d)
        self.assertNotIn("B5", self.codes(rec))
        self.assertEqual(sorted(rec["bind_by_outfit"]), ["校服", "神刀服"])


class TestB(_Base):
    def test_b1_flat_bind_dir(self):
        d = self.asset("千恋万花-蕾娜")
        _touch(d / "和服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "绑定成品" / "leina_hefu_v1.glb")
        rec = la.audit_asset(d)
        self.assertIn("B1", self.codes(rec))

    def test_b2_multi_outfit_without_any_hint(self):
        """多服装 + 指针空 + alias 空 → 真的无从归属（B2），而不是文件名挑刺"""
        d = self.asset("某多服装资产")
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "和服" / "生成源（tripo3d-p2）" / "b.glb")
        _touch(d / "绑定成品" / "x_rigged_v1.glb")
        rec = la.audit_asset(d)
        self.assertIn("B2", self.codes(rec))
        self.assertNotIn("B5", self.codes(rec))     # 二选一，不重复报

    def test_b5_unmatched_goes_to_pending_list(self):
        """丛雨实况：有 school/jindoufu 线索，但 rigged_v2/v3 等历史件无服装 token"""
        d = self.asset("千恋万花-丛雨", {"files": {"outfits": {
            "校服": {"glb": "x/congyu_school_v4.glb"},
            "神刀服": {"glb": "x/congyu_jindoufu_v4.glb"}}}})
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "神刀服" / "生成源（tripo3d-p2）" / "b.glb")
        for f in ("congyu_school_v4.glb", "congyu_jindoufu_v4.glb",
                  "congyu_rigged_v2.glb", "congyu_sym_animated.glb"):
            _touch(d / "绑定成品" / f)
        rec = la.audit_asset(d)
        self.assertIn("B5", self.codes(rec))
        self.assertNotIn("B2", self.codes(rec))
        self.assertEqual(sorted(rec["bind_by_outfit"]), ["校服", "神刀服"])
        self.assertEqual(rec["unmatched"], ["congyu_rigged_v2", "congyu_sym_animated"])

    def test_b5_chinese_tokens_only(self):
        """芳乃实况：指针文件名是中文，能归 2 件，剩余 ASCII 件仍要列出来"""
        d = self.asset("千恋万花-朝武芳乃", {"files": {"outfits": {
            "私服": {"glb": "x/朝武芳乃-私服-v4-4k_rigged.glb"},
            "居家服": {"glb": "x/朝武芳乃-居家服-v4-4k_rigged.glb"}}}})
        _touch(d / "私服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "居家服" / "生成源（tripo3d-p2）" / "b.glb")
        for f in ("朝武芳乃-私服-v4-4k_rigged.glb", "朝武芳乃-居家服-v4-4k_rigged.glb",
                  "fangnai_rigged_tex.glb"):
            _touch(d / "绑定成品" / f)
        rec = la.audit_asset(d)
        self.assertIn("B5", self.codes(rec))
        self.assertEqual(rec["unmatched"], ["fangnai_rigged_tex"])

    def test_single_outfit_inferred_not_reported(self):
        """单服装资产：不写 token 也归得到（莲实况），记 inferred 而非 B5"""
        d = self.asset("莲")
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "绑定成品" / "lian_tri_animated.glb")
        rec = la.audit_asset(d)
        self.assertNotIn("B5", self.codes(rec))
        self.assertNotIn("B2", self.codes(rec))
        self.assertEqual(rec["inferred_outfit"], "常服")
        self.assertEqual(rec["bind_by_outfit"]["常服"], ["lian_tri_animated"])

    def test_b6_ambiguous_two_outfits(self):
        d = self.asset("某资产", {"outfits_alias": {"校服": "school", "和服": "hefu"}})
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "和服" / "生成源（tripo3d-p2）" / "b.glb")
        _touch(d / "绑定成品" / "x_school_hefu_v1.glb")   # 同时命中两套
        self.assertIn("B6", self.codes(la.audit_asset(d)))

    def test_b3_line_missing(self):
        d = self.asset("丛雨")
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "校服" / "绑定工作区" / "congyu_school_v4.glb")
        self.assertIn("B3", self.codes(la.audit_asset(d)))
        self.assertEqual(la.line_of("绑定工作区（tripo-p2.0）"), "tripo-p2.0")
        self.assertEqual(la.line_of("绑定工作区"), "")

    def test_b4_dup_only_across_dirs(self):
        """同目录 x.blend + x.glb 是成对件，不许报；跨目录同名才报（初版误报点）"""
        d = self.asset("丛雨")
        one = d / "校服" / "绑定工作区（tripo-p2.0）"
        _touch(one / "congyu_school_v4.blend")
        _touch(one / "congyu_school_v4.glb")
        self.assertNotIn("B4", self.codes(la.audit_asset(d)))

        _touch(d / "和服" / "绑定工作区（tripo-p2.0）" / "congyu_school_v4.glb")
        self.assertIn("B4", self.codes(la.audit_asset(d)))


class TestC2(_Base):
    def test_bind_without_gen(self):
        d = self.asset("莲")
        _touch(d / "常服" / "绑定工作区（tripo-p2.0）" / "lian_v1.glb")
        self.assertIn("C2", self.codes(la.audit_asset(d)))


class TestD(_Base):
    def test_d1_ref_at_asset(self):
        d = self.asset("碧蓝航线-独角兽")
        _touch(d / "参考图" / "a.png")
        _touch(d / "幸福乐章" / "生成源（tripo3d-p2）" / "a.glb")
        self.assertIn("D1", self.codes(la.audit_asset(d)))

    def test_d2_same_name_in_gen_and_bind(self):
        d = self.asset("某资产")
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "changfu_v1.glb")
        _touch(d / "常服" / "绑定工作区（tripo-p2.0）" / "changfu_v1.glb")
        self.assertIn("D2", self.codes(la.audit_asset(d)))


class TestE(_Base):
    def test_e1_stray_mesh_at_root(self):
        d = self.asset("某资产")
        _touch(d / "某资产.obj")
        self.assertIn("E1", self.codes(la.audit_asset(d)))

    def test_e3_unknown_dir_is_hard(self):
        """认不出的目录 = 真混放：硬，返回 1"""
        d = self.asset("某资产")
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "changfu.glb")
        (self.root / "临时试验").mkdir()
        rc, out = self.run_main()
        self.assertEqual(rc, 1, out)
        self.assertIn("认不出的目录", out)
        self.assertIn("临时试验", out)

    def test_e3_meta_dir_is_soft(self):
        """已知元目录（_animlib/docs/…）容忍但要列出来：软，不返回 1"""
        d = self.asset("某资产", {})
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "changfu.glb")
        (self.root / "_animlib").mkdir()
        (self.root / "docs").mkdir()
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        self.assertIn("[soft]", out)
        self.assertIn("_animlib", out)


class TestJson(_Base):
    def test_json_payload_shape(self):
        d = self.asset("某资产")          # 不写 asset.json → A1 硬问题
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "a.glb")
        out = self.root / "audit.json"
        rc, _ = self.run_main("--json", str(out))
        self.assertEqual(rc, 1)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["root"], str(self.root))
        self.assertEqual(data["assets"][0]["asset"], "某资产")
        for issue in data["assets"][0]["issues"]:
            self.assertTrue({"code", "level", "msg"} <= set(issue))
        self.assertIn("A1", data["tally"])
        self.assertIn("outfit_tokens", data["assets"][0])
        self.assertIn("bind_by_outfit", data["assets"][0])

class TestDefaultDeliver(_Base):
    def test_default_deliver_stem_not_reported_as_b5(self):
        """默认交付件（files.blend/glb 指到的）不该被要求挂服装 token。

        真树误报：丛雨 congyu_sym_animated / 茉子 matsuri_tripo_animated /
        芳乃 fangnai_sym_animated 都进了 B5——可它们就是 files.blend 指的交付件，
        搬走等于让全部指针失效。判据要认这条边界。
        """
        d = self.asset("千恋万花-丛雨", {"files": {
            "blend": "千恋万花-丛雨/绑定成品/congyu_sym_animated.blend",
            "glb": "千恋万花-丛雨/绑定成品/congyu_sym_animated.glb",
            "outfits": {"校服": {"glb": "x/congyu_school_v4.glb"},
                        "神刀服": {"glb": "x/congyu_jindoufu_v4.glb"}}}})
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "神刀服" / "生成源（tripo3d-p2）" / "b.glb")
        for f in ("congyu_school_v4.glb", "congyu_jindoufu_v4.glb",
                  "congyu_rigged_v2.glb", "congyu_sym_animated.glb"):
            _touch(d / "绑定成品" / f)
        rec = la.audit_asset(d)
        self.assertIn("B5", self.codes(rec))
        self.assertEqual(rec["unmatched"], ["congyu_rigged_v2"])
        self.assertEqual(rec["default_stems"], ["congyu_sym_animated"])


if __name__ == "__main__":
    try:  # 与 run.py 子进程口径一致（docs/143：GBK 控制台）
        from rigcheck_util import ensure_utf8_stdio
        ensure_utf8_stdio()
    except Exception:
        pass
    unittest.main(verbosity=2)