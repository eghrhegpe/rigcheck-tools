# -*- coding: utf-8 -*-
"""test_bind_views.py — 视觉联审的纯函数（系统 python，不需要 bpy）

钉住三件事：
  1. 预设状态表**条数与骨名**不能悄悄变（改了就是改口径，得有人知道）；
  2. 视角 → 角度映射是确定的（front 必须是从 +Y 看的那一侧，别让「正/背面」互换）；
  3. 对照表布局：行=状态、列=视角，坐标不重叠、不越界。
"""
try:  # bpy 是 Blender 侧运行时：干净 runner / 本机没装时 discover 记 SKIP（真跑见 ci.yml bpy-bind）
    import bpy  # noqa: F401
except ImportError:  # pragma: no cover
    import unittest as _u
    raise _u.SkipTest("缺 bpy：本机没有 Blender 侧运行时（见 bpy_tests.txt）")

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from bind import bind_views as bv    # noqa: E402
try:
    from tools.viewer import sheet as cs
except ImportError as _e:   # blender 的 python 不带 PIL（实测）
    cs = None
    _SHEET_ERR = _e
else:
    _SHEET_ERR = None  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK, BAD = 0, []


def check(n, c, d=""):
    global OK
    if c:
        OK += 1
    else:
        BAD.append((n, d))


# 1 预设
arms = bv.preset_states("arms")
check("arms 8 格（rest + 7）", len(arms) == 8, str(len(arms)))
check("arms 首个是 rest", arms[0][0] == "rest" and arms[0][1] is None)
check("arms 覆盖左右臂", {b for _, b, _, _ in arms if b} >= {"DEF-upper_arm.L", "DEF-upper_arm.R"})
arms2 = bv.preset_states("arms")
check("预设确定性", [x[0] for x in arms] == [x[0] for x in arms2])

probe = bv.preset_states("probe")
check("probe 9 根", len(probe) == 9, str(len(probe)))
check("probe 骨名都在默认表里", all(b in bv.PROBE_BONES for _, b, _, _ in probe))
check("probe 每格 45°", all(ax == 45 for _, _, ax, _ in probe))
check("probe 缩略名不重复", len({s for s, _, _, _ in probe}) == 9,
      str([s for s, _, _, _ in probe]))

parts = bv.preset_states("parts")
check("parts 只有 rest", len(parts) == 1 and parts[0][0] == "rest")
check("未知预设退回 arms", len(bv.preset_states("nonsense")) == len(arms))

# 2 视角
check("front = 0°（从 +Y 看）", bv.view_angle("front") == (0, 0))
check("back = 180°", bv.view_angle("back") == (180, 0))
check("left/right 相反", bv.view_angle("left")[0] == -bv.view_angle("right")[0])
check("q34 有偏航", bv.view_angle("q34")[0] == 35)
check("未知视角退回 front", bv.view_angle("nope") == (0, 0))

# 2b 取景跨度：正方形/宽件在竖幅、横幅与斜视角下都不得裁边
cube = [(x, y, z) for x in (-1.0, 1.0) for y in (-1.0, 1.0) for z in (-1.0, 1.0)]
for label, views, rw, rh in (("竖幅三视", ["front", "right", "back"], 420, 600),
                             ("横幅三视", ["front", "right", "back"], 600, 420),
                             ("斜视角 q34", ["front", "q34"], 420, 600)):
    span = bv.view_framing_span(cube, views, rw, rh, margin=1.18)
    aspect = rw / rh
    fits = span * aspect >= 2.0 * 1.18 - 1e-6 and span >= 2.0 * 1.18 - 1e-6
    check("取景跨度 %s 不裁边" % label, fits, "span=%.3f aspect=%.3f" % (span, aspect))

# 3 图/表布局
W, H, pos = cs.layout_grid(3, 2, 420, 600, 40, 12, 74)
check("布局给出 6 格", len(pos) == 6)
check("布局宽高合理", W == 12 + 2 * (420 + 12) and H == 74 + 12 + 3 * (600 + 40 + 12),
      "%dx%d" % (W, H))
check("格不重叠", len(set(pos)) == 6)
check("格在画布内", all(0 <= x <= W - 420 and 0 <= y <= H - 600 for x, y in pos))
check("行优先：第二格在右边", pos[1][0] > pos[0][0] and pos[1][1] == pos[0][1])
check("换行：第 3 格在下一行最左", pos[2][0] == pos[0][0] and pos[2][1] > pos[0][1])

# 4 标题
cap = cs.tile_caption({"state": "L_up90", "bone": "DEF-upper_arm.L", "deg": 90,
                       "read": "max 26.7mm / 4596v"}, "front")
check("标题含状态/骨/角度/视角/读数",
      all(k in cap for k in ("L_up90", "upper_arm.L", "+90°", "front", "26.7mm")), cap)
check("标题不带 DEF- 前缀（省宽度）", "DEF-" not in cap, cap)
cap2 = cs.tile_caption({"state": "rest"}, "side")
check("rest 标题不出现 None", "None" not in cap2 and "°" not in cap2, cap2)
cap3 = cs.tile_caption({"state": "rest", "labels": {"front": "front · C3 fail"}}, "front")
check("显式 labels 优先", cap3 == "front · C3 fail", cap3)

# 5 新增显式阶段边界：自定义状态解析 / 选项解析
rows = bv.parse_custom_states("Spin=Label:45X,B:10:20,Twist:45Y")
check("自定义状态标签/单轴/双轴解析",
      rows == [("Spin", "Label", 45.0, 0.0, 0.0), ("B", "B", 10.0, 0.0, 20.0),
               ("Twist", "Twist", 0.0, 45.0, 0.0)], str(rows))
opts, rc0 = bv.parse_view_options({"outdir": "/tmp/v", "preset": "parts", "res": "100x200",
                                   "heat": "1", "quiet": "1"})
check("选项解析：preset/res/heat/quiet", rc0 == 0 and opts is not None
      and (opts.rw, opts.rh) == (100, 200) and opts.heat and opts.quiet
      and len(opts.states) == 1 and opts.views == ["front", "right", "back"])
opts2, rc2 = bv.parse_view_options({"outdir": "/tmp/v", "states": "A=Lab:30X", "views": "front"})
check("选项解析：自定义 states", rc2 == 0 and opts2.states == [("A", "Lab", 30.0, 0.0, 0.0)])
bad, rcb = bv.parse_view_options({"outdir": "/tmp/v", "views": "nope"})
check("非法视角返回 rc=2 且不出选项", rcb == 2 and bad is None)
bad2, rcb2 = bv.parse_view_options({})
check("缺 outdir 返回 rc=2", rcb2 == 2 and bad2 is None)

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    raise SystemExit(emit_rc(1))
print("OK %d 项（预设/视角/布局/标题）" % OK)
