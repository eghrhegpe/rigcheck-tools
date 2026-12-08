"""edge_diff 单测：横向/纵向平移、局部缩窄、单行尖峰。"""
import numpy as np
from edge_diff import compare_masks, row_edges, aggregate_views


def _rect(h=200, w=200, y0=50, y1=150, x0=60, x1=140):
    m = np.zeros((h, w), bool)
    m[y0:y1, x0:x1] = True
    return m


def test_row_edges():
    m = _rect()
    l, r = row_edges(m)
    assert l[100] == 60 and r[100] == 139
    assert np.isnan(l[0])


def test_horizontal_shift_fails():
    a = _rect()
    b = np.zeros_like(a)
    b[:, 5:] = a[:, :-5]
    m = compare_masks(a, b, floor=2)
    assert m["max_edge_dev_px"] == 5
    assert m["verdict"] == "FAIL"


def test_vertical_shift_fails():
    a = _rect()
    b = np.zeros_like(a)
    b[5:, :] = a[:-5, :]
    m = compare_masks(a, b, floor=2)
    assert m["centroid_shift_px"][1] == 5.0
    assert m["shift_over_floor"] is True
    assert m["verdict"] == "FAIL"


def test_local_narrowing_fails():
    a = _rect()
    b = a.copy()
    b[90:110, 60:65] = False
    b[90:110, 135:140] = False
    m = compare_masks(a, b, floor=2)
    assert m["max_run_over_floor"] == 20
    assert m["shrink_area_frac"] > 0
    assert m["verdict"] == "FAIL"


def test_single_row_spike_does_not_fail():
    a = _rect()
    b = a.copy()
    b[100, 0:40] = True
    m = compare_masks(a, b, floor=2)
    assert m["max_run_over_floor"] == 1
    assert m["verdict"] == "PASS"


def _v(verdict, shrink=0.0, shift=False):
    return {"verdict": verdict, "shrink_area_frac": shrink, "shift_over_floor": shift}


def test_aggregate_rules():
    assert aggregate_views({"back": _v("FAIL")})["verdict"] == "FAIL"
    assert aggregate_views({"back": _v("PASS"), "front": _v("FAIL"), "right": _v("PASS")})["verdict"] == "PASS"
    assert aggregate_views({"back": _v("PASS"), "front": _v("FAIL"), "right": _v("FAIL")})["verdict"] == "WARN"
    assert aggregate_views({"back": _v("PASS"), "front": _v("FAIL", shrink=0.02)})["verdict"] == "WARN"
    assert aggregate_views({"back": _v("PASS"), "front": _v("FAIL", shift=True)})["verdict"] == "WARN"
    assert aggregate_views({"front": _v("FAIL")})["verdict"] == "WARN"


if __name__ == "__main__":
    test_row_edges()
    test_horizontal_shift_fails()
    test_vertical_shift_fails()
    test_local_narrowing_fails()
    test_single_row_spike_does_not_fail()
    test_aggregate_rules()
    print("test_edge_diff 6/6 ok")
