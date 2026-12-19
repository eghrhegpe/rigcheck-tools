# -*- coding: utf-8 -*-
"""「判不了」与「有违规」必须是两个退出码（§10.6 第 3 条，2026-12-11）。

rc 语义表（本仓约定，`toollint.main_rc` 是唯一强制点）：

| rc | 含义 | 人该做什么 |
|---|---|---|
| 0 | 全部判过，无违规 | 不用管 |
| 1 | **判过了，有违规** | 去改被检查的代码 |
| 2 | **没判成**（依赖缺失、内部异常、文件解析不了） | 去修检查器/补依赖，**别去改被检查的代码** |

现场两次教训都在这条线上：
- `run_fast` 用 3 元组解包 4 元组命中 → 一有命中整条 lint 崩，rc=1 读成「有违规」；
- Blender 脚本异常退 0（缺 `--python-exit-code`）→ rc=0 读成「全绿」。

本文件锁 `main_rc` 的三条路：拒判 → 2、异常 → 2、有违规 → 1。
"""
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
if not (HERE / "toollint.py").is_file():
    HERE = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402


class MainRcTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._td.name)
        self.here = self.root / "_rigcheck"
        self.here.mkdir()
        self._orig = {}
        for name in ("check_index", "_buckets", "check_blender_bypass", "check_shim_copies",
                     "check_entry_convention", "check_docs_work_refs"):
            if hasattr(toollint, name):
                self._orig[name] = getattr(toollint, name)
        # 把一批「读真实树」的判据换成空实现，只留要测的那条
        toollint.check_index = lambda root, here: (None, [], [], [])
        toollint.check_blender_bypass = lambda here: []
        toollint.check_shim_copies = lambda root, here: []

    def tearDown(self):
        for k, v in self._orig.items():
            setattr(toollint, k, v)
        self._td.cleanup()

    def test_unavailable_is_two(self):
        def boom(here):
            raise toollint.CheckUnavailable("bpy 不在")
        toollint.check_shim_copies = lambda root, here: boom(here)
        self.assertEqual(toollint.main_rc(self.root, self.here), 2)

    def test_unexpected_exception_is_two_not_one(self):
        toollint.check_blender_bypass = lambda here: (_ for _ in ()).throw(RuntimeError("解包炸了"))
        self.assertEqual(toollint.main_rc(self.root, self.here), 2)

    def test_violation_stays_one(self):
        """有违规就必须原样返回 1 —— 不能被这层守卫改写成 2（否则「有违规」也变成「没判」）。"""
        self.assertEqual(toollint.main_rc(self.root, self.here, runner=lambda r, h: 1), 1)
        self.assertEqual(toollint.main_rc(self.root, self.here, runner=lambda r, h: 0), 0)



class GateRcModuleTest(unittest.TestCase):
    """`gate_rc` 的门禁层（2026-12-11 新增）：0/1/2 三档 + 守卫的四种异常形态。"""

    def test_passthrough(self):
        from tools.gate import gate_rc
        self.assertEqual(gate_rc.run_guarded(lambda: 0), 0)
        self.assertEqual(gate_rc.run_guarded(lambda: 1), 1)
        self.assertEqual(gate_rc.run_guarded(lambda: 2), 2)

    def test_unavailable_refuses(self):
        from tools.gate import gate_rc
        def boom():
            raise gate_rc.CheckUnavailable("没装 bpy")
        self.assertEqual(gate_rc.run_guarded(boom), 2)

    def test_exception_refuses(self):
        from tools.gate import gate_rc
        def boom():
            raise RuntimeError("解包炸了")
        self.assertEqual(gate_rc.run_guarded(boom), 2)

    def test_systemexit_string_refuses(self):
        """`raise SystemExit("字符串")` 会退 1 —— 读成「有违规」。守卫里必须转成 2。"""
        from tools.gate import gate_rc
        def boom():
            raise SystemExit("资产ID 不合法")
        self.assertEqual(gate_rc.run_guarded(boom), 2)

    def test_systemexit_code_maps(self):
        from tools.gate import gate_rc
        def ex(code):
            def f():
                raise SystemExit(code)
            return f
        self.assertEqual(gate_rc.run_guarded(ex(0)), 0)
        self.assertEqual(gate_rc.run_guarded(ex(1)), 1)
        self.assertEqual(gate_rc.run_guarded(ex(3)), 2)


class RunCheckMappingTest(unittest.TestCase):
    """`run._run_check`：体检自己崩了 → 2，不许记成 1（有违规）。"""

    def test_exception_maps_to_two(self):
        import run
        def boom():
            raise RuntimeError("崩")
        self.assertEqual(run._run_check("x", boom), 2)

    def test_string_systemexit_maps_to_two(self):
        import run
        def boom():
            raise SystemExit("用法错")
        self.assertEqual(run._run_check("x", boom), 2)

    def test_violation_stays_one(self):
        import run
        self.assertEqual(run._run_check("x", lambda: 1), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
