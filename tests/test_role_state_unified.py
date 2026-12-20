# -*- coding: utf-8 -*-
"""角色分类覆盖态统一测试（core.partclass 唯一状态）。

背景：审计指出 `bind_audit._ROLE_CLASS` 与 `core.pose_prims._ROLE_CLASS` 是两份缓存，
`bind_audit` / `pose_sweep` 各自实现 enable_role_classification；调用一边后另一边看不到覆盖。
本测试钉住：
  - 覆盖态只有 `core.partclass._ROLE_CLASS` 一份，`pose_prims` / `bind_audit` 是同一对象；
  - `partclass.klass`、`pose_prims.klass`、`bind_audit._kind` 读同一状态；
  - 两处 `enable_role_classification` 都走共享实现，并同步更新 / 清空同一状态。
"""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import part_features, partclass, pose_prims  # noqa: E402
from bind import bind_audit  # noqa: E402
from pose import pose_sweep as ps_compat  # noqa: E402


class _Bone:
    def __init__(self, name, deform=True):
        self.name = name
        self.use_deform = deform


class _Arm:
    def __init__(self, bones):
        self.data = type("D", (), {"bones": bones})()


class RoleStateUnifiedTest(unittest.TestCase):
    def setUp(self):
        partclass.set_role_classes({})

    def tearDown(self):
        partclass.set_role_classes({})

    def test_single_shared_override_state(self):
        self.assertIs(pose_prims._ROLE_CLASS, partclass._ROLE_CLASS)
        self.assertIs(bind_audit._ROLE_CLASS, partclass._ROLE_CLASS)
        partclass.set_role_classes({"mystery_part": "hair"})
        self.assertEqual(partclass.klass("mystery_part"), "hair")
        self.assertEqual(pose_prims.klass("mystery_part"), "hair")
        self.assertEqual(bind_audit._kind("mystery_part"), "hair")
        self.assertEqual(ps_compat.klass("mystery_part"), "hair")

    def test_enable_role_classification_shared_and_clearable(self):
        arm = _Arm([_Bone("DEF-spine"), _Bone("helper", deform=False)])
        diff = [{"name": "X", "role": "head", "conf": 0.9, "by_name": "skin", "by_role": "cloth"}]
        with mock.patch.object(
            part_features, "role_classes",
            side_effect=[({"X": "cloth"}, diff, {"X": "head"}), ({"X": "cloth"}, diff, {"X": "head"}), ({}, [], {})],
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                got = bind_audit.enable_role_classification([], arm, tag="AUDIT")
            self.assertEqual(got, diff)
            self.assertIn("AUDIT ROLECLASS", buf.getvalue())
            self.assertEqual(partclass.klass("X"), "cloth")
            self.assertEqual(pose_prims.klass("X"), "cloth")
            self.assertEqual(ps_compat.klass("X"), "cloth")
            with redirect_stdout(io.StringIO()):
                got2 = ps_compat.enable_role_classification([], arm, tag="SWEEP")
            self.assertEqual(got2, diff)
            self.assertEqual(bind_audit._kind("X"), "cloth")
            with redirect_stdout(io.StringIO()):
                got3 = part_features.enable_role_classification([], arm, tag="SWEEP")
            self.assertEqual(got3, [])
            self.assertEqual(partclass._ROLE_CLASS, {})
            self.assertEqual(bind_audit._kind("X"), partclass.classify("X"))


if __name__ == "__main__":
    unittest.main()