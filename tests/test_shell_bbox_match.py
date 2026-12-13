"""shell_bbox_match 的最小回归：同文件应 1:1 全匹配。"""
import sys
import unittest
from pathlib import Path

# 2026-12-13：本件原本没有路径自举，靠 cwd==工具仓根 才能 `import shell.*`。
# testrun 是以「脚本路径 + cwd=ROOT」跑的，sys.path[0] 是 tests/，干净检出直接
# ModuleNotFoundError: No module named 'shell'（本机绿是因为 PYTHONPATH 里有根）。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shell.shell_bbox_match import load_obj, match, shells  # noqa: E402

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
