# -*- coding: utf-8 -*-
"""腿长对账的纯函数判据（不启 Blender）。

钉的是这一轮真正学到的事：**假读数比没读数更坏**。
koharu_dessert 那件上，「切片找双腿分叉」在 0.28–0.56H 带了 14 个切片全部「满足条件」——
它量到的是前后裙片之间的空隙，不是两腿之间，于是给出裆高 0.537H（生理 0.44–0.47H）、
精度 0.1mm 的无意义数字。所以先判「腿有没有被裙子包住」，包住就拒绝出裆高。
"""
import sys
import types

HERE = __file__.rsplit("/tests/", 1)[0]
if HERE not in sys.path:
    sys.path.insert(0, HERE)
# leg_ledger 顶部 import bpy；这里只需要它的纯函数，桩掉即可（bpy.data 只在函数体内用）
sys.modules.setdefault("bpy", types.ModuleType("bpy"))

import leg_ledger as LL


def test_ankle_bands():
    assert LL.ankle_verdict(0.039)[0] == "ANKLE_OK"     # 内踝生理值
    assert LL.ankle_verdict(0.050)[0] == "ANKLE_OK"     # 外踝生理值
    assert LL.ankle_verdict(0.010)[0] == "ANKLE_TOO_LOW"
    assert LL.ankle_verdict(0.090)[0] == "ANKLE_TOO_HIGH"
    for p in (0.025, 0.055):                            # 带端点算通过
        assert LL.ankle_verdict(p)[0] == "ANKLE_OK", p


def test_cover_rejects_skirt():
    """实测 koharu_dessert 的比值是 3.96（裙摆 1897mm vs 腿段 479mm）。"""
    ok, why = LL.cover_verdict(3.96)
    assert ok, why
    assert "素体源网格" in why, why                     # 必须指出出路，不能只说「测不了」
    assert "4.0 倍" in why, why


def test_cover_accepts_bare_legs():
    ok, why = LL.cover_verdict(1.2)
    assert not ok and why == "", (ok, why)


def test_cover_boundary():
    assert LL.cover_verdict(2.5)[0] is True             # 边界算覆盖（宁可拒绝）
    assert LL.cover_verdict(2.49)[0] is False


def test_spill_points_at_bone_not_weights():
    """归因方向是本轮踩到的坑：+7.5%H 时第一版判词说「权重在管腹部」，
    但权重上界 0.544H 恰好贴着生理髋 0.53H——是骨架髋放低了。判词必须指骨架。"""
    v, why = LL.spill_verdict(0.075, 89.0)
    assert v == "HIP_BONE_LOW", v
    assert "骨架" in why and "89" in why, why
    assert "权重覆盖到髋关节以上" not in why, why


def test_spill_bands():
    assert LL.spill_verdict(0.010, 12.0)[0] == "WEIGHT_OK"
    assert LL.spill_verdict(0.030, 36.0)[0] == "WEIGHT_OK"      # 边界算通过
    assert LL.spill_verdict(-0.050, -60.0)[0] == "WEIGHT_SHORT"


def test_constants():
    assert LL.BAND == (0.04, 0.08)                      # 股骨头 0.53H − 裆 0.47H，±0.02
    assert LL.GAP_MM == (20.0, 90.0)
    lo, hi = LL.BAND
    assert lo < 0.06 < hi, "生理值必须落在带内"


def test_crotch_scan_empty():
    zc, gw, n = LL.crotch_scan([], 0.0, 1.0)
    assert zc is None and gw is None, (zc, gw)


CASES = [("踝骨三档", test_ankle_bands),
         ("裙摆拒绝", test_cover_rejects_skirt),
         ("裸腿放行", test_cover_accepts_bare_legs),
         ("覆盖边界", test_cover_boundary),
         ("归因指骨架", test_spill_points_at_bone_not_weights),
         ("spill 三档", test_spill_bands),
         ("常量自洽", test_constants),
         ("空件不崩", test_crotch_scan_empty)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("腿长对账 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
