"""part_retarget 的纯逻辑测试（不需要 bpy）。

`part_retarget.py` 本体要 Blender，但「哪些骨可以当改派目标」这条判据是纯函数，
而且它踩过一次真实的坑（把头发改派给 NeckTwist01，over_long 3695 → 3991）。
这条判据必须被钉住，否则下次换个人又会把扭骨写进 --to。
"""
import re
import sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rigcheck_util as U  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL = []


def ck(cond, msg):
    if cond:
        print("  ok  %s" % msg)
    else:
        FAIL.append(msg)
        print("  FAIL %s" % msg)


def test_twist_detection():
    print("test_twist_detection")
    yes = ["NeckTwist01", "NeckTwist02", "L_CalfTwist01", "R_ThighTwist02",
           "DEF-thigh_twist.L", "DEF-upper_arm_twist.R.001", "捩り骨"]
    no = ["Head", "Neck", "Spine01", "Waist", "Hip", "twist_bone", "twister"]
    for n in yes:
        ck(U.is_twist_bone(n), "%s 判为扭骨" % n)
    for n in no:
        ck(not U.is_twist_bone(n), "%s 不判为扭骨" % n)


def test_filter_targets():
    print("test_filter_targets")
    kept, dropped = U.filter_targets(["Head", "NeckTwist01", "L_ThighTwist02"])
    ck(kept == ["Head"], "剔除扭骨后只剩 Head（实得 %s）" % kept)
    ck(dropped == ["NeckTwist01", "L_ThighTwist02"], "被剔除的登记在案")
    kept2, dropped2 = U.filter_targets(["Head", "NeckTwist01"], allow_twist=True)
    ck(kept2 == ["Head", "NeckTwist01"] and not dropped2, "allow_twist 时原样放行")
    kept3, _ = U.filter_targets(["Head", "Neck", "Spine02"])
    ck(kept3 == ["Head", "Neck", "Spine02"], "普通骨一个不丢")


def test_from_regex():
    """文档里给的 --from 正则要真的只命中四肢骨。"""
    print("test_from_regex")
    pat = re.compile(r"^(L|R)_(Clavicle|Upperarm|Forearm|Hand)")
    hit = ["R_UpperarmTwist01", "L_Upperarm", "R_Clavicle", "L_ForearmTwist02", "R_Hand"]
    miss = ["Head", "NeckTwist01", "Spine01", "Waist", "L_ThighTwist01", "R_CalfTwist02"]
    for n in hit:
        ck(bool(pat.search(n)), "%s 被 --from 命中" % n)
    for n in miss:
        ck(not pat.search(n), "%s 不被 --from 命中" % n)


if __name__ == "__main__":
    test_twist_detection()
    test_filter_targets()
    test_from_regex()
    print("\n结果：%s" % ("全绿" if not FAIL else "FAIL %d 项" % len(FAIL)))
    raise SystemExit(emit_rc(1 if FAIL else 0))
