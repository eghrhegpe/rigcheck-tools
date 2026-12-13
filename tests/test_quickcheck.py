# -*- coding: utf-8 -*-
"""test_quickcheck.py — 单模型零配置体检的契约测试。

钉四件事（都是「外部用户会撞上」的）：
1. 没有资产根、没有 asset.json 也能跑（cwd 是空临时目录）；
2. 输入是坏路径 → 退出码 2，不是 1（1 是「体检不过」，2 是「没体检成」，混了就没法接 CI）；
3. 结构 FAIL 在默认输出里有「人话 + 下一步动作」，不是只丢一行 code；
4. 预算超档 → 结论至少 WARN，不会被结构 PASS 洗绿。
"""
from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent      # _rigcheck
sys.path.insert(0, str(HERE))

from core import quickcheck as QC    # noqa: E402


def _minimal_glb(path: Path, tris: int = 2) -> Path:
    """极简合法 GLB：1 mesh / 1 node / 无 skin。用来验「不装 Blender 也能跑」。"""
    n = tris * 3
    pos = b"".join(struct.pack("<3f", float(i), float(i % 2), 0.0) for i in range(n))
    idx = b"".join(struct.pack("<H", i) for i in range(n))
    if len(idx) % 4:
        idx += b"\x00" * (4 - len(idx) % 4)
    xs = [float(i) for i in range(n)]
    gltf = {
        "asset": {"version": "2.0", "generator": "quickcheck-test"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "tri"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": n, "type": "VEC3",
             "min": [min(xs), 0.0, 0.0], "max": [max(xs), 1.0, 0.0]},
            {"bufferView": 1, "componentType": 5123, "count": n, "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos)},
            {"buffer": 0, "byteOffset": len(pos), "byteLength": len(idx)},
        ],
        "buffers": [{"byteLength": len(pos) + len(idx)}],
    }
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    if len(js) % 4:
        js += b" " * (4 - len(js) % 4)
    bin_ = pos + idx
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(bin_), 0x004E4942) + bin_
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
    return path


class TestHumanReport(unittest.TestCase):
    """纯函数：记录 → 人话。不碰盘、不碰 Blender。"""

    def _rec(self, findings=(), **kw):
        r = {"file": "x.glb", "verdict": "PASS", "findings": list(findings),
             "triangles": 100, "vertices": 80, "joints": 0, "skins": 0, "height": 1.6}
        r.update(kw)
        return r

    def test_fail_finding_becomes_actionable_sentence(self):
        rec = self._rec([{"level": "FAIL", "code": "RIG_NO_SKIN", "msg": "JOINTS_0 but no skin"}],
                        verdict="FAIL")
        out = QC.render_human(rec, target="quest", report_path=None)
        self.assertIn("RIG_NO_SKIN", out)
        self.assertIn("静态模型", out)          # 后果（人话）
        self.assertIn("→", out)                 # 下一步动作
        self.assertIn("FAIL", out)

    def test_unknown_code_falls_back_to_raw_msg_not_dropped(self):
        rec = self._rec([{"level": "WARN", "code": "SOMETHING_NEW", "msg": "raw detail"}],
                        verdict="WARN")
        out = QC.render_human(rec, target="pc", report_path=None)
        self.assertIn("raw detail", out)

    def test_budget_over_keeps_warn_verdict(self):
        rec = self._rec(triangles=9000)
        res = QC.build_report(rec, target="quest", model=Path("x.glb"), sha="deadbeef")
        self.assertEqual(res["budget"]["verdict"], "WARN")
        self.assertNotEqual(res["verdict"], "PASS")

    def test_budget_tier_limits_come_from_single_source(self):
        rec = self._rec(triangles=1)
        res = QC.build_report(rec, target="quest", model=Path("x.glb"), sha="x")
        self.assertEqual(res["budget"]["tri_limit"], QC.BUDGET_TIERS["quest"]["tri"])


