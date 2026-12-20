# -*- coding: utf-8 -*-
"""骨架生成面收敛合同（2026-12-21）。

钉住三件事：
1. 公共建骨入口只有 `run.py skelbuild`，且 `--builder` 只收已裁决的两枚
   （`rig_stub` 整副基线 / `rig_from_obj` 单件手臂链）；两枚都必须在 TOOLS 台账里且文件存在。
2. 不可达的历史分支（`rig_build_lian`）不得再留在 `cmd_skelbuild` 里。
3. 实验/停用脚本必须在文件头自带状态标签，防止被当成通用入口；分层表落在
   `tools/rig/STANDARD.md`，新增 builder 前先改那里和本测试。
"""
import inspect
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import rigcheck_tools as RT  # noqa: E402
import run  # noqa: E402


class SkeletonBuilderSurfaceTest(unittest.TestCase):
    @staticmethod
    def _skelbuild_parser():
        ap = run.build_parser()
        sub = next(a for a in ap._actions if a.__class__.__name__ == "_SubParsersAction")
        return sub.choices["skelbuild"]

    def test_only_two_public_builders(self):
        parser = self._skelbuild_parser()
        builder = next(a for a in parser._actions if a.dest == "builder")
        self.assertEqual(tuple(builder.choices), ("rig_stub", "rig_from_obj"))
        for name in builder.choices:
            meta = RT.TOOLS.get(name)
            self.assertIsNotNone(meta, f"{name} 未登记 TOOLS")
            self.assertTrue((ROOT / meta["file"]).is_file(), meta["file"])
            self.assertNotIn("DEPRECATED", meta.get("purpose", ""), name)
            self.assertNotIn("停用", meta.get("purpose", ""), name)

    def test_skelbuild_has_no_dead_legacy_branch(self):
        src = inspect.getsource(run.cmd_skelbuild)
        self.assertNotIn("rig_build_lian", src,
                         "rig_build_lian 已在 argparse choices 之外，cmd_skelbuild 不再保留死分支")

    def test_legacy_and_experiment_markers(self):
        markers = {
            "rig_build_lian.py": "DEPRECATED",
            "rig_arm_build.py": "已停用",
            "rig_parts.py": "DEPRECATED",
            "rig_min_full.py": "EXPERIMENT",
            "rig_from_component.py": "EXPERIMENT",
            "rig_from_shell.py": "EXPERIMENT",
            "rig_from_uvisland.py": "EXPERIMENT",
            "rig_build_tpose.py": "INTERNAL",
        }
        for fname, marker in markers.items():
            head = (ROOT / "tools" / "rig" / fname).read_text(encoding="utf-8")[:500]
            self.assertIn(marker, head, f"{fname} 文件头缺少状态标签 {marker}")

    def test_standard_maps_all_layers(self):
        txt = (ROOT / "tools" / "rig" / "STANDARD.md").read_text(encoding="utf-8")
        for token in (
            "run.py skelbuild", "rig_stub", "rig_from_obj",
            "rig_geo", "rig_from_joints", "rig_parts2",
            "rig_smart_metarig", "rig_min_full", "rig_build_lian",
        ):
            self.assertIn(token, txt)


if __name__ == "__main__":
    unittest.main()