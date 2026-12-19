# -*- coding: utf-8 -*-
"""动画动作绑定/帧窗契约测试：probe 与 defect_export 必须共用同一实现。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from anim.anim_action_eval import action_window  # noqa: E402


class _Act:
    def __init__(self, rng):
        self.frame_range = rng


def test_action_window_rounds_and_steps():
    frames, f0, f1 = action_window(_Act((1.4, 10.6)), step=3)
    assert (f0, f1) == (1, 11)
    assert frames == [1, 4, 7, 10], frames
    # 非正 step 不得死循环；按 1 帧逐步
    frames, _, _ = action_window(_Act((0.0, 2.0)), step=0)
    assert frames == [0, 1, 2], frames


def test_probe_and_defect_export_use_shared_action_layer():
    probe = (HERE / "anim/anim_probe.py").read_text(encoding="utf-8")
    defect = (HERE / "anim/anim_defect_export.py").read_text(encoding="utf-8")
    action = (HERE / "anim/anim_action_eval.py").read_text(encoding="utf-8")
    assert "from anim_action_eval import action_window, prepare_action" in probe
    assert "from anim_action_eval import action_window, prepare_action" in defect
    assert "clear_pose(arm, keep_mode=True)" in action
    # 两个探针不得各自再写 NLA 映射或 clear_pose + solo_action 编排
    assert "nla_map = {}" not in probe and "nla_map = {}" not in defect
    assert "solo_action" not in probe.replace("nla_action_map", "")
    assert "bind_action(" not in defect
    assert "nla_action_map(arm)" in probe and "nla_action_map(arm)" in defect
    assert "action_window(act, step)" in probe
    assert "action_window(act, a.step)" in defect


def test_clip_suite_has_main_guard_and_pose_probe_imports_package():
    clip = (HERE / "anim/anim_clip_suite.py").read_text(encoding="utf-8")
    pose = (HERE / "pose/pose_foot_roll_probe.py").read_text(encoding="utf-8")
    assert 'if __name__ == "__main__":\n    main()' in clip
    assert 'spec_from_file_location' not in pose
    assert 'from anim import anim_clip_suite as m' in pose
    assert 'out_path = argv[0] if argv else None' in clip


CASES = [("动作帧窗取整与步长", test_action_window_rounds_and_steps),
         ("probe/defect_export 共用动作层", test_probe_and_defect_export_use_shared_action_layer),
         ("clip_suite 入口守卫与标准导入", test_clip_suite_has_main_guard_and_pose_probe_imports_package)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("动作动作层契约 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
