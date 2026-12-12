# -*- coding: utf-8 -*-
"""test_pose_util.py — 约束静音账本（假对象，系统 python 直接跑）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pose import pose_util as pu    # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK, BAD = 0, []


def check(n, c, d=""):
    global OK
    if c:
        OK += 1
    else:
        BAD.append((n, d))


class C:
    def __init__(self, m): self.mute = m
class PB:
    def __init__(self, name, mutes): self.name, self.constraints = name, [C(m) for m in mutes]

a = PB("DEF-upper_arm.L", [False, True])
b = PB("DEF-upper_arm.R", [False])
check("静音返回个数", pu.mute(a) == 2)
check("全静音生效", all(c.mute for c in a.constraints))
check("记账一根", pu.muted_bones() == ["DEF-upper_arm.L"], str(pu.muted_bones()))
check("重复静音不重复记账", pu.mute(a) == 2 and pu.muted_bones() == ["DEF-upper_arm.L"])
pu.mute(b)
check("两根都记账", pu.muted_bones() == ["DEF-upper_arm.L", "DEF-upper_arm.R"])
check("还原个数", pu.unmute_all() == 3)
check("原始 mute 状态还原（False 仍 False）",
      [c.mute for c in a.constraints] == [False, True], str([c.mute for c in a.constraints]))
check("还原后账本清空", pu.muted_bones() == [])
check("重复还原幂等", pu.unmute_all() == 0)

class Empty:
    name = "no_cons"
    constraints = []
check("无约束的骨不炸", pu.mute(Empty()) == 0)
pu.unmute_all()

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（静音/还原/幂等/无约束）" % OK)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
