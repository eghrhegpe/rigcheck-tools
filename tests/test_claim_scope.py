# -*- coding: utf-8 -*-
"""claim_scope 的回归测试：绝对化断言必须带适用条件 + 证据。"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from infrastructure.docs import claim_scope


BAD = """# 某卡

拆分件不展 UV，直接贴图。
网页版不支持多部件模型。
"""

GOOD = """# 某卡

## 适用条件
判据是上传形态：

| 情形 | 是否适用 |
|---|---|
| 单文件多 part | 适用：不展 UV |
| N 个独立单网格件 | 不适用 |

2026-12-02 实测，证据见 docs/730。
"""


class TestClaimScope(unittest.TestCase):
    def test_bad_flags(self):
        issues = claim_scope.check_text(BAD, "bad.md")
        self.assertGreaterEqual(len(issues), 2)
        self.assertTrue(all(i["missing"] for i in issues))

    def test_good_passes(self):
        self.assertEqual(claim_scope.check_text(GOOD, "good.md"), [])

    def test_repo_cards_pass(self):
        root = os.path.join(os.path.dirname(os.path.dirname(__file__)), "..", ".agents", "skills",
                            "3d-asset-pipeline")
        for rel in ("SKILL.md", "references/g2-smart-uv.md", "references/g2-cloud-split.md"):
            p = os.path.join(root, rel)
            if not os.path.exists(p):
                self.skipTest(f"{p} 不存在")
            self.assertEqual(claim_scope.check_file(p), [], p)


if __name__ == "__main__":
    unittest.main()
