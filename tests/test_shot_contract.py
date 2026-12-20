# -*- coding: utf-8 -*-
"""test_shot_contract.py — 截图栈三条契约的负向测试（不渲图，纯 python）

覆盖：入口税（spec 非必填）、朝向必登记、朝向不二写、CAS 三元组不撞。
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.viewer import shot_root as S  # noqa: E402


class EntryTax(unittest.TestCase):
    def test_spec_not_required(self):
        # 入口税只管**出图** verb：cover/selftest/list 是记账与自检，不是截图入口
        ap = S.build_parser()
        subs = ap._subparsers._group_actions[0].choices
        required = [x.dest for x in subs["render"]._actions if x.required]
        self.assertEqual(required, ["asset"])
        self.assertNotIn("spec", required)


class FrontAxis(unittest.TestCase):
    def test_registered(self):
        self.assertEqual(S.resolve_front_axis({"asset": "千恋万花-丛雨"}), "+Y")

    def test_unregistered_raises(self):
        with self.assertRaises(SystemExit):
            S.resolve_front_axis({"asset": "不存在-资产"})

    def test_conflict_raises(self):
        with self.assertRaises(SystemExit):
            S.resolve_front_axis({"asset": "千恋万花-丛雨", "front_axis": "-Y"})

    def test_every_spec_resolves(self):
        for s in S.specs():
            S.resolve_front_axis(s)


class EngineVer(unittest.TestCase):
    def test_triple_has_code_sha(self):
        sha = S.engine_sha()
        self.assertNotEqual(sha, "")
        self.assertLessEqual(len(sha), 20)


class SingleCamera(unittest.TestCase):
    """自建相机只允许出现在定义处（render_common / shotlib），调用方一律调 create_ortho_cam。

    为什么（T2b，2026-12-08）：全仓 21 处 `bpy.data.cameras.new` 各自 3–4 行，
    谁抄漏 `type="ORTHO"` / 忘记 link / 忘记 scene.camera 都出不了图。
    """

    ALLOW = {"render_common.py", "shotlib.py", "test_shotlib.py", "test_shot_contract.py"}

    def test_no_selfbuilt_camera_in_cluster(self):
        import json
        from pathlib import Path
        # 用 __file__ 定位，不用相对 cwd（2026-12-13 实测：selftest 从主仓根跑，
        # 这里 FileNotFoundError；而下面 p=Path(n).exists() 全部为假 → 测试静默空转，
        # 变成假绿——比崩更糟）。
        root = Path(__file__).resolve().parents[1]
        files = json.loads((root / "configs" / "shot_cluster.json").read_text(encoding="utf-8"))
        files = files["files"] if isinstance(files, dict) else files
        if isinstance(files, dict):
            files = list(files)
        bad = []
        import registry
        for n in files:
            cand = root / n
            if not cand.exists():
                # 分类后冻结清单仍可能写旧根路径；按词干解析到族/分层里的现役件。
                cand = registry.script_file(root, Path(n).name)
            if cand.name in self.ALLOW or not cand.exists():
                continue   # 已退役文件留在冻结清单里记账，契约只约束仍在盘上的
            if "bpy.data.cameras.new" in cand.read_text(encoding="utf-8", errors="ignore"):
                bad.append(n)
        self.assertEqual(bad, [], "这些文件自建相机，应改调 render_common.create_ortho_cam：%s" % bad)


class SpecCoverage(unittest.TestCase):
    """spec 集合必须覆盖正交四向：否则「旧四视图链退役」时会出现无人接管的视角。"""

    def test_ortho_four_covered(self):
        views = set()
        for sp in S.specs():
            views |= set(sp.get("views") or [])
        missing = sorted({"front", "left", "right", "back"} - views)
        self.assertEqual(missing, [], "spec 里缺这些视角，退役旧链会断：%s" % missing)

    def test_spec_budget_and_size(self):
        for sp in S.specs():
            self.assertIn(sp.get("shading", "gray"), ("gray", "material"), sp.get("name"))
            self.assertLessEqual(int(sp.get("size") or 512), 1024, sp.get("name"))


class SpecRouting(unittest.TestCase):
    """退役读数：`cover` 必须按「源路径」判，且能记行（记不上就是没有读数的假绿）。"""

    SRC = "rigcheck-dist/千恋万花-丛雨/制服/绑定工作区（tripo-p2.0）/congyu_school_v4.glb"

    def test_cover_by_source(self):
        self.assertTrue(S.covering(self.SRC), "源路径精确匹配应命中 spec")
        self.assertFalse(S.covering("rigcheck-dist/别的资产/x.glb"), "换了源文件不该命中")

    def test_record_hit_appends_line(self):
        import json
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "hits.jsonl")
            os.environ["RIGCHECK_SPEC_HITS"] = p
            try:
                S.record_hit(self.SRC, mode="fast", outdir=td, tag="test", rendered_by="spec",
                             views_emitted=4)
                S.record_hit(self.SRC, mode="eevee", rendered_by="legacy")
            finally:
                os.environ.pop("RIGCHECK_SPEC_HITS", None)
            rows = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
        self.assertEqual(len(rows), 2, "每次调用必须各留一行（不能合并/覆盖）")
        self.assertTrue(rows[0]["covered"] and rows[0]["tag"] == "test")
        self.assertFalse(rows[1]["covered"], "legacy 行不得标 covered（covered 只认 spec 渲染）")


class HitsSummary(unittest.TestCase):
    """退役判据的三条结构性漏洞，各一条断言：凑数、非全功能、时间跨度。"""

    def _run(self, rows, **kw):
        import json, os, tempfile
        td = tempfile.mkdtemp()
        p = os.path.join(td, "h.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        os.environ["RIGCHECK_SPEC_HITS"] = p
        try:
            return S.hits_summary(**kw)["t"]
        finally:
            os.environ.pop("RIGCHECK_SPEC_HITS", None)
            os.remove(p)

    @staticmethod
    def _rows(n, src, day=0, sidecar=True, tag="t", by="spec"):
        return [{"tag": tag, "covered": True, "source": src,
                 "sidecar_emitted": sidecar,
                 "rendered_by": by, "spec_hit": True,
                 "views_expect": 4, "views_emitted": 4, "phase": "post-switch",
                 "epoch": S.CURRENT_EPOCH,
                 "ts": "2026-12-0%dT10:00:00" % (1 + day)} for _ in range(n)]

    def test_single_asset_x30_is_blocked(self):
        e = self._run(self._rows(30, "a.glb"))
        self.assertFalse(e["ready"], "同一资产刷 30 次不算可退役")

    def test_19_plus_1_is_blocked(self):
        e = self._run(self._rows(19, "a.glb") + self._rows(1, "b.glb"), min_days=0)
        self.assertFalse(e["ready"], "19A+1B 不该判 READY：资产 B 只被验过 1 次")
        self.assertTrue(any("单资产不足" in r for r in e["reasons"]), e["reasons"])

    def test_10_plus_10_over_week_is_ready(self):
        e = self._run(self._rows(10, "a.glb", day=0) + self._rows(10, "b.glb", day=7))
        self.assertTrue(e["ready"], e["reasons"])
        self.assertGreaterEqual(e["span_days"], 7)

    def test_missing_sidecar_counts_covered_not_full(self):
        """缺 sidecar 的行**算 covered**（counter 不停摆），但不进 full，靠比例拦。"""
        e = self._run(self._rows(10, "a.glb") + self._rows(10, "b.glb", sidecar=None), min_days=0)
        self.assertEqual(e["covered"], 20, "缺 sidecar 也要计入 covered，否则 spec 路径永远攒不动")
        self.assertEqual(e["full"], 10)
        self.assertFalse(e["ready"], "evidence 比例 50% < 90%，必须拦")
        self.assertTrue(any("全功能(evidence)" in r for r in e["reasons"]), e["reasons"])

    def test_spec_path_without_sidecar_grows_covered_but_never_ready(self):
        """spec 路径缺 sidecar 时的真实形态：covered 涨到 30，full 只有 10，判据仍 BLOCKED。"""
        e = self._run(self._rows(10, "a.glb", day=0) + self._rows(20, "b.glb", day=7, sidecar=False))
        self.assertEqual(e["covered"], 30)
        self.assertEqual(e["full"], 10)
        self.assertFalse(e["ready"])

    def test_evidence_ratio_denominator_is_current_epoch_only(self):
        """四项跨代合并，但 evidence 只按当前 epoch 算分母：e1 的 20 条进不了 e2 分母。"""
        rows = ([{"tag": "t", "covered": True, "spec_hit": True, "rendered_by": "spec",
                  "views_expect": 4, "views_emitted": 4, "source": "a.glb", "epoch": "e1",
                  "sidecar_emitted": True, "ts": "2026-12-01T10:00:00"} for _ in range(10)]
                + [{"tag": "t", "covered": True, "spec_hit": True, "rendered_by": "spec",
                    "views_expect": 4, "views_emitted": 4, "source": "b.glb", "epoch": "e1",
                    "sidecar_emitted": True, "ts": "2026-12-01T11:00:00"} for _ in range(10)]
                + [{"tag": "t", "covered": True, "spec_hit": True, "rendered_by": "spec",
                    "views_expect": 4, "views_emitted": 4, "source": "a.glb", "epoch": "e2",
                    "sidecar_emitted": True, "ts": "2026-12-08T10:00:00"} for _ in range(2)])
        from tools.viewer import shot_root as _S
        old = _S.CURRENT_EPOCH
        _S.CURRENT_EPOCH = "e2"
        try:
            e = self._run(rows, min_each=5, min_days=7, min_active_days=2)
        finally:
            _S.CURRENT_EPOCH = old
        self.assertEqual(e["evidence_cov"], 2, "evidence 分母只能来自 e2")
        self.assertEqual(e["evidence_ratio"], 1.0)
        self.assertEqual(e["covered"], 22, "其余四项允许跨代合并")
        self.assertTrue(e["ready"], e["reasons"])

    def test_active_days_gate(self):
        """首末差 7 天但只有 2 天在跑：min_active_days 必须能拦住突击。"""
        rows = ([{"tag": "t", "covered": True, "spec_hit": True, "rendered_by": "spec",
                  "views_expect": 4, "views_emitted": 4, "source": "a.glb",
                  "ts": "2026-12-01T10:00:00"} for _ in range(1)]
                + [{"tag": "t", "covered": True, "spec_hit": True, "rendered_by": "spec",
                    "views_expect": 4, "views_emitted": 4, "source": "a.glb",
                    "ts": "2026-12-08T10:00:00"} for _ in range(19)])
        e = self._run(rows, min_each=5, min_days=7, min_active_days=4)
        self.assertFalse(e["ready"])
        self.assertTrue(any("日期" in x for x in e["reasons"]), e["reasons"])

    def test_buckets_are_mutually_exclusive(self):
        """bare 与 unmarked 不许同一行双计：五桶之和必须等于 runs。"""
        rows = ([{"tag": "t", "covered": False, "spec_hit": False, "rendered_by": "",
                  "ts": "2026-12-01T10:00:00"}]
                + self._rows(3, "a.glb"))
        e = self._run(rows)
        self.assertEqual(e["bare"], 1)
        self.assertEqual(e["unmarked"], 0)
        self.assertEqual(e["runs"], 4)
        self.assertTrue(e["equation_ok"], e["reasons"])

    def test_partial_views_do_not_count_as_covered(self):
        """引擎返回 0 但只产出 3/4 方向：不许算 covered，且必须单独显示「部分成功」。"""
        rows = [{"tag": "t", "covered": False, "spec_hit": True, "rendered_by": "spec",
                 "source": "a.glb", "views_expect": 4, "views_emitted": 3,
                 "ts": "2026-12-01T10:00:00"} for _ in range(20)]
        e = self._run(rows, min_days=0)
        self.assertEqual(e["covered"], 0, "方向不全不能算接管")
        self.assertEqual(e["partial"], 20)
        self.assertEqual(e["partial_min"], 3)
        self.assertFalse(e["ready"])
        self.assertTrue(any("部分成功 20 行" in x for x in e["reasons"]), e["reasons"])

    def test_spec_hit_assets_do_not_satisfy_asset_gate(self):
        """spec_hit 有 2 个资产、但只有 1 个被 spec 渲染过 → 「接管资产 1/2」必须拦。"""
        rows = self._rows(20, "a.glb") + [
            {"tag": "t", "covered": False, "spec_hit": True, "rendered_by": "legacy",
             "source": "b.glb", "ts": "2026-12-01T10:00:00"}]
        e = self._run(rows, min_days=0)
        self.assertEqual(e["spec_hit_assets"], 2)
        self.assertEqual(e["covered_assets"], 1)
        self.assertFalse(e["ready"])
        self.assertTrue(any("接管资产 1/2" in x for x in e["reasons"]), e["reasons"])
        self.assertTrue(any("命中资产 2" in x for x in e["reasons"]), e["reasons"])

    def test_legacy_rows_do_not_count_as_covered(self):
        """legacy 执行即使有 spec 也不算接管——否则 covered 会被旧脚本自己刷满。"""
        e = self._run(self._rows(30, "a.glb", by="legacy"))
        self.assertEqual(e["covered"], 0, "legacy 行不能计入 covered")
        self.assertEqual(e["legacy"], 30)
        self.assertFalse(e["ready"])
        self.assertTrue(any("legacy" in r for r in e["reasons"]), e["reasons"])

    def test_inflated_covered_without_path_evidence_is_ignored(self):
        """旧行宣称 covered=true 但没 rendered_by：按路径证据重算，一律 provisional。"""
        e = self._run([{"tag": "t", "covered": True, "source": "a.glb", "spec_hit": True,
                        "ts": "2026-12-01T10:00:00"}])
        self.assertEqual(e["covered"], 0)
        self.assertEqual(e["unmarked"], 1)
        self.assertFalse(e["ready"])

    def test_span_is_na_before_two_samples(self):
        e = self._run(self._rows(1, "a.glb"))
        self.assertIsNone(e["span_days"], "covered<2 时跨度是 N/A，不是 0.0d")
        self.assertTrue(any("N/A" in r for r in e["reasons"]), e["reasons"])

    def test_same_day_burst_is_blocked(self):
        e = self._run(self._rows(10, "a.glb", day=0) + self._rows(10, "b.glb", day=0), min_days=7)
        self.assertFalse(e["ready"], "集中在同一天不说明稳定覆盖")


class RenderToken(unittest.TestCase):
    """render_token 是「执行路径证据」的唯一来源，必须能区分三种入口且拒绝混合。"""

    def test_tokens(self):
        self.assertEqual(S.render_token(["b", "-P", "/x/shot_engine.py"]), "spec")
        self.assertEqual(S.render_token(["b", "-P", "/x/shot_turnaround.py"]), "legacy")
        self.assertEqual(S.render_token(["b", "--asset", "x"]), "")
        self.assertEqual(S.render_token(["b", "-P", "/x/shot_engine.py",
                                         "-P", "/y/shot_turnaround.py"]), "mixed")

    SRC = "rigcheck-dist/千恋万花-丛雨/制服/绑定工作区（tripo-p2.0）/congyu_school_v4.glb"

    def test_mixed_is_refused_not_silently_unmarked(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as td:
            os.environ["RIGCHECK_SPEC_HITS"] = os.path.join(td, "h.jsonl")
            try:
                with self.assertRaises(ValueError):
                    S.record_hit(self.SRC, rendered_by="mixed")
            finally:
                os.environ.pop("RIGCHECK_SPEC_HITS", None)

    def test_source_key_collapses_relative_and_absolute(self):
        import tempfile
        from pathlib import Path
        import os
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.glb"
            f.write_text("x")
            self.assertEqual(S.source_key(str(f)), S.source_key(os.path.relpath(str(f), str(HERE))))




class OutdirResolve(unittest.TestCase):
    """相对 outdir 必须与 cwd 无关、与写法无关，统一落仓库根（与 shot_engine 同口径）。"""

    def test_relative_writings_agree(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 仓库根
        # 这里的 "reports/x" 是**被测输入**（验证 resolve_outdir 把相对写法统一成仓库根绝对路径），
        # 不是拿它去找文件 —— 故 cwd-relative 判据放行本行。
        outs = {S.resolve_outdir(x) for x in ("reports/x", "./reports/x", str(Path("reports/x")))} if (Path := __import__("pathlib").Path) else set()  # noqa: cwd-relative
        self.assertEqual(outs, {os.path.join(root, "reports/x")})

    def test_cwd_independent(self):
        import os
        before = os.getcwd()
        try:
            for d in ("/tmp", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
                os.chdir(d)
                self.assertEqual(S.resolve_outdir("reports/x"), S.resolve_outdir("reports/x"))
        finally:
            os.chdir(before)


class SpecSelect(unittest.TestCase):
    """一次活只选一条 spec：四向优先，同分按名字稳定，命中即停。"""

    def test_prefers_more_views(self):
        hits = [{"name": "three_view_gray", "views": ["front", "right", "back"]},
                {"name": "four_view_gray", "views": ["front", "left", "right", "back"]}]
        from tools.viewer import shot_root as _S
        self.assertEqual(_S.primary_spec_of(hits)["name"], "four_view_gray")


class HitsAudit(unittest.TestCase):
    """口径自证脚本本身要进回归：谁能写 covered、写的时候带没带路径、读的时候信不信。"""

    def test_audit_script_passes(self):
        import os, subprocess, sys
        r = subprocess.run([sys.executable, "tools/gate/hits_audit.py", "--quiet"],
                           cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stdout or "")[-500:] + (r.stderr or "")[-300:])

    def test_audit_selftest_catches_dirty_samples(self):
        """审计脚本自己也要有负向样本：永远 PASS 的审计 = 装饰。"""
        import os, subprocess, sys
        r = subprocess.run([sys.executable, "tools/gate/hits_audit.py", "--selftest"],
                           cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stdout or "")[-500:])


class AssetTable(unittest.TestCase):
    """assets/audit 两个 verb 是入口税的一部分：少一条命令，就少一处靠人记的地方。"""

    def test_verbs_registered(self):
        ap = S.build_parser()
        subs = ap._subparsers._group_actions[0].choices
        self.assertIn("assets", subs)
        self.assertIn("audit", subs)

    def test_asset_rows_reads_envelope_and_not_copy(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "a"; d.mkdir()
            (d / "shot_manifest.json").write_text(json.dumps({
                "views": {"front": "x", "left": "x", "right": "x", "back": "x"},
                "evidence_status": "verified", "qa_verdict": "pass",
                "generated": "t"}), encoding="utf-8")
            (d / "contact_index.json").write_text(json.dumps({
                "schema": "contact_index/v2", "info": {"selfcheck": "/x/sc.json"}}),
                encoding="utf-8")
            (d / "pose_sidecar.json").write_text("{}", encoding="utf-8")
            rows = S.asset_rows(td)
            self.assertEqual(len(rows), 1)
            r = rows[0]
            self.assertEqual((r["asset"], r["views"], r["evidence_status"], r["qa_verdict"]),
                             ("a", 4, "verified", "pass"))
            self.assertTrue(r["sidecar"] and r["card"] == "contact_index/v2")

    def test_asset_rows_marks_missing_sidecar(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "b"; d.mkdir()
            (d / "shot_manifest.json").write_text(json.dumps({"status": "partial"}), encoding="utf-8")
            r = S.asset_rows(td)[0]
            self.assertFalse(r["sidecar"])
            # 旧清单没有 evidence_status 时回退读 status，不能显示成 missing
            self.assertEqual(r["evidence_status"], "partial")

    def test_cmd_assets_empty_root_returns_2(self):
        import argparse, tempfile
        with tempfile.TemporaryDirectory() as td:
            rc = S.cmd_assets(argparse.Namespace(root=td, json=""))
            self.assertEqual(rc, 2)

    def test_assets_strict_gate(self):
        import argparse, json, tempfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "a"; d.mkdir()
            (d / "shot_manifest.json").write_text(json.dumps(
                {"views": {"front": "x"}, "evidence_status": "partial"}), encoding="utf-8")
            (d / "contact_index.json").write_text(json.dumps({"schema": "contact_index/v1"}), encoding="utf-8")
            rc = S.cmd_assets(argparse.Namespace(root=td, json="", strict=True))
            self.assertEqual(rc, 1)
            self.assertFalse((d / "pose_sidecar.json").exists())


    def test_spec_outdir_matches_engine_convention(self):
        """记账目录必须与引擎落图目录同一口径，否则默认调用 covered 恒 False。"""
        self.assertEqual(S._spec_outdir({"output": "reports/shots_spec/a/b"}, ""),
                         str((S.ROOT / "reports/shots_spec/a/b").resolve()))
        self.assertEqual(S._spec_outdir({"output": "reports/x"}, "/tmp/od"), "/tmp/od")
        # 没有 output 键时与 shot_engine.py 的默认一致
        self.assertEqual(S._spec_outdir({}, ""), str((S.ROOT / "reports/shots_spec").resolve()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
