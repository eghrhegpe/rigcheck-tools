"""批39：绑前闸门 core/prebind.py 的钉子测试（无 bpy，纯骨点）。"""
import sys

import numpy as np

from core.prebind import (BONE_GAP_FAIL, BONE_GAP_OK, DROOP_FAIL, DROOP_OK,
                          droop_deg, report, seg_point_dist, verdict)

OKS = []


def ok(c, n):
    assert c, n
    OKS.append(n)


def test_droop():
    ok(abs(droop_deg([0, 0, 0], [100, 0, 0])) < 0.01, "水平为 0°")
    ok(abs(droop_deg([0, 0, 0], [0, 0, -100]) - 90.0) < 0.01, "全垂为 90°")
    ok(abs(droop_deg([0, 0, 0], [100, 0, -100]) - 45.0) < 0.01, "45° 下倾")


def test_bone_gap():
    ok(abs(seg_point_dist([0, 0, 50], [0, 0, 0], [0, 0, 100]) - 0.0) < 0.01, "点在段上=0")
    ok(abs(seg_point_dist([30, 0, 50], [0, 0, 0], [0, 0, 100]) - 30.0) < 0.01, "正侧 30mm")
    ok(abs(seg_point_dist([0, 0, 150], [0, 0, 0], [0, 0, 100]) - 50.0) < 0.01, "端点外取端点")


def test_verdict_bands():
    ok(verdict(5.6, 409.2) == "OK", "T 姿参照判 OK")
    ok(verdict(12.8, 395.9) == "OK", "koharu 12.8°/396mm 判 OK")
    for dj, bg, name in ((54.4, 88.1, "fangnai"), (81.2, 31.6, "luhua"),
                         (65.2, 101.8, "congyu"), (74.1, 85.3, "matsuri_tripo")):
        ok(verdict(dj, bg) == "WARN", name + " A 姿一律 WARN（要掩码+复核）")
    ok(verdict(88.0, 12.0) == "FAIL", "垂死贴腿判 FAIL")
    ok(verdict(DROOP_OK, BONE_GAP_OK) == "OK", "双边界归 OK")
    ok(verdict(DROOP_FAIL, BONE_GAP_OK) == "FAIL", "下垂角到线归 FAIL")
    ok(verdict(DROOP_OK, BONE_GAP_FAIL) == "FAIL", "骨距到线归 FAIL")
    ok(verdict(None, 100) == "UNDECIDED", "缺输入不硬判")


def test_report():
    r = report([0, 0, 0], [100, 0, -100], [120, 0, -60], [0, 0, -200], [0, 0, -400])
    ok(r["verdict"] in ("OK", "WARN", "FAIL"), "report 出判词")
    ok(isinstance(r["droop_deg"], float) and isinstance(r["bone_gap_mm"], float), "两读数都是数")
    a = np.array([0.0, 0, 0])
    ok(report(a, a + [0, 0, -100], a + [0, 0, -100], a + [0, 0, -300], a + [0, 0, -500])["droop_deg"] == 90.0,
       "ndarray 输入可用")


def main():
    for f in (test_droop, test_bone_gap, test_verdict_bands, test_report):
        f()
    print("test_prebind: %d/%d OK" % (len(OKS), len(OKS)))


if __name__ == "__main__":
    main()
    sys.exit(0)