class TestAnatomyPrune(unittest.TestCase):
    """解剖层降噪：只放掉「族里没有骨」的 EMPTY_CHAIN，别动真判据。"""

    def test_prune_drops_only_absent_families(self):
        fs = [{"level": "FAIL", "code": "EMPTY_CHAIN", "msg": "upperarm 整族 0 权重：…"},
              {"level": "FAIL", "code": "EMPTY_CHAIN", "msg": "head 整族 0 权重：…"},
              {"level": "FAIL", "code": "WEIGHT_SUM", "msg": "x"}]
        keep, dropped = QC.prune_anatomy(fs, {"upperarm"})
        self.assertEqual(dropped, 1)
        self.assertEqual([f["code"] for f in keep], ["EMPTY_CHAIN", "WEIGHT_SUM"])
        self.assertIn("upperarm", keep[0]["msg"])

    def test_families_present_recognizes_standard_names(self):
        self.assertIn("upperarm", QC.families_present(["DEF-upperarm.L", "DEF-thigh.L"]))
        self.assertEqual(QC.families_present(["demo_joint_a"]), set())

    def test_demo_model_no_empty_chain_noise(self):
        demo = Path(__file__).resolve().parent.parent / "fixtures" / "demo" / "demo_bad_rig.glb"
        self.assertTrue(demo.is_file(), "缺 demo 样例：先跑 fixtures/demo/make_demo_glb.py")
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(HERE / "core" / "quickcheck.py"),
                                str(demo), "--target", "quest", "--out", d],
                               cwd=d, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120)
            j = json.loads((Path(d) / "quickcheck.json").read_text(encoding="utf-8"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("[FAIL] EMPTY_CHAIN", r.stdout)   # 12 条噪声已收起
        self.assertNotIn("[WARN] EMPTY_CHAIN", r.stdout)
        self.assertIn("解剖层跳过", r.stdout)
        self.assertIn("WEIGHT_SUM", r.stdout)
        self.assertIn("UNWEIGHTED_VERTS", r.stdout)
        self.assertEqual(j["structure"]["pruned_empty_chain"], 12)
        self.assertIn("EMPTY_CHAIN", [f["code"] for f in j["structure"]["raw_findings"]])
        self.assertEqual(j["verdict"], "FAIL")


class TestStrictAndWiring(unittest.TestCase):
    """--strict 与 run.py 子命令注册：CI 接得进、口径不分裂。"""

    def test_strict_turns_warn_into_rc1(self):
        old = QC.structure_probe
        QC.structure_probe = lambda p: {"file": str(p), "verdict": "WARN", "triangles": 10,
                                        "joints": 0, "findings": []}
        try:
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / "m.glb"
                f.write_bytes(b"glTF")            # 内容不重要：探针已换替身
                self.assertEqual(QC.check(f, "quest", d), 0)
                self.assertEqual(QC.check(f, "quest", d, strict=True), 1)
        finally:
            QC.structure_probe = old

    def test_registered_in_run_py(self):
        r = subprocess.run([sys.executable, str(HERE / "run.py"), "quickcheck", "--help"],
                           cwd=str(HERE.parent), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--target", r.stdout)
        self.assertIn("--strict", r.stdout)


class TestCli(unittest.TestCase):
    """端到端：真跑子进程，cwd 故意放在空目录。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *args):
        return subprocess.run([sys.executable, str(HERE / "core" / "quickcheck.py"), *args],
                              cwd=str(self.dir), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)

    def test_zero_config_without_asset_root(self):
        glb = _minimal_glb(self.dir / "m.glb", tris=3)
        out_dir = self.dir / "out"
        r = self._run(str(glb), "--target", "quest", "--out", str(out_dir), "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rep = out_dir / "quickcheck.json"
        self.assertTrue(rep.is_file(), "没落报告")
        j = json.loads(rep.read_text(encoding="utf-8"))
        self.assertEqual(j["target"], "quest")
        self.assertIn(j["verdict"], {"PASS", "WARN"})
        self.assertEqual(j["model"]["name"], "m.glb")
        self.assertNotIn("asset.json", r.stdout)     # 不要求资产账

    def test_missing_input_is_rc2_not_rc1(self):
        r = self._run(str(self.dir / "nope.glb"), "--target", "pc")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_bad_target_is_rc2(self):
        glb = _minimal_glb(self.dir / "m.glb")
        r = self._run(str(glb), "--target", "n64")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_human_output_is_default(self):
        glb = _minimal_glb(self.dir / "m.glb")
        r = self._run(str(glb), "--target", "pc")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("结论", r.stdout)
        self.assertIn("跳过", r.stdout)           # 明示哪些检查没跑，而不是静默


if __name__ == "__main__":
    unittest.main(verbosity=2)
