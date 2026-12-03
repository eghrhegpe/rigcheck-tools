"""test_layout_audit.py — 资产区结构摸底判据的期望值回归（纯 stdlib，2026-12-03）。

盯两件事，判据错的方向各对应一件：

1. **漏报**：结构歪了还报绿，人 / 脚本 / 未来的 AI 继续按歪的树干活。
   → 每条判据一组「该响」用例（A1/A2/B1/B2/B3/B4/C2/D1/E1/E3）。
2. **误报**：每次摸底刷一屏红，就没人再看。
   → 初版 B4 把同目录 `x.blend`+`x.glb` 当成重名，8 个资产全中（实测），
     现改成「同 stem 落 >1 个目录才算歧义」，由 test_b4_dup_only_across_dirs 钉住。
   同理 B2 是**别名缺席**判据而非文件名挑刺：声明了 `outfits_alias` 就必须静音。

另有一条绿基线：目标形态（分层完整 + 别名已声明）必须一条都不报。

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

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import layout_audit as la  # noqa: E402


def _touch(p: Path, data: bytes = b"x") -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def asset(self, name: str, aliases=None) -> Path:
        d = self.root / name
        d.mkdir(parents=True)
        if aliases is not None:
            (d / "asset.json").write_text(
                json.dumps({"outfits_alias": aliases}, ensure_ascii=False), encoding="utf-8")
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
        """目标形态：服装分层 + 生成源在服装下 + 绑定工作区带线名 + 别名已声明"""
        d = self.asset("千恋万花-丛雨", {"校服": "school"})
        _touch(d / "校服" / "参考图" / "立绘.png")
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "congyu_school.glb")
        _touch(d / "校服" / "绑定工作区（tripo-p2.0）" / "congyu_school_v4.glb")
        rec = la.audit_asset(d)
        self.assertEqual(self.codes(rec), set(), rec["issues"])
        self.assertEqual(rec["outfits"], ["校服"])
        self.assertEqual(rec["bind_files"], 1)
        self.assertEqual(rec["gen_in_outfit"], 1)

    def test_main_green_tree_exit_zero(self):
        d = self.asset("某资产", {"常服": "changfu"})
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
        d = self.asset("千恋万花-蕾娜", {})
        _touch(d / "和服" / "参考图" / "a.png")
        _touch(d / "生成源（混元3d-3.0）" / "leina.glb")
        rec = la.audit_asset(d)
        self.assertIn("A2", self.codes(rec))
        self.assertNotIn("C1", self.codes(rec))   # 有服装层 → 报 A2 不报 C1
        self.assertEqual((rec["gen_dirs"], rec["gen_in_outfit"]), (1, 0))

    def test_c1_gen_src_without_outfit_layer(self):
        d = self.asset("扁平资产", {})
        _touch(d / "生成源（tripo3d-p2）" / "a.glb")
        rec = la.audit_asset(d)
        self.assertIn("C1", self.codes(rec))
        self.assertIn("A3", self.codes(rec))


class TestB(_Base):
    def test_b1_flat_bind_dir(self):
        d = self.asset("千恋万花-蕾娜", {"和服": "hefu"})
        _touch(d / "和服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "绑定成品" / "leina_hefu_v1.glb")
        rec = la.audit_asset(d)
        self.assertIn("B1", self.codes(rec))
        self.assertNotIn("B2", self.codes(rec))   # 别名已声明 → 不报

    def test_b2_alias_missing_vs_declared(self):
        d = self.asset("丛雨-无表", {})
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "校服" / "绑定工作区（tripo-p2.0）" / "congyu_school_v4.glb")
        self.assertIn("B2", self.codes(la.audit_asset(d)))

        d2 = self.asset("丛雨-有表", {"校服": "school"})
        _touch(d2 / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d2 / "校服" / "绑定工作区（tripo-p2.0）" / "congyu_school_v4.glb")
        self.assertNotIn("B2", self.codes(la.audit_asset(d2)))

    def test_b2_bad_alias_still_reports(self):
        """声明了别名但件名还是对不上 → 仍要报（别把映射当免检令牌）"""
        d = self.asset("丛雨", {"校服": "school"})
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "校服" / "绑定工作区（tripo-p2.0）" / "ARP绑骨成品.blend")
        self.assertIn("B2", self.codes(la.audit_asset(d)))

    def test_b3_line_missing(self):
        d = self.asset("丛雨", {"校服": "school"})
        _touch(d / "校服" / "生成源（tripo3d-p2）" / "a.glb")
        _touch(d / "校服" / "绑定工作区" / "congyu_school_v4.glb")
        self.assertIn("B3", self.codes(la.audit_asset(d)))
        self.assertEqual(la.line_of("绑定工作区（tripo-p2.0）"), "tripo-p2.0")
        self.assertEqual(la.line_of("绑定工作区"), "")

    def test_b4_dup_only_across_dirs(self):
        """同目录 x.blend + x.glb 是成对件，不许报；跨目录同名才报（初版误报点）"""
        d = self.asset("丛雨", {"校服": "school", "和服": "hefu"})
        one = d / "校服" / "绑定工作区（tripo-p2.0）"
        _touch(one / "congyu_school_v4.blend")
        _touch(one / "congyu_school_v4.glb")
        self.assertNotIn("B4", self.codes(la.audit_asset(d)))

        _touch(d / "和服" / "绑定工作区（tripo-p2.0）" / "congyu_school_v4.glb")
        self.assertIn("B4", self.codes(la.audit_asset(d)))


class TestC2(_Base):
    def test_bind_without_gen(self):
        d = self.asset("莲", {"常服": "lian"})
        _touch(d / "常服" / "绑定工作区（tripo-p2.0）" / "lian_v1.glb")
        self.assertIn("C2", self.codes(la.audit_asset(d)))


class TestD(_Base):
    def test_d1_ref_at_asset(self):
        d = self.asset("碧蓝航线-独角兽", {"幸福乐章": "uni"})
        _touch(d / "参考图" / "a.png")
        _touch(d / "幸福乐章" / "生成源（tripo3d-p2）" / "a.glb")
        self.assertIn("D1", self.codes(la.audit_asset(d)))

    def test_d2_same_name_in_gen_and_bind(self):
        d = self.asset("某资产", {"常服": "changfu"})
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "changfu_v1.glb")
        _touch(d / "常服" / "绑定工作区（tripo-p2.0）" / "changfu_v1.glb")
        self.assertIn("D2", self.codes(la.audit_asset(d)))


class TestE(_Base):
    def test_e1_stray_mesh_at_root(self):
        d = self.asset("某资产", {})
        _touch(d / "某资产.obj")
        self.assertIn("E1", self.codes(la.audit_asset(d)))

    def test_e3_unknown_dir_is_hard(self):
        """认不出的目录 = 真混放：硬，返回 1"""
        d = self.asset("某资产", {"常服": "changfu"})
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "changfu.glb")
        (self.root / "临时试验").mkdir()
        rc, out = self.run_main()
        self.assertEqual(rc, 1, out)
        self.assertIn("认不出的目录", out)
        self.assertIn("临时试验", out)

    def test_e3_meta_dir_is_soft(self):
        """已知元目录（_animlib/docs/…）容忍但要列出来：软，不返回 1"""
        d = self.asset("某资产", {"常服": "changfu"})
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "changfu.glb")
        (self.root / "_animlib").mkdir()
        (self.root / "docs").mkdir()
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        self.assertIn("[soft]", out)
        self.assertIn("_animlib", out)
        self.assertIn("docs", out)


class TestJson(_Base):
    def test_json_payload_shape(self):
        d = self.asset("某资产")          # 不传 aliases = 不写 asset.json，制造 A1 硬问题
        _touch(d / "常服" / "生成源（tripo3d-p2）" / "a.glb")
        out = self.root / "audit.json"
        rc, _ = self.run_main("--json", str(out))
        self.assertEqual(rc, 1)                       # A1 硬
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["root"], str(self.root))
        self.assertEqual(data["assets"][0]["asset"], "某资产")
        for issue in data["assets"][0]["issues"]:
            self.assertTrue({"code", "level", "msg"} <= set(issue))
        self.assertIn("A1", data["tally"])


if __name__ == "__main__":
    try:  # 与 run.py 子进程口径一致（docs/143：GBK 控制台）
        from rigcheck_util import ensure_utf8_stdio
        ensure_utf8_stdio()
    except Exception:
        pass
    unittest.main(verbosity=2)
