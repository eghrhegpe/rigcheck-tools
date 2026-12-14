"""注释预算「重基线」路径的负控：必须带理由、必须记账、空理由即红。

背景：tests/test_comment_budget.py 原来只有「只许减」没有合法上调入口，作者要么手改
JSON（不可审计）要么让门一直红。2026-12-14 加了 RIGCHECK_UPDATE_COMMENT_BUDGET +
RIGCHECK_BUDGET_REASON，本条测试钉住三件事：
  ① 没有理由 → 拒绝更新（rc≠0，文件不动）
  ② 有理由 → 写入 history 一条（date/total/reason），total 等于当前实测
  ③ history 里出现空 reason → 主检查红
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
BASE = HERE / "comment_budget_baseline.json"
TEST = HERE / "tests" / "test_comment_budget.py"


def _run(env_extra: dict) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items()
           if k not in ("RIGCHECK_UPDATE_COMMENT_BUDGET", "RIGCHECK_BUDGET_REASON")}
    env.update(env_extra)
    return subprocess.run([sys.executable, str(TEST)], cwd=str(HERE), env=env,
                          capture_output=True, text=True, timeout=180)


class TestRebaseline(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bak = self.tmp / "baseline.json"
        shutil.copyfile(BASE, self.bak)
        self.before = BASE.read_text(encoding="utf-8")

    def tearDown(self):
        shutil.copyfile(self.bak, BASE)

    def test_reason_required(self):
        out = _run({"RIGCHECK_UPDATE_COMMENT_BUDGET": "1"})
        self.assertNotEqual(out.returncode, 0, out.stdout[-300:])
        self.assertIn("RIGCHECK_BUDGET_REASON", out.stdout + out.stderr)
        self.assertEqual(BASE.read_text(encoding="utf-8"), self.before, "没理由也改了文件")

    def test_update_records_history(self):
        out = _run({"RIGCHECK_UPDATE_COMMENT_BUDGET": "1",
                    "RIGCHECK_BUDGET_REASON": "负控：测试用理由"})
        self.assertEqual(out.returncode, 0, out.stdout[-300:] + out.stderr[-300:])
        data = json.loads(BASE.read_text(encoding="utf-8"))
        hist = data.get("history") or []
        self.assertTrue(hist)
        self.assertEqual(hist[-1]["reason"], "负控：测试用理由")
        self.assertEqual(hist[-1]["total"], data.get("total_chars"))

    def test_empty_reason_in_history_is_red(self):
        data = json.loads(self.before)
        data["history"] = (data.get("history") or []) + [
            {"date": "2026-12-14", "total": data.get("total_chars"), "reason": "  "}]
        BASE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        out = _run({})
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("空理由", out.stdout)


if __name__ == "__main__":
    unittest.main()
