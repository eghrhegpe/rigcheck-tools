# -*- coding: utf-8 -*-
"""test_anim_readout.py — 动画两条通道的「默认值/盲取」静默错读数（R38-F56/F62）

两条病根同族：**参数默认写死、失败被吞**，于是错得没有声音。

  **F56** `anim_render.setup_camera` 把正面轴默认写死 `+Y`（`axis = o.get('axis', 'Y')`），
  脸朝 ±X 的资产（`docs/103` 小春当时实测 ±X）不带 `--axis` 直接跑 → 相机在 +Y 侧，
  等于从侧方拍「正面」，画面/视频里没有任何报错。现在与 `pose_render` / `shot_turnaround`
  同源：显式 `--axis` → `facing.detect_facing` 自动判 → 交付基准 `+Y` 回退（回退会打印原因）。
  同一处还修了取景宽度：脸朝 ±X 时画面横轴是 Y，仍按 `max(size.x, size.z)` 会裁掉肩宽。

  **F62** `animlib_extract` 盲取 `act.slots[0]` 并 `except Exception: pass` —— 多 slot 源
  （骨架 + 相机 / 别的骨架）时可能抢到别人的 slot，每骨读成 rest，再被「丢掉全程恒等」
  过滤成 `bones={}` 的空 clip，且不报错。现在走 `riglib.bind_action`（OB+骨架名精确匹配），
  匹配不到 `SKIP_SLOT` 跳过、全恒等 `CLIP_EMPTY` 不写盘。

跑法：`python _rigcheck\\test_anim_readout.py`（`run.py selftest` 自动收录）
"""
import sys
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
import registry
sys.path.insert(0, str(HERE))
from tools.geometry import facing  # noqa: E402
import riglib  # noqa: E402


# ────────────────────────────────────────────────────────────── 夹具
class _MW:
    """4×4 单位矩阵的替身：Blender 的 `mw @ Vector3` 取仿射结果，这里照同样语义。"""

    def __matmul__(self, v):
        return np.array([v[0], v[1], v[2], 1.0], dtype=float)


class _Bone:
    def __init__(self, name, head):
        self.name = name
        self.head_local = tuple(head)


class _Arm:
    """只带 detect_facing 用到的三样：name / data.bones / matrix_world。"""

    def __init__(self, name, bones):
        self.name = name
        self.data = type("D", (), {"bones": bones})()
        self.matrix_world = _MW()
        self.animation_data = None

    def animation_data_create(self):
        self.animation_data = _AD()
        return self.animation_data


class _AD:
    def __init__(self):
        self.action = None
        self.action_slot = None


class _Slot:
    def __init__(self, ident, target=None):
        self.identifier = ident
        self.target_id = target


class _Act:
    def __init__(self, name, slots=None):
        self.name = name
        self.slots = [] if slots is None else slots


def _rig_facing(x_sign):
    """脚踝→脚趾水平位移指向 ±X 的假骨架（detect_facing 只吃 toe/foot 两根骨）。"""
    return _Arm("Rig", [
        _Bone("DEF-foot.L", (0.0, 0.0, 0.10)),
        _Bone("DEF-toe.L", (0.08 * x_sign, 0.0, 0.05)),
    ])


