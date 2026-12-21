# -*- coding: utf-8 -*-
"""bind_flow 真实资产端到端基线：小骨架夹具走 reheat → audit → gate 并落 manifest。

为什么用仓库内真实 .blend 而不是纯 mock：stage_contract 曾因 `import assetrules`
（模块早已下沉到 core/assetrules）在真实 Blender 入口直接 ModuleNotFoundError；
只测 helper 的旧单测发现不了，必须在真实资产上把整条出口跑一遍。

用法：python3 -m unittest tests.test_bind_flow_blender -v
"""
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


if __name__ == "__main__":
    unittest.main()
