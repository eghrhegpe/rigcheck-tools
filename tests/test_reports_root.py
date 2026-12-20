"""test_reports_root.py — reports 根与资产根分离：换根不换结果（2026-12-04 六仓分治）。

真树踩坑：`scan_tree` 把资产目录从主仓根挪进 `rigcheck-assets/` 后，传给 `scan_asset`
的 `root` 变成资产子仓根；而 reports 只住主仓 `_rigcheck/reports/`。旧代码用
`root / "_rigcheck" / "reports" / "uv" / <资产>` 拼路径 → 磁盘 146 份读数全数成 0，
viewer 把 UV / 贴图页整页置灰，且全程无一处报错。

本件钉三件事：
  1. 单源 `reports_root()` 指向工具仓，不随资产根漂；
  2. 从枢纽根与资产子仓根扫同一份资产，`uv_reports` 必须一致且非零（换根不换结果）；
  3. 权威根无读数但别的根有 → 打 `UV_REPORTS_PATH_MISMATCH`，错位不再静默。
另钉 variant_scan / variant_select：换资产根后 parts/uv/selection 仍落工具仓。

跑法：python _rigcheck\\run.py selftest --only reports_root
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402
from infrastructure.registry import status_scan    # noqa: E402

ASSET = "测试资产"


def _asset_json(parent: Path) -> Path:
    """造一个最小资产目录（asset.json 即 `_is_asset_dir` 的硬信号）。"""
    a = parent / ASSET
    a.mkdir(parents=True, exist_ok=True)
    (a / "asset.json").write_text(json.dumps({
        "asset": "t", "status": "S5",
        "files": {"glb": f"{ASSET}/绑定成品/v1.glb"},
    }, ensure_ascii=False), encoding="utf-8")
    return a


def _uv_json(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "a_uv.json").write_text(
        json.dumps({"tool": "glb_uv_peek", "islands": 12}), encoding="utf-8")


def _codes(doc: dict) -> list[str]:
    return [f["code"] for a in doc["assets"] for f in a["flags"]]


class T1_单源指向工具仓(unittest.TestCase):
    def test_reports_root_default_is_tool_repo(self):
        import paths_hash
        real_tool = Path(paths_hash.__file__).resolve().parent
        self.assertEqual(rigcheck_util.tool_repo_root().resolve(), real_tool)
        self.assertEqual(rigcheck_util.reports_root(), real_tool / "reports")

    def test_reports_root_accepts_injected_tool_root(self):
        self.assertEqual(rigcheck_util.reports_root(Path("/tmp/tool")),
                         Path("/tmp/tool") / "_rigcheck" / "reports")

    def test_no_bare_reports_join_in_consumers(self):
        """除错位哨兵的反查外，非 util 模块不许再按任意根拼 reports。

        docs/753：A 档 6 个生产模块曾按 `传入root / "_rigcheck" / "reports"` 拼，
        主仓根恰好对、资产根/成品根静默读空（magnitude 实测 44→0）。
        """
        offenders = []
        consumers = ("infrastructure/registry/status_scan.py", "variant/variant_scan.py", "variant/variant_select.py",
                     "infrastructure/docs/docs_lint.py", "toollint.py", "infrastructure/reports/critique_log.py",
                     "infrastructure/reports/dead_evidence_report.py", "infrastructure/docs/docgen.py", "infrastructure/reports/magnitude.py")
        for name in consumers:
            for ln in (HERE / name).read_text(encoding="utf-8").splitlines():
                if ('root / "_rigcheck" / "reports"' in ln
                        and "stray" not in ln and "单仓布局" not in ln):
                    offenders.append(f"{name}: {ln.strip()}")
        self.assertEqual(offenders, [], f"还在裸拼 reports 路径：{offenders}")

    def test_migrated_consumers_use_reports_root(self):
        """本批已收口的消费者不得再按 HERE 拼 reports（含 os.path.join 形式）。"""
        files = (
            "run.py", "tools/viewer/viewer_serve.py", "shot_root.py", "guard.py",
            "status_schema.py", "intake_watch.py", "tools/gate/gate_snapshot.py",
            "tools/gate/gate_snap.py", "tools/gate/verdict_audit.py",
            "tex/tex_sources.py", "tools/rig/p1_report.py", "tools/rig/unify.py",
            "diagnostics/probes/capability_scan.py", "diagnostics/probes/criterion_probe.py",
            "e1_synthetic_test.py", "home_shot.py", "cdp_harness.py", "infrastructure/registry/refgraph.py",
            "infrastructure/registry/tool_registry.py", "pmx/pmx_band_run.py",
            "pmx/pmx_band_summary.py", "pmx/pmx_joint_band_summary.py",
            "diagnostics/probes/probe_batch7_equiv.py", "render_registry_check.py", "sheet_usage.py",
            "shot/shot_batch_backfill.py", "shot/shot_hot_sidecar_backfill.py",
            "shot/shot_shadow.py", "tools/asset/genintake.py", "tools/gate/dimension_check.py",
            "tools/gate/discrim_power.py", "tools/gate/tab_insights_check.py",
            "tools/gate/v3d_check.py", "tools/gate/vmode_check.py",
            "tools/gate/vtabs_config_check.py", "tools/part/parts_tab_check.py",
            "tools/viewer/loc_budget.py", "tools/uv/uv_hot_check.py",
            "variant/variant_redesign_check.py", "variant/variant_selection_check.py",
            "tools/viewer/viewer_contract_check.py", "tools/weight/weight_joint_band_probe.py",
            "anim/anim_check.py", "anim/anim_nla_diag.py", "shot/shot_base.py",
            "infrastructure/inventory/script_snapshot.py", "diagnostics/probes/limb_probe.py",
            "bind/bind_gate.py", "tools/glb/glb_gate.py", "tools/rig/rig_task.py", "deliver/deliver_snapshot.py",
            "tex/tex_normalize.py", "status_scan.py", "run.py", "tools/rig/verdict_plan.py",
            "tools/uv/outfit_scope.py", "infrastructure/inventory/script_audit.py",
        )
        import registry
        offenders = []
        for name in files:
            p = registry.script_file(HERE, name)
            self.assertTrue(p.is_file(), f"路径已迁移（用 registry 解析）：{name}")
            for no, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if "HERE" in ln and '"reports"' in ln and not ln.lstrip().startswith("#"):
                    offenders.append(f"{name}:{no}: {ln.strip()}")
        self.assertEqual(offenders, [], f"迁移过的消费者又回到 HERE/reports：{offenders}")


class T2_换根不换结果(unittest.TestCase):
    """枢纽根 `status .` 与叶子仓 `status rigcheck-assets` 必须看到同一份读数。"""

    def test_hub_and_leaf_root_see_same_uv_count(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tool = base / "hub"                 # 工具仓根（同时是枢纽根）
            leaf = tool / "rigcheck-assets"     # 资产子仓根
            _asset_json(leaf)
            _uv_json(tool / "_rigcheck" / "reports" / "uv" / ASSET)

            hub_doc = status_scan.scan_tree(tool, invar=False, tool_root=tool)
            leaf_doc = status_scan.scan_tree(leaf, invar=False, tool_root=tool)

            for name, doc in (("枢纽根", hub_doc), ("资产子仓根", leaf_doc)):
                self.assertEqual(len(doc["assets"]), 1, f"{name} 没扫到资产")
                a = doc["assets"][0]
                self.assertEqual(a["uv_reports"], 1, f"{name} 的 UV 读数被数丢了")
                self.assertNotIn("UV_REPORTS_PATH_MISMATCH", _codes(doc))


class T3_错位不静默(unittest.TestCase):
    """权威根无读数、资产根下有 → 报黄，把「路径错」从「数据空」里分出来。"""

    def test_uv_under_asset_root_flags_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tool = base / "tool"
            leaf = base / "rigcheck-assets"
            _asset_json(leaf)
            # 读数错落在资产根自己拼的 _rigcheck/reports/uv 下（六仓分治前的老写法）
            _uv_json(leaf / "_rigcheck" / "reports" / "uv" / ASSET)

            doc = status_scan.scan_tree(leaf, invar=False, tool_root=tool)
            rec = doc["assets"][0]
            self.assertEqual(rec["uv_reports"], 0)
            self.assertIn("UV_REPORTS_PATH_MISMATCH", _codes(doc))
            self.assertIn("_rigcheck/reports/uv",
                          next(f["msg"] for f in rec["flags"]
                               if f["code"] == "UV_REPORTS_PATH_MISMATCH"))

    def test_genuinely_empty_stays_quiet(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tool = base / "tool"
            leaf = base / "rigcheck-assets"
            _asset_json(leaf)
            doc = status_scan.scan_tree(leaf, invar=False, tool_root=tool)
            self.assertEqual(doc["assets"][0]["uv_reports"], 0)
            self.assertNotIn("UV_REPORTS_PATH_MISMATCH", _codes(doc))


class T4_variant读数不随资产根漂(unittest.TestCase):
    """variant_scan/select 的 root 是资产根；parts/uv/selection 只落工具仓的报告根。"""

    def test_variant_readouts_land_in_tool_root_for_both_asset_roots(self):
        from variant import variant_scan
        from variant import variant_select
        obj = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tool = base / "hub"
            roots = [tool / "rigcheck-assets", tool / "rigcheck-dist"]
            rec = {"dir": ASSET, "files": {}, "model_dirs": [
                {"dir": f"{ASSET}/生成源", "objs": ["x.obj"], "glbs": []}]}
            for root in roots:
                p = root / ASSET / "生成源"
                p.mkdir(parents=True)
                (p / "x.obj").write_text(obj, encoding="utf-8")

            rep = rigcheck_util.reports_root(tool)
            out = variant_scan.scan_asset(roots[0], rec, force=True,
                                          no_diff=True, tool_root=tool)
            self.assertEqual(out["parts"], 1, out)
            for rel in (f"part/{ASSET}/x_parts.json", f"uv/{ASSET}/x_uv.json",
                        f"part/{ASSET}/_selection.json"):
                self.assertTrue((rep / rel).is_file(), f"读数没落工具仓：{rel}")
            for root in roots:
                self.assertFalse((root / "_rigcheck").exists(), "资产根下不该长 reports")

            a = variant_select.build(roots[0], rec, tool_root=tool)
            b = variant_select.build(roots[1], rec, tool_root=tool)
            self.assertIsNotNone(a)
            self.assertIsNotNone(b)
            key = lambda s: [(v["name"], v["rank"], v["source"]) for v in s["variants"]]
            self.assertEqual(key(a), key(b), "换资产根后基准版聚合结果变了")


class T5_G2卡归属带出(unittest.TestCase):
    """S3.5 卡登记的服装带进 status rec，供前端默认落点对齐；死值不许污染。"""

    def _tree(self, td, g2_outfit):
        base = Path(td)
        tool = base / "tool"
        leaf = tool / "rigcheck-assets"
        a = _asset_json(leaf)
        aj = json.loads((a / "asset.json").read_text(encoding="utf-8"))
        aj["files"]["primary_outfit"] = "校服"
        aj["refs"] = {"outfits": {"私服": {}}}
        (a / "asset.json").write_text(json.dumps(aj, ensure_ascii=False), encoding="utf-8")
        (a / "G2贴图观感.json").write_text(json.dumps({
            "schema": "g2-bridge-check/v1", "outfit": g2_outfit,
            "checks": [{"id": "uv_saved", "status": "pass"}],
        }, ensure_ascii=False), encoding="utf-8")
        return tool, leaf

    def test_registered_outfit_is_exposed(self):
        with tempfile.TemporaryDirectory() as td:
            tool, leaf = self._tree(td, "私服")
            rec = status_scan.scan_tree(leaf, invar=False, tool_root=tool)["assets"][0]
            self.assertEqual([o["name"] for o in rec["outfits"]], ["校服", "私服"])
            self.assertEqual(rec.get("g2_outfit"), "私服")

    def test_stale_outfit_is_dropped(self):
        with tempfile.TemporaryDirectory() as td:
            tool, leaf = self._tree(td, "居家服")   # 卡写死旧服装，asset 里没有
            rec = status_scan.scan_tree(leaf, invar=False, tool_root=tool)["assets"][0]
            self.assertNotIn("g2_outfit", rec)

    def test_no_card_stays_absent(self):
        with tempfile.TemporaryDirectory() as td:
            tool = Path(td) / "tool"
            leaf = tool / "rigcheck-assets"
            _asset_json(leaf)
            rec = status_scan.scan_tree(leaf, invar=False, tool_root=tool)["assets"][0]
            self.assertNotIn("g2_outfit", rec)


class T5_A档跨根读数一致(unittest.TestCase):
    """docs/753：magnitude / critique_log / docgen 换根后仍读同一份工具仓。

    自建最小三仓夹具，不依赖主仓里不进库的 asset.json/reports：
    工具仓在 `<hub>/_rigcheck`，资产在 `rigcheck-assets`，账本在 `rigcheck-dist`。
    """

    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.hub = Path(cls._td.name)
        cls.tool = cls.hub / "_rigcheck"
        cls.assets = cls.hub / "rigcheck-assets"
        cls.dist = cls.hub / "rigcheck-dist"
        asset = ASSET
        cls.assets.mkdir(parents=True)
        # 账本权威在成品区（auto_bind_root -> rigcheck-dist）
        da = cls.dist / asset
        da.mkdir(parents=True)
        (da / "asset.json").write_text(json.dumps({
            "asset": asset, "status": "S5",
            "checks": {"deform_probe": {"over_total": 2, "peak_mm": 1.5,
                                        "armature": "arm-test"}},
            "geometry": {"triangles": 100},
        }, ensure_ascii=False), encoding="utf-8")
        # 形变读数落工具仓 reports，供 magnitude.collect 计 n_readings
        rd = cls.tool / "reports" / "deform"
        rd.mkdir(parents=True)
        (rd / f"{asset}_probe.json").write_text(json.dumps({
            "blend": f"{asset}/绑定成品/v1.blend", "armature": "arm-test",
            "generated": "2026-12-01T00:00:00",
            "all_poses": [{"max_mm": 1.2, "gt_edge": 1}],
        }, ensure_ascii=False), encoding="utf-8")
        # UV 普查读数落工具仓 reports/uv，供 docgen 渲染出真实数据行
        ud = cls.tool / "reports" / "uv" / asset
        ud.mkdir(parents=True)
        (ud / "v1_uv.json").write_text(json.dumps({
            "file": "v1.glb", "uv_islands_welded": 12,
            "island_density": {"median": 800}, "rev": 1,
            "materials": "body", "tex_desc": "2048", "vram_mb": 64,
            "verdict_code": "OK",
        }, ensure_ascii=False), encoding="utf-8")
        from infrastructure.reports import magnitude
        cls._mag_n = magnitude.collect(cls.hub).get("n_readings")

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def test_magnitude_read_count_stable_across_roots(self):
        from infrastructure.reports import magnitude
        from unittest import mock
        import paths_hash
        self.assertTrue(self._mag_n and self._mag_n > 0,
                        f"合成工具仓应读到形变读数：{self._mag_n}")
        with mock.patch.object(paths_hash, "REPO_ROOT", self.hub):
            for r in (self.hub, self.assets, self.dist):
                self.assertEqual(magnitude.collect(r).get("n_readings"), self._mag_n)
                self.assertEqual(rigcheck_util.reports_root(rigcheck_util.effective_tool_root(r)).resolve(),
                                 (self.tool / "reports").resolve())

    def test_critique_ledger_root_stable(self):
        from infrastructure.reports import critique_log
        from unittest import mock
        import paths_hash
        want = (self.tool / "reports" / "critique" / "ledger.json").resolve()
        with mock.patch.object(paths_hash, "REPO_ROOT", self.hub):
            for r in (self.hub, self.assets, self.dist):
                self.assertEqual(critique_log.ledger_path(r).resolve(), want)

    def test_docgen_uv_census_renders_from_tool_root(self):
        from infrastructure.docs import docgen
        truth = docgen._truth(self.hub)
        n_lines = len(docgen._render_uv_census(self.hub, truth).splitlines())
        self.assertGreater(n_lines, 2, f"合成工具仓应渲染出 UV 表：{n_lines} 行")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()          # GBK 控制台直跑：断言消息里的 ✓⚠→ 会抛 UnicodeEncodeError（docs/143 #6）
    unittest.main(verbosity=2)
