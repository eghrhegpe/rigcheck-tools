"""obj_facing 退出码：读不出输入 = 拒绝执行（rc=2），不是「朝向不合格」（rc=1）。

2026-12-06（docs/1043）。拆前 `analyze()` 读失败统一 `ok=False`，`main()` 一律
`0 if ok else 1` —— 聚合层与报告会把「文件坏了」记成一条朝向违规。

注意写法：本仓测试靠 `python -m unittest discover -p "test_*.py"` 收集，只认
`unittest.TestCase`。写成 pytest 风格的裸 `def test_*` 会被**静默跳过**（收集到 0 条
也不报错），等于测试不存在——所以这里必须是 TestCase。
"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from tools.geometry import obj_facing  # noqa: E402


def _run(args):
    return subprocess.run([sys.executable, os.path.join(HERE, "tools/geometry/obj_facing.py")] + args,
                          capture_output=True, text=True, timeout=120)


class TestObjFacingRc(unittest.TestCase):
    def test_missing_file_is_rc2(self):
        r = _run([os.path.join(HERE, "__no_such__.obj")])
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_garbage_obj_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "坏件.obj")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("这不是 obj\n随便写点\n")
            r = obj_facing.analyze(p)
            self.assertFalse(r["ok"])
            self.assertTrue(r.get("refused"), "读不出必须标 refused，否则 rc 落回 1（违规桶）")
            rr = _run([p, "--json"])
            self.assertEqual(rr.returncode, 2, (rr.returncode, rr.stdout, rr.stderr))

    def test_too_few_points_is_violation_not_refusal(self):
        """点太少是**判据结论**（这文件不像一件模型），不是没判——留在 rc=1。"""
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "壳.obj")
            with open(p, "w", encoding="utf-8") as fh:
                for i in range(100):
                    fh.write(f"v {i * 0.001:.4f} 0 0\n")
                fh.write("f 1 2 3\n")
            r = obj_facing.analyze(p)
            self.assertFalse(r["ok"])
            self.assertFalse(r.get("refused"))
            rr = _run([p, "--json"])
            self.assertEqual(rr.returncode, 1, (rr.returncode, rr.stdout[-400:]))

    def test_main_no_args_is_rc2(self):
        self.assertEqual(_run([]).returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
