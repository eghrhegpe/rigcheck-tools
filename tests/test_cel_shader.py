# -*- coding: utf-8 -*-
"""test_cel_shader.py — cel 预览的纯判据（系统 python 可跑，不需要 bpy）

为什么要有（docs/1108 T6）：cel 是**迭代档**，不判验收。它的判据只有两条：
1. 色阶本身是四阶中调（基色归一化别把四阶挤成一档——实测近白件渲成一张白图）；
2. 「不判验收」是代码里写死的，不是文档里的口头承诺：
   `--cel` 跳 `view_selfcheck`、manifest 顶层与条目都 `acceptance=false`、目录 defaults 到 `shots_cel_*`。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import registry  # noqa: E402

from tools.body import cel_shader as C  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK, BAD = 0, []


def check(name, cond, detail=""):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, detail))


def near(a, b, eps=1e-6):
    return all(abs(x - y) <= eps for x, y in zip(a, b))


# ── 基色归一化：四阶必须落在中调，且保色相 ──
check("白基色 → 0.58 中调", near(C._norm_base((1.0, 1.0, 1.0)), (0.58, 0.58, 0.58)),
      str(C._norm_base((1.0, 1.0, 1.0))))
check("保色相（0.9/0.45/0 → 0.58/0.29/0）",
      near(C._norm_base((0.9, 0.45, 0.0)), (0.58, 0.29, 0.0), 1e-9))
check("黑/None → 中性灰且中调", min(C._norm_base(None)) > 0.5 and max(C._norm_base(None)) <= 0.58 + 1e-9,
      str(C._norm_base(None)))

# ── 四阶：4 档、单调、末档=基色 ──
base = C._norm_base((1.0, 1.0, 1.0))
steps = C._steps(base)
check("四阶数量", len(steps) == 4, str(len(steps)))
check("四阶单调递增", all(steps[i][0] < steps[i + 1][0] for i in range(3)))
check("末档 = 基色（不削顶）", near(steps[-1][:3], base))
check("首档 < 末档一半（暗部读得出）", steps[0][0] < base[0] * 0.5, str(steps[0][0]))
check("CONSTANT 档位严格递增", all(C._STEP_POS[i] < C._STEP_POS[i + 1] for i in range(3)))

# ── 「不判验收」必须在代码里 ──
run_src = ((HERE / "infrastructure" / "registry" / "cli_parser.py").read_text(encoding="utf-8")
           + (HERE / "tools" / "viewer" / "shot_cmd.py").read_text(encoding="utf-8"))
st_src = registry.find_script(HERE, "shot_turnaround.py").read_text(encoding="utf-8")
sl_src = (HERE / "tools" / "viewer" / "shotlib.py").read_text(encoding="utf-8")
check("run.py 有 --cel 入口", 'sh.add_argument("--cel"' in run_src)
check("run.py 默认落 shots_cel_*", 'f"shots_cel_{p.stem}"' in run_src)
check("run.py --cel 跳 view_selfcheck", 'mode != "cel"' in run_src)
check("run.py 校验 manifest acceptance=false", "_cel_manifest(" in run_src and 'doc.get("acceptance") is not False' in run_src)
check("shot_turnaround 传 acceptance=(not a.cel)", "acceptance=(not a.cel)" in st_src)
check("cel 材质只改内存（无 save_mainfile 调用）",
      ".save_mainfile(" not in (HERE / "tools/body/cel_shader.py").read_text(encoding="utf-8"))
check("shotlib 条目带 acceptance", '"acceptance": bool(acceptance)' in sl_src)
check("shotlib 顶层 acceptance=全条目与", 'doc["acceptance"] = all(' in sl_src)
check("hair 三件套默认关（参数 action=store_true）", 'sh.add_argument("--cel-hair", action="store_true"' in run_src)

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（cel 基色归一化 + 四阶 + 迭代档代码边界）" % OK)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
