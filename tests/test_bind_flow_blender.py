# -*- coding: utf-8 -*-
"""bind_flow 真实资产端到端基线：小骨架夹具走 reheat → audit → gate 并落 manifest。

为什么用仓库内真实 .blend 而不是纯 mock：stage_contract 曾因 `import assetrules`
（模块早已下沉到 core/assetrules）在真实 Blender 入口直接 ModuleNotFoundError；
只测 helper 的旧单测发现不了，必须在真实资产上把整条出口跑一遍。

用法：python3 -m unittest tests.test_bind_flow_blender -v
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from infrastructure.registry.blender_path import try_find  # noqa: E402

FLOW = ROOT / "bind" / "bind_flow.py"
ASSET = ROOT / "fixtures" / "foot_rigid.blend"
MAKE_PASS = ROOT / "fixtures" / "make_bind_flow_pass_fixture.py"
RULES = ROOT / "rules" / "unicorn.json"


class TestBindFlowBlenderE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_real_asset_reheat_audit_gate_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(FLOW), "--",
                 "--src", str(ASSET), "--work", td,
                 "--skip-split", "--head-follow", "1.0", "--no-views",
                 "--rules", str(RULES)],
                capture_output=True, text=True, timeout=240, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            # 2 骨小骨架的 audit 必然 REFUSED（缺控制骨），出口按旧策略 rc=4；关键是没有异常崩溃。
            self.assertEqual(r.returncode, 4, log[-3000:])
            self.assertNotIn("Traceback", log)
            self.assertNotIn("ModuleNotFoundError", log)
            self.assertIn("FLOW reheat ->", log)
            self.assertIn("FLOW gate FAIL", log)

            mpath = Path(td) / "manifest.json"
            self.assertTrue(mpath.is_file(), str(mpath))
            doc = json.loads(mpath.read_text(encoding="utf-8"))
            self.assertEqual(doc["gate"], "FAIL")
            self.assertIsNone(doc.get("verdict"))
            self.assertEqual([s["stage"] for s in doc["stages"]], ["reheat", "audit", "gate"])
            reheat = Path(doc["final_blend"]["path"])
            self.assertEqual(reheat, Path(td) / "02_reheat.blend")
            self.assertTrue(reheat.is_file())
            self.assertTrue((Path(td) / "04_gate.json").is_file())
            gate_doc = json.loads((Path(td) / "04_gate.json").read_text(encoding="utf-8"))
            self.assertEqual(gate_doc["verdict"], "FAIL")
            self.assertTrue((Path(td) / "03_audit.json").exists() is False)


    def test_real_pass_asset_full_success_chain_and_repeatable(self):
        """正常资产完整成功链：输入检查→reheat→audit PASS→gate OK→manifest，且可重复。"""
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "pass.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_PASS), "--", "--out", src],
                capture_output=True, text=True, timeout=120, cwd=str(ROOT))
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-3000:])
            self.assertIn("WROTE", gen.stdout)

            runs = []
            for idx in (1, 2):
                work = os.path.join(td, "work%d" % idx)
                r = subprocess.run(
                    [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                     "-P", str(FLOW), "--",
                     "--src", src, "--work", work,
                     "--skip-split", "--head-follow", "1.0", "--no-views",
                     "--finger-mode", "off"],
                    capture_output=True, text=True, timeout=240, cwd=str(ROOT))
                log = (r.stdout or "") + "\n" + (r.stderr or "")
                self.assertEqual(r.returncode, 0, log[-4000:])
                self.assertNotIn("Traceback", log)
                self.assertNotIn("ModuleNotFoundError", log)
                self.assertIn("VERDICT OK", log)
                self.assertIn("GATE verdict OK", log)
                self.assertIn("FLOW gate OK", log)
                runs.append((work, log))

            summaries = []
            for work, _log in runs:
                mpath = Path(work) / "manifest.json"
                self.assertTrue(mpath.is_file(), str(mpath))
                doc = json.loads(mpath.read_text(encoding="utf-8"))
                # 输入检查、权重处理、audit、gate 全链产物与判词
                self.assertEqual(doc["input"]["meshes"], 7)
                self.assertEqual(doc["input"]["verts"], 518)
                self.assertEqual(doc["input"]["bones"], 18)
                self.assertEqual(doc["input"]["unbound_meshes"], [])
                self.assertEqual([s["stage"] for s in doc["stages"]], ["reheat", "audit", "gate"])
                self.assertEqual(doc["verdict"], ["OK"])
                self.assertEqual(doc["gate"], "OK")
                self.assertEqual(doc["final_blend"]["path"], os.path.join(work, "02_reheat.blend"))

                audit_path = Path(work) / "03_audit.json"
                gate_path = Path(work) / "04_gate.json"
                self.assertTrue(audit_path.is_file())
                self.assertTrue(gate_path.is_file())
                self.assertEqual(doc["reports"], {"audit": str(audit_path), "gate": str(gate_path)})
                adoc = json.loads(audit_path.read_text(encoding="utf-8"))
                self.assertEqual(adoc["verdict"], ["OK"])
                self.assertEqual(adoc["warnings"], [])
                self.assertEqual(adoc["xtalk_hits"], [])
                self.assertEqual(adoc["pose_noop"], [])
                self.assertEqual(len(adoc["xtalk"]), 6)
                self.assertLessEqual(adoc["stretch_worst"]["skin"]["ratio"], 2.0)
                gdoc = json.loads(gate_path.read_text(encoding="utf-8"))
                self.assertEqual(gdoc["verdict"], "OK")
                for key in ("g1", "g2", "g2b", "g3", "g4", "g6", "g6r", "g8", "g9"):
                    self.assertEqual(gdoc[key]["verdict"], "OK", key)

                # 每个落盘阶段与 final_blend 的 SHA256 必须与磁盘实际文件一致
                for st in doc["stages"]:
                    out = Path(st["out"])
                    self.assertTrue(out.is_file(), str(out))
                    self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(),
                                     st["sha256"], st["stage"])
                fb = Path(doc["final_blend"]["path"])
                self.assertEqual(hashlib.sha256(fb.read_bytes()).hexdigest(),
                                 doc["final_blend"]["sha256"])
                summaries.append({
                    "gate": doc["gate"], "verdict": doc["verdict"],
                    "stages": [s["stage"] for s in doc["stages"]],
                    "audit": adoc["verdict"], "audit_warnings": adoc["warnings"],
                    "gate_doc": gdoc["verdict"],
                })
            # 重新执行必须得到完全相同的判词与阶段集合
            self.assertEqual(summaries[0], summaries[1])


if __name__ == "__main__":
    unittest.main()
