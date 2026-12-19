# -*- coding: utf-8 -*-
"""Run 形变空间归因纯逻辑测试（不依赖 Blender）。"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from anim.anim_deform_attrib import attribute_edges, summarize_frames  # noqa: E402


def _case():
    ratios = np.array([1.5, 1.3, 1.1, 2.5])
    edges = np.array([[0, 1], [1, 2], [2, 3], [3, 4]])
    dom = ["DEF-thigh.L", "DEF-thigh.L", "DEF-shin.L", "DEF-foot.L", "DEF-foot.L"]
    rest = np.zeros((5, 3))
    rest[:, 2] = [0.40, 0.42, 0.30, 0.05, 0.07]
    return attribute_edges(ratios, edges, dom, rest, threshold=1.2)


def test_over_gate_and_excess_attribution():
    a = _case()
    assert a["overall"]["over_gate"] == 3
    assert abs(a["overall"]["excess_sum"] - (0.3 + 0.1 + 1.3)) < 1e-9
    assert a["overall"]["p99"] >= 2.46
    # 排序按超额质量，而非仅超线边数：DEF-foot.L 只有 1 条但超额 1.3 最重
    assert a["by_bone"][0]["region"] == "DEF-foot.L"
    assert a["by_bone"][0]["over_gate"] == 1
    assert abs(a["by_bone"][0]["max"] - 2.5) < 1e-9
    assert {r["region"] for r in a["by_bone"]} == {"DEF-thigh.L", "DEF-foot.L", "DEF-shin.L + DEF-thigh.L"}


def test_depth_band_and_top_edges_carry_rest_z_and_weights_fields():
    a = _case()
    bands = {r["region"]: r for r in a["by_depth"]}
    assert "z0.40" in bands and bands["z0.40"]["over_gate"] == 1
    assert "z0.05" in bands and bands["z0.05"]["over_gate"] == 1
    top = a["top_edges"][0]
    assert top["ratio"] == 2.5 and top["bones"] == "DEF-foot.L"
    assert top["vertices"] == [3, 4] and top["rest_z_m"] == 0.06


def test_summarize_frames_ranks_accumulated_contribution():
    f0 = _case(); f0["frame"] = 0
    ratios = np.array([1.25, 1.9])
    f1 = attribute_edges(ratios, np.array([[0, 1], [1, 2]]),
                         ["DEF-hips", "DEF-hips", "DEF-foot.R"],
                         np.array([[0, 0, 0.5], [0, 0, 0.5], [0, 0, 0.1]]), threshold=1.2)
    f1["frame"] = 1
    s = summarize_frames([f0, f1], threshold=1.2)
    assert s["frames"] == 2
    assert abs(s["p99_global"] - max(f0["overall"]["p99"], f1["overall"]["p99"])) < 1e-9
    assert s["over_gate_hits"] == 5
    assert s["by_bone"][0]["region"] == "DEF-foot.L"  # 2.5 的超额最重
    assert s["worst_frame"] in (0, 1)
    assert len(s["frame_rows"]) == 2


def test_empty_samples_are_safe():
    a = attribute_edges([], [], [], None)
    assert a["overall"]["edges"] == 0 and a["overall"]["p99"] == 1.0
    s = summarize_frames([])
    assert s["frames"] == 0 and s["worst_frame"] is None and s["by_bone"] == []


def main():
    bad = 0
    for name, fn in [("over_gate/excess 归因", test_over_gate_and_excess_attribution),
                     ("深度带与 top_edges 证据", test_depth_band_and_top_edges_carry_rest_z_and_weights_fields),
                     ("跨帧累计贡献排序", test_summarize_frames_ranks_accumulated_contribution),
                     ("空样本安全", test_empty_samples_are_safe)]:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("形变归因 %d 项%s" % (4, "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
