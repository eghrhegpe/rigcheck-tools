"""test_readout_fp_scope.py — 指纹名单只保护「测量读数」，不保护判词卡/幽灵件（2026-12-12）。

对账实测（用户问「有尺子吗」之后）：73 条豁免里 23 条指向已删文件、46 条是只有 `vt`
一个数的「有没有 UV」判词卡。旧规则两处都放过：`gone` 把"文件不存在"排除（幽灵不报），
`SCOPES` 按目录全收（判词卡也算读数）。结果一张 73 条的白名单保护了 0 个风险。

三例钉住：
  1. 只有 `vt` 的判词卡 → 不进契约（不然重扫一次就换语义的东西也被要求带指纹）；
  2. 带真实测量值（如 `stretch_p99`）的读数 → 缺指纹必须红；
  3. 名单里指向已删文件的条目 → 必须出现在「名单缺项」里（幽灵要被看见）。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from readout import readout_fp_baseline  # noqa: E402
import toollint  # noqa: E402


class ReadoutFpScope(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tool = Path(self.tmp.name) / "_rigcheck"
        (self.tool / "reports" / "uv" / "甲").mkdir(parents=True)
        self._old = readout_fp_baseline.FROZEN_FILES

    def tearDown(self):
        readout_fp_baseline.FROZEN_FILES = self._old
        self.tmp.cleanup()

    def _w(self, rel, obj):
        p = self.tool / "reports" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj), encoding="utf-8")

    def test_verdict_card_not_in_contract(self):
        self._w("uv/甲/a_uv.json", {"file": "a.obj", "vt": 0, "verdict": "零 UV"})
        readout_fp_baseline.FROZEN_FILES = []
        bad, gone, un = toollint.check_readout_fingerprints(self.tool)
        self.assertEqual(bad, [], "只有 vt 的判词卡不该被要求带指纹")

    def test_measurement_without_fingerprint_is_red(self):
        self._w("uv/甲/b_uv.json", {"stretch_p99": 0.31, "verdict": "ok"})
        readout_fp_baseline.FROZEN_FILES = []
        bad, _g, _u = toollint.check_readout_fingerprints(self.tool)
        self.assertEqual(bad, ["uv/甲/b_uv.json"], "真实测量值缺指纹必须红")

    def test_unparsable_json_is_red_not_skipped(self):
        """坏 JSON = 不能证明有指纹，必须进红桶；静默跳过等于把「没读」记成「合格」。"""
        p = self.tool / "reports" / "uv" / "甲" / "c_uv.json"
        p.write_text("{不是 json", encoding="utf-8")
        readout_fp_baseline.FROZEN_FILES = []
        bad, _g, _u = toollint.check_readout_fingerprints(self.tool)
        self.assertTrue(any("c_uv.json" in b for b in bad), f"坏 JSON 必须在红桶：{bad}")

    def test_phantom_entry_is_reported(self):
        readout_fp_baseline.FROZEN_FILES = ["uv/甲/已删_uv.json"]
        _bad, gone, _u = toollint.check_readout_fingerprints(self.tool)
        self.assertEqual(gone, ["uv/甲/已删_uv.json"], "幽灵豁免必须出现在名单缺项里")


if __name__ == "__main__":
    unittest.main()
