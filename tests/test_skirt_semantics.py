# -*- coding: utf-8 -*-
"""裙摆语义判词：NOT_APPLICABLE / UNSUPPORTED_RIG / ERROR / OK 四分流。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.skirt_semantics import diagnose_skirt, is_skirt_geometry  # noqa: E402


def test_four_statuses():
    body = [{"name": "body", "materials": ["skin"], "bones": ["DEF-spine"]}]
    assert diagnose_skirt(body, ["DEF-hips"])["status"] == "NOT_APPLICABLE"

    skirt = [{"name": "cloth_skirt_material", "materials": ["cloth_skirt"], "bones": ["DEF-thigh.L"]}]
    assert diagnose_skirt(skirt, ["DEF-hips", "DEF-thigh.L"])["status"] == "UNSUPPORTED_RIG"

    r = diagnose_skirt(skirt, ["DEF-hips", "SKIRT-ROOT.01"],
                       hem_counts={"cloth_skirt_material": 0})
    assert r["status"] == "ERROR" and r["hem_vertices"] == 0

    ok = diagnose_skirt(skirt, ["DEF-hips", "SKIRT-ROOT.01"],
                        hem_counts={"cloth_skirt_material": 120})
    assert ok["status"] == "OK" and ok["hem_vertices"] == 120
    assert ok["geometry_meshes"] == ["cloth_skirt_material"]


def test_keyword_detection_uses_geometry_context_not_just_bone():
    assert is_skirt_geometry("cloth_skirt_material")
    assert is_skirt_geometry("mesh_01", materials=("裙摆材质",))
    assert not is_skirt_geometry("body_hi_material", bone_names=["DEF-spine"])


CASES = [("四类裙摆判词", test_four_statuses),
         ("裙摆几何关键词识别", test_keyword_detection_uses_geometry_context_not_just_bone)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("裙摆语义 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
