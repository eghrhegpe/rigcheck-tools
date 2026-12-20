"""真入口验证裙摆路由配置随入口迁移。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SkirtRouteTests(unittest.TestCase):
    def test_normal_and_escalated_routes_from_another_cwd(self):
        normal = {"cases": {"wave_fwd": {"edge_max_mm": 3},
                            "wave_back": {"edge_max_mm": 3}}}
        escalated = {"max_influences": 4, "cases": {
            "wave_fwd": {"edge_max_mm": 10}, "wave_back": {"edge_max_mm": 10},
        }}
        for prefix in ([ROOT / "skirt" / "skirt_route.py"], [ROOT / "run.py", "route"]):
            for payload, rc, classes in ((normal, 0, []), (escalated, 2, ["influence_budget"])):
                with self.subTest(entry=str(prefix[0]), rc=rc), tempfile.TemporaryDirectory() as tmp:
                    source = Path(tmp) / "cascade.json"
                    source.write_text(json.dumps(payload), encoding="utf-8")
                    result = subprocess.run(
                        [sys.executable, "-B", *map(str, prefix), str(source)],
                        cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=20,
                        env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False,
                    )
                    self.assertEqual(result.returncode, rc, result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertTrue(result.stdout.startswith("ROUTE "), result.stdout)
                    row = json.loads(result.stdout.removeprefix("ROUTE "))
                    self.assertEqual(row["escalate"], rc == 2)
                    self.assertEqual([item["class"] for item in row["failure_classes"]], classes)


if __name__ == "__main__":
    unittest.main()
