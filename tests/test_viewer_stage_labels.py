# -*- coding: utf-8 -*-
"""test_viewer_stage_labels.py — 查看器阶段轴不许退回旧词表

背景（2026-12-10 锐评）：控制台顶栏曾把阶段压成 S0–S6 七格、左栏写
「生成侧 S0–S3.5 / 绑定侧 S4–S6」，在 ADR-007（生成 G / 绑定 U 分线）与
G2 阶段命名统一（网页 UV / 拆分→补全 / 网页贴图 / 本地修补）之后全部过期。本测试钉住三件事：
  1) stepper 走 stageLanes 纯函数，不再自己压七格；
  2) 左栏角标用 G-阶段词表（G0–G4 / 绑定侧 U1–U5；旧字母工具别名不再出现在用户可见文案）；
  3) U 车道页门控存在（U1 变体 / U2 形变 / U3–U4 动作）。
"""
from pathlib import Path
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

HERE = Path(__file__).resolve().parent.parent
VIEWER = HERE / "defect_viewer"
FAIL, N = [], [0]


def ok(name, cond):
    N[0] += 1
    if not cond:
        FAIL.append(name)


html = (VIEWER / "index.html").read_text(encoding="utf-8")
app = (VIEWER / "app.js").read_text(encoding="utf-8")
configs = (VIEWER / "js/configs.js").read_text(encoding="utf-8")
texture = (VIEWER / "js/texture.js").read_text(encoding="utf-8")
variant = (VIEWER / "js/variant_reads.js").read_text(encoding="utf-8")
uv = (VIEWER / "js/uv.js").read_text(encoding="utf-8")
lanes = (VIEWER / "js/stage_lanes.js").read_text(encoding="utf-8")

# 1) stepper 不再压七格
ok("stepper 走 stageLanes()", "stageLanes(a)" in app)
ok("stepper 不再 Array(7)", "Array(7)" not in app)
ok("stage_lanes 有 U 页门控", "pageUnlockedByU" in lanes and "U_PAGE_MIN" in lanes)

# 2) 左栏新词表
ok("生成侧标签 G0–G4", "生成侧 · G0–G4" in html)
ok("生成侧旧标签不在用户可见文案", "生成侧 · S" not in html)
ok("绑定侧标签 U1–U5", "绑定侧 · U1–U5" in html)
ok("形变角标 U2", 'aria-label="形变（U2）"' in html)
ok("动作角标 U3/U4", 'aria-label="动作（U3/U4）"' in html)
ok("素材角标 G0", 'aria-label="素材（G0 参考图）"' in html)
ok("变体角标 G1", 'aria-label="变体（G1 白模）"' in html)
ok("UV 角标 G2", 'aria-label="UV / 贴图（G2 贴图）"' in html)
ok("UV 角标旧词不在 aria-label", 'aria-label="UV / 贴图（S' not in html)

# 3) 用户可见文案不再写旧字母工具别名（拼接构造，避免测试自身成为可被检索的旧词）
OLD = ("S" + "4a", "S" + "4b", "S" + "5a", "S" + "5b", "S3." + "5a", "S3." + "5b")
for label, src in (("configs", configs), ("texture", texture), ("variant_reads", variant), ("uv", uv)):
    ok(f"{label} 无旧字母工具别名", all(x not in src for x in OLD))
ok("G2 词表仍在", "G2 贴图" in configs and "G2 贴图" in uv)

print(f"{N[0] - len(FAIL)}/{N[0]} 通过")
for name in FAIL:
    print("  FAIL " + name)
raise SystemExit(emit_rc(1 if FAIL else 0))
