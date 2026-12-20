# -*- coding: utf-8 -*-
"""选版分层排名（variant_select）的负控测试。

守的是 2026-12-15 那次改造的四条口径，全部是「反着来就会悄悄出错」的地方：

1. **层序先于单指标**：布线最好的那版（奇异 49）不能因为一个维度漂亮就夺冠——
   P1 深穿差的版本要排在后面，并且冲突要显式写出来（ADR-016 / docs/717）。
2. **缺读数沉底、不冒充**：sidecar 的 src_sha 对不上（源件换了）→ `stale`，
   该层判「无读数」，不许拿旧数字参与排序。
3. **P0 没签收只能说「候选」**：g1gate 里结构层三行没签收时，结论文案必须是
   「候选基准版 …（不构成推荐）」并写原因；三行全 OK 才是「推荐」。
4. **写盘用的是资产记录**：`main --write` 落 `_selection.json` 时，传给 write_selection 的
   必须是资产 rec，不能被循环里的 `grec`（结论对象）顶掉——这处真出过一次 bug，
   症状是 CLI 打印「已落盘 None」。

跑法（本机无 pytest）：
    python _rigcheck/tests/test_variant_select_layers.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
if str(TOOL) not in sys.path:
    sys.path.insert(0, str(TOOL))

from variant import variant_select as V                      # noqa: E402
from rigcheck_util import sha256_of             # noqa: E402

ASSET = "测试资产"
MD = f"{ASSET}/夏日装扮/生成源（test）"


def _parts_json(path, suspect, nm, flip, boundary, comps, sha, rev):
    parts = [{"suspect": "x" if i < suspect else "", "nonmanifold_edges": nm,
              "flip_edges": flip, "boundary_edges": boundary} for i in range(1)]
    if len(parts) == 0:
        parts = [{"suspect": "", "nonmanifold_edges": 0, "flip_edges": 0, "boundary_edges": 0}]
    # aggregate() 求和；把值塞进单件里最直观
    parts[0]["nonmanifold_edges"] = nm
    parts[0]["flip_edges"] = flip
    parts[0]["boundary_edges"] = boundary
    parts[0]["suspect"] = "x" if suspect else ""
    Path(path).write_text(json.dumps({
        "file": str(path).replace("_parts.json", ""), "src_sha": sha,
        "tool_rev": rev, "verts": 100, "faces": 200, "raw_components": comps,
        "parts": parts,
    }, ensure_ascii=False), encoding="utf-8")


class Fixture:
    """一棵最小可跑的选版树：资产根 + 四条读数目录（part/gate/topo/si）。"""

    def __init__(self, tmp: Path, variants):
        self.tmp = tmp
        self.root = tmp / "repo"
        self.tool_root = tmp / "tool"
        self.asset_dir = self.root / ASSET
        (self.asset_dir / "夏日装扮" / "生成源（test）").mkdir(parents=True)
        for sub in ("part", "gate", "topo", "si"):
            (self.tool_root / "_rigcheck" / "reports" / sub / ASSET).mkdir(parents=True)
        from tools.part import part_peek
        self.variants = variants
        self.struct_map = {}          # 结构硬裁（H1/H2/H3）按文件名注入，默认全过
        for v in variants:
            obj = self.asset_dir / "夏日装扮" / "生成源（test）" / v["name"]
            obj.write_text("v 0 0 0\n", encoding="utf-8")
            v["sha"] = sha256_of(obj, short=16)
            v["path"] = obj
            _parts_json(self.reports("part") / (v["stem"] + "_parts.json"),
                        v.get("suspect", 0), v["nonmanifold"], v["flip"], v["boundary"],
                        v.get("comps", 80), v["sha"], part_peek.TOOL_REV)

    def reports(self, sub):
        return self.tool_root / "_rigcheck" / "reports" / sub / ASSET

    def gate(self, v, verdict="BLOCKED", blocked=("SELF_INTERSECT",), struct=("SKIPPED", "UNVERIFIED", "UNVERIFIED")):
        from tools.gate.g1gate import STRUCT_CODES
        checks = [{"code": c, "level": "BLOCKED", "exec": "OK"} for c in blocked]
        for code, ex in zip(STRUCT_CODES, struct):
            checks.append({"code": code, "level": "PASS_WITH_LIMITS", "exec": ex})
        (self.reports("gate") / (v["stem"] + "_g1gate.json")).write_text(json.dumps({
            "file": str(v["path"]), "src_sha": v["sha"], "g1gate_rev": 3,
            "verdict": verdict, "checks": checks,
        }, ensure_ascii=False), encoding="utf-8")

    def topo(self, v, singular, bowtie, flipped, quad_pct=78.0):
        (self.reports("topo") / (v["stem"] + "_topoflow.json")).write_text(json.dumps({
            "file": str(v["path"]), "quad_ratio": quad_pct / 100.0,
            "quad": {"bowtie": bowtie, "flipped": flipped},
            "singular": {"count": singular},
            "density": {"area_ratio_p95": 7.0}, "edge_length_cv": 0.95,
        }, ensure_ascii=False), encoding="utf-8")

    def si(self, v, deep_same, deep_cross, same=2000, cross=5000, sha=None):
        (self.reports("si") / (v["stem"] + "_si_split.json")).write_text(json.dumps({
            "file": str(v["path"]), "tool": "si_split", "rev": 1,
            "src_sha16": sha or v["sha"], "same": same, "cross": cross,
            "deep_same": deep_same, "deep_cross": deep_cross,
        }, ensure_ascii=False), encoding="utf-8")

    def struct(self, v, h1=True, h2=True, h3=True):
        self.struct_map[v["name"]] = {"H1_body_whole": h1, "H2_foot_loose": h2,
                                      "H3_hand_on_body": h3}

    def rec(self):
        return {"dir": ASSET, "model_dirs": [{"dir": MD, "objs": [v["name"] for v in self.variants]}]}

    def build(self):
        """P0 结构硬裁走 g1_pick.structure_of（要真网格），测试里换成注入值。"""
        ok = {"H1_body_whole": True, "H2_foot_loose": True, "H3_hand_on_body": True}
        orig = V.structure_facts
        V.structure_facts = lambda p: dict(self.struct_map.get(Path(p).name, ok))
        try:
            return V.build(self.root, self.rec(), tool_root=self.tool_root)
        finally:
            V.structure_facts = orig


class LayeredRanking(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vsel_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _two(self):
        a = {"name": "A-v1.obj", "stem": "A-v1", "nonmanifold": 300, "flip": 40, "boundary": 3000}
        b = {"name": "B-v1.obj", "stem": "B-v1", "nonmanifold": 310, "flip": 46, "boundary": 2997}
        return Fixture(self.tmp, [a, b]), a, b

    def test_deep_beats_quad(self):
        """P1 深穿先于 P2 布线：布线更好的那版不能因一个维度夺冠。"""
        fx, a, b = self._two()
        # A 布线更好（奇异 40 / 蝶形 16 / 四边 79.5%），B 深穿更少——两个维度各指一方
        fx.topo(a, singular=40, bowtie=16, flipped=10, quad_pct=79.5)
        fx.topo(b, singular=60, bowtie=20, flipped=15, quad_pct=77.0)
        fx.si(a, deep_same=40, deep_cross=60)      # 100 处深穿
        fx.si(b, deep_same=16, deep_cross=18)      # 34 处深穿
        sel = fx.build()
        names = [v["name"] for v in sorted(sel["variants"], key=lambda v: v["rank"])]
        self.assertEqual(names[0], "B-v1.obj")     # 深穿少的赢
        rec = sel["recommendations"][MD]
        self.assertTrue(any("布线拓扑" in c for c in rec["conflicts"]),
                        "布线更优的版本必须在 conflicts 里被点名，不能静默丢掉")

    def test_no_single_metric_crown(self):
        """焊接五项全优但深穿爆炸的版本不许夺冠（旧口径的整版排序就是这么错的）。"""
        fx, a, b = self._two()
        a.update({"nonmanifold": 0, "flip": 0, "suspect": 0, "boundary": 100, "comps": 70})
        fx.si(a, deep_same=200, deep_cross=300)
        fx.si(b, deep_same=10, deep_cross=10)
        sel = fx.build()
        self.assertEqual(sel["recommendations"][MD]["stem"], "B-v1")
        top = [v for v in sel["variants"] if v["name"] == "A-v1.obj"][0]
        self.assertGreater(top["rank"], 1, "旧口径第一的 A 必须掉出榜首")

    def test_stale_sidecar_is_ignored(self):
        """sidecar 的 src_sha 对不上 = 读的是旧件：该层判无读数，不参与排序。"""
        fx, a, b = self._two()
        fx.si(a, deep_same=1, deep_cross=0, sha="0" * 16)   # 假 sha → stale
        fx.si(b, deep_same=90, deep_cross=90)
        sel = fx.build()
        va = [v for v in sel["variants"] if v["name"] == "A-v1.obj"][0]
        self.assertEqual(va.get("si_freshness"), "stale")
        self.assertIsNone(va.get("si_deep_same"), "旧件读数不得进入该版对象")
        self.assertIn("si", va["sidecar_missing"])

    def test_wording_follows_p0(self):
        """结构层未签收 → 只能「候选」；三行全 OK 且无冲突 → 才「推荐」。"""
        fx, a, b = self._two()
        fx.si(a, deep_same=10, deep_cross=10)
        fx.si(b, deep_same=40, deep_cross=40)
        fx.topo(a, 50, 18, 12)
        fx.topo(b, 46, 16, 10)
        fx.gate(a, struct=("SKIPPED", "UNVERIFIED", "UNVERIFIED"))
        fx.gate(b, struct=("SKIPPED", "UNVERIFIED", "UNVERIFIED"))
        rec = fx.build()["recommendations"][MD]
        self.assertEqual(rec["stem"], "A-v1")
        self.assertIn("候选基准版", rec["wording"])
        self.assertTrue(rec["needs_human"])
        self.assertTrue(any("结构层" in r for r in rec["reasons"]))

        fx.gate(a, struct=("OK", "OK", "OK"))       # A 三行全签收 → P0 通过
        rec2 = fx.build()["recommendations"][MD]
        self.assertEqual(rec2["wording"], "推荐 A-v1 作为基准版")
        self.assertEqual(rec2["reasons"], [])

    def test_structure_hardcut_beats_everything(self):
        """P0 结构硬裁先于 P1/P2：脚没从身上切开的版本，布线再好也不能当基准版（L1-08）。"""
        fx, a, b = self._two()
        fx.topo(a, singular=20, bowtie=8, flipped=5, quad_pct=82.0)   # A 布线全面更优
        fx.topo(b, singular=70, bowtie=28, flipped=19, quad_pct=74.0)
        fx.si(a, deep_same=2, deep_cross=2)                            # A 深穿也更少
        fx.si(b, deep_same=80, deep_cross=80)
        fx.struct(a, h2=False)                                        # 但 A 脚与身体同件
        sel = fx.build()
        self.assertEqual(sel["recommendations"][MD]["stem"], "B-v1",
                         "结构硬裁未过的版本不许夺冠，哪怕它在后面的每一层都更优")
        rec = sel["recommendations"][MD]
        self.assertTrue(any("H2_foot_loose" in w for w in sel["warn"]),
                        "结构未过的版本必须被点名（它可能是后面每层都更优的那版）")
        self.assertIn("候选基准版", rec["wording"])

    def test_write_uses_asset_record(self):
        """回归：main --write 必须把**资产 rec** 交给 write_selection（曾被 grec 顶掉）。"""
        fx, a, b = self._two()
        fx.si(a, deep_same=10, deep_cross=10)
        fx.si(b, deep_same=40, deep_cross=40)
        from infrastructure.registry import status_scan
        orig_tree, orig_root = status_scan.scan_tree, V.ROOT
        status_scan.scan_tree = lambda root: {"assets": [fx.rec()]}
        V.ROOT = fx.tool_root        # main 里 build/write 都用模块级 ROOT 钉读数仓，测试要换过去
        try:
            rc = V.main(["--root", str(fx.root), "--asset", ASSET, "--write"])
        finally:
            status_scan.scan_tree, V.ROOT = orig_tree, orig_root
        self.assertEqual(rc, 0)
        dst = fx.reports("part") / "_selection.json"
        self.assertTrue(dst.is_file(), "选版结论必须落盘（打印「已落盘 None」是 rec 被顶掉的症状）")
        self.assertEqual(json.loads(dst.read_text(encoding="utf-8"))["schema"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)