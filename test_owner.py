"""批35：core/owner.py 顶点归属契约的钉子测试（无 bpy，纯合成）。"""
import sys

import numpy as np

from core.owner import (DOM_W, GAP_MM, NEAR_MM, bone_family, chain_family,
                        classify, deform_segs)

OK_ALL = []


def ok(cond, name):
    assert cond, name
    OK_ALL.append(name)


def _segs():
    # near 骨在 x=0（leg 族），far 骨在 x=60（arm 族），axis 骨在 z 上
    return {
        "DEF-thigh.L": (np.array([0.0, 0, 0]), np.array([0.0, 0, 300])),
        "DEF-forearm.L": (np.array([60.0, 0, 0]), np.array([60.0, 0, 300])),
        "DEF-spine": (np.array([-200.0, 0, 0]), np.array([-200.0, 0, 300])),
        "DEF-f_pinky.03.L": (np.array([0.0, 0, 400]), np.array([0.0, 0, 440])),
    }


PARENT = {"DEF-thigh.L": "DEF-pelvis.L", "DEF-forearm.L": "DEF-upper_arm.L",
          "DEF-f_pinky.03.L": "DEF-hand.L", "DEF-spine": None,
          "DEF-pelvis.L": "DEF-spine", "DEF-upper_arm.L": "DEF-shoulder.L",
          "DEF-shoulder.L": "DEF-spine.003", "DEF-spine.003": "DEF-spine",
          "DEF-hand.L": "DEF-forearm.L"}


def test_families():
    ok(bone_family("DEF-f_pinky.03.L") == "arm", "指骨属 arm")
    ok(bone_family("DEF-thigh.R.001") == "leg", "大腿属 leg")
    ok(bone_family("DEF-spine.005") == "axis", "脊柱属 axis")
    ok(chain_family("DEF-f_pinky.03.L", PARENT) == "arm", "指骨上溯到 arm")
    ok(chain_family("DEF-spine.005", PARENT) == "axis", "脊柱上溯仍 axis")
    ok(chain_family("DEF-forearm.L", PARENT) == "arm", "前臂 arm")


def test_same_chain_is_ok():
    segs = _segs()
    pts = np.array([[0.0, 0, 400]])          # 离指骨 0，离前臂骨 60 → gap 大
    W = np.array([[0.0, 0.0, 0.0, 1.0]])     # 权重全给指骨
    r = classify(pts, W, list(segs), segs, parent_of=PARENT)
    ok(list(r["class"]) == ["OK"], "同链远距不算 BLEED")


def test_arm_leg_bleed():
    segs = _segs()
    pts = np.array([[5.0, 0, 100]])          # 离腿 5，离臂 55
    W = np.array([[0.0, 1.0, 0.0, 0.0]])     # 权重给臂 = 越界
    r = classify(pts, W, list(segs), segs, parent_of=PARENT)
    ok(list(r["class"]) == ["BLEED"], "臂骨拿腿顶点 = BLEED")
    ok(r["bleed"] == 1 and r["ok"] == 0, "计数正确")


def test_axis_leg_exempt():
    segs = _segs()
    pts = np.array([[5.0, 0, 100]])
    W = np.array([[0.0, 0.0, 1.0, 0.0]])     # 权重给脊柱（衣料常态）
    r = classify(pts, W, list(segs), segs, parent_of=PARENT)
    ok(list(r["class"]) == ["OK"], "脊柱挂近腿顶点不算越界")


def test_low_weight_undecided():
    segs = _segs()
    pts = np.array([[5.0, 0, 100]])
    W = np.array([[0.10, 0.10, 0.10, 0.10]])  # 没有主导骨
    r = classify(pts, W, list(segs), segs, parent_of=PARENT)
    ok(list(r["class"]) == ["UNDECIDED"], "无主导骨 = UNDECIDED")
    ok(r["undecided"] == 1, "UNDECIDED 计数")
    ok(DOM_W == 0.30, "DOM_W 未漂")


def test_far_vertex_undecided():
    segs = _segs()
    pts = np.array([[0.0, NEAR_MM + 20.0, 100]])   # 各骨都在 200mm 外
    W = np.array([[0.0, 0.0, 0.0, 1.0]])
    r = classify(pts, W, list(segs), segs, parent_of=PARENT)
    ok(list(r["class"]) == ["UNDECIDED"], "离体表面太远不进契约")
    ok(r["inside"] == 0, "inside 计数为 0")


def test_side_verdict():
    segs = _segs()
    names = ["DEF-thigh.L", "DEF-thigh.R", "DEF-forearm.L"]

    def side_of(n):
        if n.endswith(".L"):
            return "L"
        if n.endswith(".R"):
            return "R"
        return None

    pts = np.array([[5.0, 0, 100]])
    W = np.array([[1.0, 0.0, 0.0]])
    r = classify(pts, W, names, segs, side_of, geo=np.array([1]), parent_of=PARENT)
    ok(list(r["class"]) == ["SIDE"], "权在 L、几何在 R = SIDE")
    W2 = np.array([[0.55, 0.45, 0.0]])        # 两侧咬得太紧
    r2 = classify(pts, W2, names, segs, side_of, geo=np.array([1]), parent_of=PARENT)
    ok("SIDE" not in list(r2["class"]), "两侧差不足不判 SIDE")
    W3 = np.array([[1.0, 0.0, 0.0]])
    r3 = classify(pts, W3, names, segs, side_of, geo=np.array([0]), parent_of=PARENT)
    ok("SIDE" not in list(r3["class"]), "中缝顶点不判 SIDE")


def test_deform_segs_prefix():
    class B:
        def __init__(s, n):
            s.name = n
            s.head_local = type("V", (), {"x": 1.0, "y": 2.0, "z": 3.0})()
            s.tail_local = type("V", (), {"x": 4.0, "y": 5.0, "z": 6.0})()

    segs = deform_segs([B("DEF-hand.L"), B("ORG-hand.L"), B("MCH-x")])
    ok(list(segs) == ["DEF-hand.L"], "只取 DEF 形变层")
    ok(np.allclose(segs["DEF-hand.L"][0], [1000.0, 2000.0, 3000.0]), "换成 mm")


def test_empty_and_guard():
    r = classify(np.zeros((0, 3)), np.zeros((0, 0)), [], {})
    ok(r["ok"] == 0 and len(r["class"]) == 0, "空输入不炸")
    ok(GAP_MM == 30.0 and NEAR_MM == 80.0, "契约阈值未漂")
    segs = _segs()
    r2 = classify(np.array([[5.0, 0, 100]]), np.array([[0.0, 1.0, 0.0, 0.0]]),
                  list(segs), segs, parent_of=PARENT)
    for k in ("class", "ok", "bleed", "side", "undecided", "inside",
              "_gap", "_d_dom", "_d_near", "_near_name", "_dom_name", "_bleed", "_side"):
        ok(k in r2, "返回字段 " + k)


def main():
    for fn in (test_families, test_same_chain_is_ok, test_arm_leg_bleed,
               test_axis_leg_exempt, test_low_weight_undecided,
               test_far_vertex_undecided, test_side_verdict,
               test_deform_segs_prefix, test_empty_and_guard):
        fn()
    print("test_owner: %d/%d OK" % (len(OK_ALL), len(OK_ALL)))


if __name__ == "__main__":
    main()
    sys.exit(0)
