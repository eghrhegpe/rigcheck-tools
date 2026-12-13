# -*- coding: utf-8 -*-
"""uv-mirror / flag-spec-mirror 的负控（2026-12-13 第六轮，两条「负控可造（待补）」）。

为什么要有：
    这两条闸判的是「生成件 vs rigcheck_util」的一致性。真树常年绿，
    但绿有两种可能：值确实一致，或者闸根本没在判（configs.js 缺失时函数直接 return None）。
    只靠真树读数分不开这两种，必须造一个违规树看它报不报。

四个半边都测：
    · 缺 configs.js        → 不判（None），不是「红」也不是「绿」
    · 缺 readout_contract  → 红（缺生成件）
    · 标量漂移             → 红，且报的那一项就是被改的那一项
    · 列表漂移             → 红（BUDGET_TIERS / BAND_EDGES 按原文比对）
    · 前端再抄字面量       → 红（_viewer_duplicate_guards）
    · FLAG_SPEC 条数/字段  → 红（flag-spec-mirror 两侧）
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import toollint as T  # noqa: E402

REAL_VIEWER = ROOT / "defect_viewer"


def _make_tree(td, *, contract=True, configs=True):
    """造一棵最小 viewer 树：configs.js 只要存在即可（函数只判它是否存在）。"""
    js = Path(td) / "defect_viewer" / "js"
    js.mkdir(parents=True, exist_ok=True)
    if configs:
        # 合法最小形态：① 从生成件 import（否则触发「未 import」那条）
        #              ② FLAG_STYLE 覆盖全部 code（否则触发「缺色」那条）
        # 两者都与本次被测项无关，不造齐就会把无关的红算到被测项头上。
        import rigcheck_util as ru
        codes = "".join(f"  {s['code']}: '#000000',\n" for s in ru.FLAG_SPEC)
        (js / "configs.js").write_text(
            "import * as RC from './readout_contract.js';\n"
            "export const FLAG_STYLE = {\n" + codes + "};\n", encoding="utf-8")
    if contract:
        shutil.copy(REAL_VIEWER / "js" / "readout_contract.js", js / "readout_contract.js")
    return Path(td)


class TestUvMirrorNegativeControl(unittest.TestCase):
    def test_no_configs_is_not_judged(self):
        """viewer 缺席 → None。不冒充绿。"""
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td, configs=False)
            self.assertIsNone(T.check_uv_threshold_mirror(tree))

    def test_missing_contract_reports_absent(self):
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td, contract=False)
            bad = T.check_uv_threshold_mirror(tree)
            self.assertEqual(len(bad), 1)
            self.assertEqual(bad[0][0], "readout_contract.js")

    def test_clean_copy_is_green(self):
        """拿真生成件原样拷过去必须零漂移——否则前一条「红」不可信。"""
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td)
            self.assertEqual(T.check_uv_threshold_mirror(tree), [])

    def test_scalar_drift_is_caught_and_named(self):
        """改一个标量 → 红，报出来的项名必须是改的那一个。"""
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td)
            f = tree / "defect_viewer" / "js" / "readout_contract.js"
            src = f.read_text(encoding="utf-8")
            import rigcheck_util as ru
            old = f"export const UV_ISLAND_GATE = {ru.UV_ISLAND_GATE};"
            self.assertIn(old, src, "生成件里找不到该项，测试前提失效")
            f.write_text(src.replace(old, f"export const UV_ISLAND_GATE = {float(ru.UV_ISLAND_GATE) + 1};"),
                         encoding="utf-8")
            bad = T.check_uv_threshold_mirror(tree)
            self.assertEqual([b[0] for b in bad], ["UV_ISLAND_GATE"])

    def test_literal_drift_is_caught(self):
        """BAND_EDGES 按原文（含空格）比对，不是按数值。"""
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td)
            f = tree / "defect_viewer" / "js" / "readout_contract.js"
            src = f.read_text(encoding="utf-8")
            self.assertIn("export const BAND_EDGES = ", src)
            f.write_text(src.replace("export const BAND_EDGES = ", "export const BAND_EDGES = [9, "),
                         encoding="utf-8")
            names = [b[0] for b in T.check_uv_threshold_mirror(tree)]
            self.assertIn("BAND_EDGES", names)

    def test_frontend_literal_reimport_is_caught(self):
        """前端再抄一份判据值 → 红（判据单源，不许第二份）。"""
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td)
            import rigcheck_util as ru
            c = tree / "defect_viewer" / "js" / "configs.js"
            c.write_text(f"export const UV_ISLAND_GATE = {ru.UV_ISLAND_GATE};\n", encoding="utf-8")
            bad = T.check_uv_threshold_mirror(tree)
            self.assertTrue(bad, "前端手抄判据值没被抓")
            self.assertIn("configs.js", {b[0] for b in bad})


class TestFlagSpecMirrorNegativeControl(unittest.TestCase):
    def test_no_configs_is_not_judged(self):
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td, configs=False)
            self.assertIsNone(T.check_flag_spec_mirror(tree))

    def test_missing_contract_reports_absent(self):
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td, contract=False)
            bad = T.check_flag_spec_mirror(tree)
            self.assertEqual([b[0] for b in bad], ["readout_contract.js"])

    def test_clean_copy_is_green(self):
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td)
            self.assertEqual(T.check_flag_spec_mirror(tree), [])

    def test_dropped_rank_is_caught(self):
        """删掉一个有 rank 的块（模拟生成件过期）→ 红。"""
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td)
            f = tree / "defect_viewer" / "js" / "readout_contract.js"
            src = f.read_text(encoding="utf-8")
            import re
            m = re.search(r"export const FLAG_SPEC\s*=\s*\[(.*?)\n\];", src, re.S)
            self.assertIsNotNone(m, "生成件里没有 FLAG_SPEC，测试前提失效")
            blocks = re.findall(r"\{([^{}]*)\}", m.group(1), re.S)
            self.assertGreaterEqual(len(blocks), 2, "FLAG_SPEC 只有一条，删不了")
            f.write_text(src.replace("{" + blocks[0] + "}", "", 1), encoding="utf-8")
            bad = T.check_flag_spec_mirror(tree)
            self.assertTrue(bad, "条数少了没报")
            self.assertEqual(bad[0][0], "FLAG_SPEC 条数")

    def test_rank_swap_is_caught(self):
        """rank 改数 → 红。rank 不是显示字段，是处置优先级。"""
        with tempfile.TemporaryDirectory() as td:
            tree = _make_tree(td)
            f = tree / "defect_viewer" / "js" / "readout_contract.js"
            src = f.read_text(encoding="utf-8")
            import re
            m = re.search(r"(rank:\s*)(\d+)", src)
            self.assertIsNotNone(m, "生成件里没有 rank 字段")
            f.write_text(src[:m.start(2)] + str(int(m.group(2)) + 1) + src[m.end(2):],
                         encoding="utf-8")
            bad = T.check_flag_spec_mirror(tree)
            self.assertTrue(bad, "rank 漂移没报")
            "FLAG_SPEC" in bad[0][0] and bad[0][0].endswith(".rank")


if __name__ == "__main__":
    unittest.main(verbosity=2)
