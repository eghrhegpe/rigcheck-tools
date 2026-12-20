# AI生成
"""test_uv_verdict — glb_uv_peek.grade() 的三问判词回归测试（2026-12-01，REV 2026-12-01b）

**背景**：旧 verdict 只由「岛数>200」一个条件决定，16 份 UV 读数 100% 输出同一句话
（`岛数超标 → 只可结构型平涂, 禁采样型取色`），页面上等于零信息；而且它对**已经带生成端贴图的交付件**
喊「禁采样」——那是我们根本不做的事（贴图由生成端/G2 网页贴图 提供，本地不取色）。旧「会糊岛」还只数岛、
不看面积，于是莲 113 个 32² 碎贴片岛与「整片裙摆糊」被写成同一类红线。

**本测试钉住四件事**：
1. 三问各自独立出码：方法（岛数）≠ 观感（会糊面积）≠ 成本（材质数/显存/2 的幂）；
2. 「会糊」按**占表面面积**分 BLUR_MAJOR / BLUR_MINOR，岛数多少本身不升级为红线；
3. 主判词只由观感+成本两轨取最严重，方法约束与「无贴图」是状态不是缺陷（NO_UV 除外，它是结构阻断）；
4. 严重度排序 NO_UV > BLUR_MAJOR > NON_POT > DRAWCALL_BAD > DRAWCALL_WARN > BLUR_MINOR。

真件数字取自 `reports/uv/…`（REV 2026-12-01b 重跑后原样抄入）；`BIG_BLUR` 是合成用例——
16 份真读数的低密度岛最多只占表面 0.081%，真树里目前没有「大面积会糊」样本，
合成一条是为了锁住 BLUR_MAJOR 分支不被实测数据饿死。

用法：
    python _rigcheck\\test_uv_verdict.py       # 退出码 0 = 全过
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio      # noqa: E402
ensure_utf8_stdio()
from tools.glb.glb_uv_peek import grade                    # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

KOHARU = dict(vt=179690, islands=1265, spread_x=8.9, isl_median=22675.4, isl_worst=1104.1,
              worst_major=4901.0, blur_n=0, blur_area_pct=0.0, materials=1,
              total_texels=50331648, pot_ok=True)
LIAN = dict(vt=54577, islands=6549, spread_x=10.0, isl_median=3971.1, isl_worst=1.2,
            worst_major=2554.9, blur_n=113, blur_area_pct=0.081, materials=103,
            total_texels=4849664, pot_ok=True)
CONGYU_TEX = dict(vt=37340, islands=945, spread_x=7.5, isl_median=7511.0, isl_worst=258.2,
                  worst_major=644.8, blur_n=10, blur_area_pct=0.002, materials=1,
                  total_texels=4194304, pot_ok=True)
BIG_BLUR = dict(LIAN, blur_area_pct=3.0, worst_major=210.0, materials=1)

CASES = [
    # (名称, 度量, 期望 方法码, 期望 观感码, 期望 成本码, 期望 主判词码)
    ("白模零 UV → 结构阻断，三轨都不给观感结论",
     dict(vt=0, islands=0, materials=0, total_texels=0),
     "NO_UV", "NO_TEX", "OK", "NO_UV"),
    ("小春：岛数超标 + 极差 8.9× 但密度干净 → 主判词仍 PASS（不制造新常量）",
     KOHARU, "SAMPLE_FORBIDDEN", "OK", "OK", "PASS"),
    ("莲：113 个低密度岛只占表面 0.081% → 降级，红线是 103 draw call",
     LIAN, "SAMPLE_FORBIDDEN", "BLUR_MINOR", "DRAWCALL_BAD", "DRAWCALL_BAD"),
    ("丛雨 textured：10 岛低密度但占表面 0.002% → 同样是碎贴片",
     CONGYU_TEX, "SAMPLE_FORBIDDEN", "BLUR_MINOR", "OK", "BLUR_MINOR"),
    ("合成大面积糊（占表面 3%、大岛最糊 210）→ 才升级 BLUR_MAJOR",
     BIG_BLUR, "SAMPLE_FORBIDDEN", "BLUR_MAJOR", "OK", "BLUR_MAJOR"),
    ("岛数达标 + 密度干净 → 全绿 PASS",
     dict(KOHARU, islands=150, spread_x=2.0), "SAMPLE_OK", "OK", "OK", "PASS"),
    ("非 2 的幂贴图 → 成本轨 NON_POT（AGENTS mipmap 硬规矩）",
     dict(KOHARU, islands=150, spread_x=2.0, pot_ok=False), "SAMPLE_OK", "OK", "NON_POT", "NON_POT"),
    ("无贴图件（零 texel）→ 观感不给结论，也不算缺陷",
     dict(KOHARU, total_texels=0, spread_x=2.0), "SAMPLE_FORBIDDEN", "NO_TEX", "OK", "PASS"),
]


def main() -> int:
    fail = 0

    def chk(name, cond, detail):
        nonlocal fail
        print(f"  {'PASS' if cond else 'FAIL'}  {name:58s} {detail}")
        fail += 0 if cond else 1

    for name, m, w_method, w_quality, w_cost, w_prim in CASES:
        g = grade(m)
        chk(name, g["method_code"] == w_method and g["quality_code"] == w_quality
            and g["cost_code"] == w_cost and g["verdict_code"] == w_prim,
            f"方法={g['method_code']} 观感={g['quality_code']} 成本={g['cost_code']} 主={g['verdict_code']}")

    g = grade(LIAN)
    chk("莲观感文本自带面积口径（不是只报岛数）", "占表面" in g["quality"], g["quality"])
    chk("成本文本同时说 draw call 与显存", "103 draw call" in g["cost"] and "MB 显存" in g["cost"], g["cost"])
    g = grade(BIG_BLUR)
    chk("大面积糊给出处置（扩 UV / known_limits）", "known_limits" in g["quality"], g["quality"])
    g = grade(KOHARU)
    chk("方法文本承认「直接用生成端贴图不受限」", "不受限" in g["method"], g["method"])
    chk("小春主判词不再是「岛数超标」", "超标" not in g["verdict"], g["verdict"])
    chk("成本文本给显存实数（50.3M texel → 201MB）", "201 MB" in g["cost"], g["cost"])
    chk("极差不升级为红线，只留在观感文本里（防「人人相同」复发）",
        grade(KOHARU)["verdict_code"] == "PASS" and "反投不可" in grade(KOHARU)["quality"],
        grade(KOHARU)["verdict_code"])
    g = grade(dict(vt=0, islands=0, materials=0, total_texels=0))
    chk("NO_UV 压过一切", g["verdict_code"] == "NO_UV", g["verdict"])

    print("test_uv_verdict:", "ALL PASS" if not fail else f"{fail} FAIL")
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
