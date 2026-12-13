"""shell_bbox_match 的最小回归：同文件应 1:1 全匹配。"""
import unittest
from pathlib import Path

from shell.shell_bbox_match import load_obj, match, shells

# 夹具在工具仓自己的 .work 里（不入库）：按模块位置解析，不依赖 cwd
FIXTURE = Path(__file__).resolve().parent.parent / ".work/trials/t3_features/b1_features.obj"


class ShellMatchTest(unittest.TestCase):
    def test_identity_b1_features(self):
        if not FIXTURE.exists():
            self.skipTest(f"夹具未入库（.{FIXTURE.name} 只在本地 .work）：{FIXTURE}")
        v, f = load_obj(str(FIXTURE))
        s = shells(v, f)
        pairs, us, ud = match(s, s)
        self.assertEqual(len(pairs), len(s))
        self.assertEqual(us, [])
        self.assertEqual(ud, [])


if __name__ == "__main__":
    unittest.main()
