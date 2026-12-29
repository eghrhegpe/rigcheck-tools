# -*- coding: utf-8 -*-
"""obj_facing 人话说明回归测试：区分「角色正面朝向」与「相机站位侧 / 视线方向」。

背景：旧输出只写 `结论 : 面朝 -X` 和 `图 : ...cand_a.png`，而 render_candidates 用的是
未乘方向票 d 的原始轴 `fit['fb_axis']`，导致 `front` 标签与 cand_a/cand_b 相机站位关系不定，
人读极易把相机视线方向或相机站位侧误当成角色正面朝向。
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from core import obj_facing  # noqa: E402


def _fake_result(front="-X", back="+X", frame="blender-world"):
    return {
        "ok": True, "file": "demo.obj", "verts": 1000, "frame": frame,
        "up_axis": "Z" if frame == "blender-world" else "Y", "height_m": 1.0,
        "extents_m": [0.24, 0.76, 1.0], "cloud": {"weld_nv": 1000},
        "lr_axis_theta_deg": 90.0, "mirror_iou": 0.956, "mirror_iou_worst": 0.64,
        "mirror_iou_contrast": 1.5, "voxel_mm": 4.7, "span_lr_mm": 240, "span_fb_mm": 210,
        "front": front, "back": back, "front_axis_dev_deg": 0.0,
        "axis_confidence": "HIGH", "sign_confidence": "MEDIUM", "confidence": "MEDIUM",
        "verdict": "OK", "candidates": [front],
        "cues": {"s1_flat_side": {"dir": -1, "strength": 1.0, "conf": "MEDIUM", "vote": "-"},
                 "s1_bands": [], "c1_head_centroid": [], "c2_torso_peaks": []},
        "notes": [], "note": "测试口径",
        "renders": ["/tmp/demo_cand_a.png", "/tmp/demo_cand_b.png"],
    }


class TestObjFacingPlainWording(unittest.TestCase):
    def test_human_axis_format(self):
        self.assertEqual(obj_facing._human_axis("-X"), "X-")
        self.assertEqual(obj_facing._human_axis("+X"), "X+")

    def test_plain_summary_states_role_front_and_frame(self):
        s = obj_facing.plain_facing_line(_fake_result("-X", "+X"))
        self.assertIn("本朝向脚本认为：角色正面朝 X-", s)
        self.assertIn("背面朝 X+", s)
        self.assertIn("Blender 世界坐标", s)
        s_file = obj_facing.plain_facing_line(_fake_result("-X", "+X", frame="file"))
        self.assertIn("文件本地坐标", s_file)

    def test_render_candidate_notes_align_camera_side_and_view_dir(self):
        r = _fake_result("-X", "+X")
        notes = obj_facing.render_candidate_notes(r)
        self.assertEqual(len(notes), 2)
        # cand_a：站在脚本认为的正面侧（X- 侧），朝 X+ 看，拍到 X- 外侧
        self.assertIn("cand_a", notes[0])
        self.assertIn("相机放在 X- 侧", notes[0])
        self.assertIn("镜头朝 X+ 看", notes[0])
        # cand_b：站在反侧（X+ 侧），朝 X- 看
        self.assertIn("cand_b", notes[1])
        self.assertIn("相机放在 X+ 侧", notes[1])
        self.assertIn("镜头朝 X- 看", notes[1])

    def test_render_text_includes_plain_lines(self):
        txt = obj_facing.render(_fake_result("-X", "+X"))
        self.assertIn("本朝向脚本认为：角色正面朝 X-", txt)
        self.assertIn("相机放在 X+ 侧", txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
