# -*- coding: utf-8 -*-
"""test_flow_args.py — 「流程默认带截图」这条不能被下一个人改回去（系统 python）"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from bind import bind_flow_args as fa  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK, BAD = 0, []


def check(n, c, d=""):
    global OK
    if c:
        OK += 1
    else:
        BAD.append((n, d))


check("默认开图", fa.views_enabled({}) is True)
check("--no-views 关", fa.views_enabled({"no-views": "1"}) is False)
check("--no-views 0 仍开", fa.views_enabled({"no-views": "0"}) is True)

a = fa.views_args({}, "/w/x")
check("argv 以 -- 开头", a[0] == "--", str(a[:3]))
check("默认 preset=arms", a[a.index("--preset") + 1] == "arms")
check("默认双视角", a[a.index("--views") + 1] == "front,side")
check("默认带热力", "--heat" in a)
check("默认热力量程=自动(0)", a[a.index("--heat-max") + 1] == "0")
check("默认 outdir 落在 work/views", a[a.index("--outdir") + 1] == "/w/x/views")
check("tag 可传", fa.views_args({}, "/w", tag="u2b")[fa.views_args({}, "/w").index("--tag") + 1] == "u2b")

b = fa.views_args({"views-heat": "0", "views-preset": "probe", "views-cams": "front,q34",
                   "views-res": "300x420", "views-out": "/t"}, "/w")
check("关热力", "--heat" not in b)
check("preset 覆盖", b[b.index("--preset") + 1] == "probe")
check("视角覆盖", b[b.index("--views") + 1] == "front,q34")
check("分辨率覆盖", b[b.index("--res") + 1] == "300x420")
check("outdir 覆盖", b[b.index("--outdir") + 1] == "/t")
check("每次都是新列表", fa.views_args({}, "/w") is not fa.views_args({}, "/w"))

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（默认出图/关闭开关/覆盖项）" % OK)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
