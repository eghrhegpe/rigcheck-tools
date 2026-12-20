# -*- coding: utf-8 -*-
"""test_unbound_hotspots.py — 收敛残渣的回归钉：删了定义/import，却留下消费。

为什么单列一个文件：`toollint/unbound-name` 报的 15 条里有 9 条是同一形状——
12-09 的 `out`（bind_gate 判红出图路径）、12-11 的 `_stretch`（body_adjust 死 radial）、
`riglib.*` 七处（`from riglib import X` 不绑模块名）、两处 bootstrap 的 `sys/os`
（B4 注 `sys.path.insert` 时带进来的）。它们全部 py_compile 绿，只有静态未绑定扫描看得见，
而全量 toollint 不在 pre-commit 里 —— 所以这里把「已修的这几处」钉死；
新出现的那类由 `toollint --fast` 的 unbound-name 规则在提交时按「本次新增行」拦。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from diagnostics.probes import unbound_scan  # noqa: E402
import toollint  # noqa: E402

# 本轮修过的热点（每一处都曾有「跑到必 NameError、但语法/编译全绿」的名字）
FIXED = (
    "bind_gate.py",            # out
    "body_adjust.py",          # _stretch
    "bind/bind_lab.py",        # sys / os（bootstrap）
    "diagnostics/probes/probe_seg_dist_equiv.py",  # sys / os（bootstrap）
    "pmx_roundtrip.py",        # riglib
    "tripo/tripo_anim_apply.py",     # riglib
    "tripo/tripo_move_to_sym.py",    # riglib
    "weight_fix_apply.py",     # riglib
    "weight_fix_probe.py",     # riglib
    "diagnostics/probes/probe_batch8_equiv.py",   # Image / save_png（死函数）
)


class UnboundHotspots(unittest.TestCase):
    def test_fixed_files_have_no_unbound_names(self):
        offenders = {}
        for f in FIXED:
            p = HERE / f
            if p.is_file():
                hits = unbound_scan.scan_file(str(p))
                if hits:
                    offenders[f] = hits
        self.assertEqual(offenders, {})

    def test_only_filter_is_file_scoped(self):
        """fast 模式只判 staged 文件：only 之外的文件不许出现在结果里（别让存量连坐）。"""
        self.assertEqual(toollint.check_unbound_names(HERE, only={"definitely_not_a_file.py"}), [])

    def test_hits_are_three_tuples(self):
        """run_fast 的 `_new_hits` 按 (文件名, 行号) 过滤并三列打印；四元组会让钩子自己崩。"""
        for hit in toollint.check_unbound_names(HERE, only=set(FIXED)):
            self.assertEqual(len(hit), 3)

    def test_fast_rule_registered(self):
        """钩子里必须有这条规则——只在全量里报的规则，等于没有。"""
        src = (HERE / "toollint.py").read_text(encoding="utf-8")
        self.assertIn('("unbound-name"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
