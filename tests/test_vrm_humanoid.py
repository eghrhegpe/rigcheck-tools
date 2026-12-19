"""test_vrm_humanoid — 交付件骨名族到 VRM humanBones 的映射覆盖（2026-12-10 快照钉）

**为什么有它**：`vrm_inject.build_human_bones` 原来只试 `"DEF-" + 骨名` 一种写法，
而交付件实测是 **mixamorig:** 系（常陆茉子-制服-绑定-v2.glb，36 节点：mixamorig:Hips /
Spine / LeftUpLeg / LeftArm / LeftFoot … + 8 根 SkirtB*）。跑注入当场
「必需骨缺失 15/15」——一件交付件都过不了，而 `ADR-010` 已把 .vrm 定为交付腿。

**本测试钉**：
  1) mixamo 骨名的交付件能命中 15 根 VRM 1.0 必需骨（15/15）；
  2) 同一件里 VRM 无槽位的骨（SkirtB1/B2、ArmTwist）被留作中间件，不进 humanBones；
  3) 缺骨时 `missing_required` 报得全，不是只报第一个。
真件不在盘时跳过并明说，不伪装通过。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vrm.vrm_inject import REQUIRED_BONES, build_human_bones, _read_glb

ROOT = Path(__file__).resolve().parents[2]   # 主仓根：rigcheck-binding 在这一层
DELIVERY = ROOT / "rigcheck-binding/千恋万花-常陆茉子/制服/绑定输出/常陆茉子-制服-绑定-v2.glb"


class TestVrmHumanBones(unittest.TestCase):
    def test_mixamo_delivery_covers_all_required(self):
        if not DELIVERY.exists():
            # skipTest 而非 print+return（2026-12-13）：后者在 unittest 报告里算「通过」，
            # 交付件删掉一年也没人发现——伪 skip 由 skip_audit 的 pseudo-skip 判据兜。
            self.skipTest(f"交付件不在盘：{DELIVERY}")
        gltf = _read_glb(DELIVERY)[0]
        human, mapped, missing = build_human_bones(gltf)
        self.assertEqual(missing, [], f"必需骨仍缺：{missing}")
        self.assertEqual(len(set(mapped) & set(REQUIRED_BONES)), 15, sorted(mapped))

    def test_skirt_bones_stay_out(self):
        if not DELIVERY.exists():
            self.skipTest("交付件不在盘")
        gltf = _read_glb(DELIVERY)[0]
        human, mapped, _missing = build_human_bones(gltf)
        nodes = gltf["nodes"]
        mapped_names = {nodes[v["node"]]["name"] for v in human.values()}
        self.assertNotIn("SkirtB1", mapped_names)
        self.assertNotIn("mixamorig:LeftArmTwist", mapped_names)

    def test_missing_reported_exhaustively(self):
        empty = {"nodes": [{"name": "body_only"}]}
        _human, mapped, missing = build_human_bones(empty)
        self.assertEqual(mapped, set())
        self.assertEqual(sorted(missing), sorted(REQUIRED_BONES))


if __name__ == "__main__":
    unittest.main(verbosity=2)