class TestF56FrontAxis(unittest.TestCase):
    """F56：正面轴解析 + 由朝向派生的相机位移/取景宽度。"""

    def test_parse_explicit_signs(self):
        self.assertEqual(facing.parse_front_axis("+X"), ((1.0, 0.0), "+X"))
        self.assertEqual(facing.parse_front_axis("-x"), ((-1.0, 0.0), "-X"))

    def test_parse_bare_letter_means_positive(self):
        """历史命令行只写单字母（--axis X）：按正方向理解。"""
        self.assertEqual(facing.parse_front_axis("X"), ((1.0, 0.0), "+X"))
        self.assertEqual(facing.parse_front_axis("y"), ((0.0, 1.0), "+Y"))

    def test_vertical_axis_rejected(self):
        """±Z 是上下不是「脸朝哪边」：front=±Z 会让 side/back 退化成零向量（R38-F51）。"""
        for bad in ("Z", "+Z", "-Z", "up", ""):
            vec, why = facing.parse_front_axis(bad)
            self.assertIsNone(vec, f"{bad!r} 不该被当成正面轴")
            self.assertTrue(why, f"{bad!r} 要给出拒绝原因")

    def test_camera_offset_follows_front(self):
        self.assertEqual(facing.front_cam_offset((0.0, 1.0), 10.0), (0.0, 10.0, 0.0))
        self.assertEqual(facing.front_cam_offset((1.0, 0.0), 10.0), (10.0, 0.0, 0.0))
        self.assertEqual(facing.front_cam_offset((1.0, 0.0), 10.0, back=True), (-10.0, 0.0, 0.0))

    def test_ortho_width_switches_axis_with_front(self):
        size = (1.0, 2.0, 1.5)          # 肩宽在 Y：2.0
        self.assertEqual(facing.front_ortho_width(size, (0.0, 1.0)), 1.0)
        self.assertEqual(facing.front_ortho_width(size, (1.0, 0.0)), 2.0)
        # 修前一律 max(size.x, size.z)=1.5 → 脸朝 ±X 时把 2.0 的肩宽裁掉
        self.assertGreater(facing.front_ortho_width(size, (1.0, 0.0)), max(size[0], size[2]))

    def test_resolve_auto_detects_x_facing(self):
        front, src, note = facing.resolve_front(_rig_facing(+1))
        self.assertEqual(front, (1.0, 0.0))
        self.assertTrue(src.startswith("rig(+X via"), src)
        self.assertEqual(note, "")

    def test_resolve_auto_detects_minus_x(self):
        front, src, _ = facing.resolve_front(_rig_facing(-1))
        self.assertEqual(front, (-1.0, 0.0))
        self.assertIn("-X", src)

    def test_override_beats_detection(self):
        """显式 --axis 优先（判据只是默认值，不是最终裁决）。"""
        front, src, note = facing.resolve_front(_rig_facing(+1), "Y")
        self.assertEqual(front, (0.0, 1.0))
        self.assertEqual(src, "override(+Y)")
        self.assertEqual(note, "")

    def test_no_toe_falls_back_with_reason(self):
        """判不出就回退交付基准 +Y，但必须把原因带出来（不静默）。"""
        arm = _Arm("Rig", [_Bone("Spine", (0.0, 0.0, 1.0))])
        front, src, note = facing.resolve_front(arm)
        self.assertEqual(front, facing.FRONT_FALLBACK)
        self.assertEqual(src, "fallback(+Y)")
        self.assertTrue(note, "回退必须写明原因")

    def test_bad_override_falls_back_with_reason(self):
        front, src, note = facing.resolve_front(_rig_facing(+1), "Z")
        self.assertEqual(front, facing.FRONT_FALLBACK)
        self.assertEqual(src, "fallback(+Y)")
        self.assertIn("不是水平正面轴", note)

    def test_anim_render_has_no_hardcoded_default_axis(self):
        """结构钉：anim_render 里不许再出现 `o.get("axis", "Y")` 这类写死默认。"""
        src = registry.find_script(HERE, "anim_render.py").read_text(encoding="utf-8")
        self.assertIn("resolve_front(arm", src)
        self.assertNotIn('o.get("axis", "Y")', src)


class TestF62SlotBinding(unittest.TestCase):
    """F62：slot 归属判定（盲取 slots[0] 的反面）。"""

    def test_multi_slot_picks_own_slot_not_first(self):
        """slots[0] 是相机时，必须挑属于本骨架的那个。"""
        cam = object()
        cam_slot, rig_slot = _Slot("OBCam", cam), _Slot("OBRig")
        act = _Act("act", [cam_slot, rig_slot])
        _ad, got = riglib.bind_action(_Arm("Rig", []), act)
        self.assertIs(got, rig_slot, "盲取 slots[0] 会拿到相机 slot")

    def test_multi_slot_without_own_slot_returns_none(self):
        """多 slot 且没有本骨架的 → None，让调用方如实跳过（不是抢第一个）。"""
        cam_slot = _Slot("OBCam", object())
        other = _Slot("OBOtherRig", object())
        _ad, got = riglib.bind_action(_Arm("Rig", []), _Act("act", [cam_slot, other]))
        self.assertIsNone(got)

    def test_single_slot_bound_to_other_object_is_not_stolen(self):
        cam_slot = _Slot("OBCam", object())
        _ad, got = riglib.bind_action(_Arm("Rig", []), _Act("act", [cam_slot]))
        self.assertIsNone(got, "单 slot 但已绑到别的对象 → 不许抢")

    def test_single_anonymous_slot_still_works(self):
        """FBX 导入的 slot 名是 `OBSlot`、target_id=None —— 必须照旧能用（历史 3 条 clip 走这条）。"""
        slot = _Slot("OBSlot", None)
        _ad, got = riglib.bind_action(_Arm("Rig", []), _Act("act", [slot]))
        self.assertIs(got, slot)

    def test_single_slot_bound_to_self(self):
        arm = _Arm("Rig", [])
        slot = _Slot("OBSlot", arm)
        _ad, got = riglib.bind_action(arm, _Act("act", [slot]))
        self.assertIs(got, slot)

    def test_legacy_action_without_slots(self):
        """4.x 的动作没有 slots：照旧挂 action，返回 None 但不算失配。"""
        arm = _Arm("Rig", [])
        act = _Act("act", [])
        ad, got = riglib.bind_action(arm, act)
        self.assertIsNone(got)
        self.assertIs(ad.action, act)

    def test_extract_no_longer_blind_picks_slot(self):
        """结构钉：盲取 + 吞异常已被 bind_action 取代，空 clip 有出口。"""
        src = (HERE / "anim/anim_lib_extract.py").read_text(encoding="utf-8")
        self.assertNotIn("act.slots[0]", src, "代码里不许再盲取第一个 slot")
        self.assertIn("bind_action(arm, act)", src)
        self.assertIn("SKIP_SLOT", src)
        self.assertIn("CLIP_EMPTY", src)
        self.assertIn('Path(REPO_ROOT) / "_animlib" / "clips"', src,
                      "默认 clips 目录不能随 CWD 漂（从主仓根和 _rigcheck 跑要落到同一处）")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    unittest.main(verbosity=2)
