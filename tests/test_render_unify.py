# -*- coding: utf-8 -*-
"""test_render_unify.py — 渲染口径单源（ADR-009 §二十.39）

判据：色带唯一、消费者登记齐全、lint 无漂移。纯 Python，不需要 bpy。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np          # noqa: E402
from tools.viewer import render_common as rc  # noqa: E402
import toollint             # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL = []


def check(name, cond, detail=""):
    if not cond:
        FAIL.append((name, detail))
    print(("  OK " if cond else "  FAIL ") + name)


# ── 色带：蓝=不动，黄≈2×，红≥3.5×；单调、端点不能抢错 ────────────────────────
c0 = rc.stretch_cmap(1.0)
check("色带 t=1.0 是纯蓝（不动）", c0[0] < 0.05 and c0[1] < 0.05 and c0[2] > 0.9, c0)
c3 = rc.stretch_cmap(4.0)
check("色带 t≥3.5 是纯红", c3[0] > 0.9 and c3[1] < 0.05 and c3[2] < 0.05, c3)
arr = rc.stretch_cmap([1.0, 1.5, 2.0, 2.5, 3.0, 4.0])
check("红色分量随拉伸单调不减", bool((np.diff(arr[:, 0]) >= -1e-9).all()), arr[:, 0])
check("蓝色分量随拉伸单调不增", bool((np.diff(arr[:, 2]) <= 1e-9).all()), arr[:, 2])
check("t<1 被夹到 1.0（收缩不骗红）",
      np.allclose(rc.stretch_cmap(0.5), rc.stretch_cmap(1.0)))
check("二维输入按行返回（供 foreach_set）", rc.stretch_cmap(np.full((3, 4), 3.5)).shape == (3, 4, 4))

# ── 消费者登记：新脚本不许绕过单源 ───────────────────────────────────────────
check("stretch_view 已登记为渲染消费者", "tools/viewer/stretch_view.py" in toollint.RENDER_CONSUMERS,
      toollint.RENDER_CONSUMERS)
drift = toollint.check_render_common_mirror(HERE)
check("口径 lint 无漂移", drift == [], drift)

for fn in ("setup_gray_workbench", "setup_tex_eevee", "create_ortho_cam", "render_to",
           "stretch_cmap"):
    check("render_common 暴露 %s()" % fn, hasattr(rc, fn))

sv = (HERE / "tools/viewer/stretch_view.py").read_text(encoding="utf-8")
check("stretch_view 用 create_ortho_cam（不自建相机）", "create_ortho_cam" in sv)
check("stretch_view 用 render_to 出图（不直接 ops.render）", "render_to(" in sv)
check("stretch_view 不自设 engine/光照", "render.engine" not in sv and "lights.new(" not in sv)

sec = (HERE / "section" / "section_compare.py").read_text(encoding="utf-8")
check("section_compare 已登记为渲染消费者", "section/section_compare.py" in toollint.RENDER_CONSUMERS)
check("section_compare 走 setup_section_workbench", "setup_section_workbench" in sec)
check("section_compare 走 render_to 出图", "render_to(" in sec)
check("section_compare 不再新建相机", "cameras.new(" not in sec)
check("section_compare 不再内联 engine/光照", "render.engine" not in sec and "lights.new(" not in sec)
check("section_compare 两处出图都并入单源（俯切 + 斜拍）",
      sec.count("render_to(") == 2 and sec.count("setup_section_workbench") == 2)

rig = (HERE / "riglib.py").read_text(encoding="utf-8")
check("riglib 已登记为渲染消费者", "riglib.py" in toollint.RENDER_CONSUMERS)
check("riglib 走 create_ortho_cam（不再 cameras.new）",
      "create_ortho_cam" in rig and "cameras.new(" not in rig)
check("riglib 走 setup_mat_workbench", "setup_mat_workbench" in rig)
check("riglib 不再内联 engine/光照", "render.engine" not in rig and "lights.new(" not in rig)
check("MATERIAL 口径显式透明底（修过的回归，别退回去）",
      'film_transparent = True' in (HERE / "tools/viewer/render_common.py").read_text(encoding="utf-8"))

if FAIL:
    print("FAILED %d" % len(FAIL))
    for n, d in FAIL:
        print("  -", n, d)
    sys.exit(1)
print("渲染口径单源 %d 项全过" % 26)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
