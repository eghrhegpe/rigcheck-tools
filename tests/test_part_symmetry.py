# AI生成
"""test_part_symmetry.py — 用「可判定真值」的合成网格检验左右不对称检测

真值来源：tests/fixtures/symmetry/labels.json（由 make_sym_fixtures.py 生成）。
测试只比 labels，不读渲染、不读人工判断。

S-01 sym 全 OK
S-02 asym_upper 在鞋面高度带 FLAG，脚底带 OK
S-03 asym_rot90 自动把左右轴选成 z，结论与 S-02 一致
S-04 平移不变：整体 +500mm 后结论不变（回归「用世界原点当左右平面」）
S-05 等面积不等形：面积 delta 为 0，形状判据必须 FLAG
S-06 只有一侧几何：不崩，且不当成对称
S-07 删掉一侧鞋面不能把左右轴从 x 掰到 z
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "part"))

import numpy as np  # noqa: E402

import part_symmetry as S  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "symmetry"
BANDS = [(0, 15), (15, 30), (30, 45), (45, 60)]


def _load(name):
    """读夹具 OBJ（单位 mm，1-based face）→ (V, faces, labels)。"""
    V, F = [], []
    for line in (FIX / name).read_text(encoding="utf-8").splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            V.append([float(x) * 1000.0 for x in p[1:4]])
        elif p[0] == "f":
            F.append(tuple(int(t.split("/")[0]) for t in p[1:]))
    labels = json.loads((FIX / "labels.json").read_text(encoding="utf-8"))
    return np.asarray(V), F, labels


def _bands(rep):
    return {tuple(r["band_mm"]): r for r in rep["bands"]}


def test_s01_sym_is_bilateral_ok():
    V, F, labels = _load("sym.obj")
    rep = S.scan(V, F, BANDS)
    assert rep["verdict"] == labels["sym.obj"]["verdict"], rep["verdict"]
    assert rep["up_axis"] == "y"
    assert rep["side_axis"] == "x"
    for r in rep["bands"]:
        assert r["status"] == "OK", (r["band_mm"], r["status"])
        assert r["delta"] < 0.01


def test_s02_missing_upper_flags_only_upper_bands():
    V, F, labels = _load("asym_upper.obj")
    rep = S.scan(V, F, BANDS)
    b = _bands(rep)
    assert rep["verdict"] == labels["asym_upper.obj"]["verdict"]
    assert b[(0, 15)]["status"] == "OK", "脚底带两侧都在，不该 FLAG"
    for band in [(15, 30), (30, 45), (45, 60)]:
        assert b[band]["status"] == "FLAG", (band, b[band]["status"])
    assert b[(30, 45)]["delta"] > 0.5


def test_s03_rot90_picks_z_and_agrees():
    V, F, labels = _load("asym_rot90.obj")
    rep = S.scan(V, F, BANDS)  # 不传轴，逼脚本自己选
    b = _bands(rep)
    assert rep["side_axis"] == labels["asym_rot90.obj"]["side_axis"], rep["side_axis"]
    assert rep["up_axis"] == "y"
    assert b[(0, 15)]["status"] == "OK"
    for band in [(15, 30), (30, 45)]:
        assert b[band]["status"] == "FLAG", (band, b[band]["status"])


def test_s04_translation_invariance():
    """整体挪 +500mm：左右分界必须跟着走 bbox 中线，而不是世界原点。"""
    V, F, _ = _load("asym_upper.obj")
    rep0 = S.scan(V, F, BANDS, up_i=1)   # 只锁上方向，左右轴由跨度规则推
    V2 = V.copy()
    V2[:, 0] += 500.0
    rep1 = S.scan(V2, F, BANDS, up_i=1)
    assert rep1["verdict"] == rep0["verdict"]
    assert rep1["side_axis"] == "x"
    assert [r["status"] for r in rep1["bands"]] == [r["status"] for r in rep0["bands"]]
    assert abs(rep1["side_mid_mm"] - rep0["side_mid_mm"] - 500.0) < 1.0


def test_s05_equal_area_different_shape():
    """两侧侧面积相同（周长都 240mm）但俯视形状不同：面积判 OK，形状必须 FLAG。"""
    V, F, _ = _load("asym_equiv_area.obj")
    rep = S.scan(V, F, BANDS, up_i=1, side_i=0)
    b = _bands(rep)
    assert b[(30, 45)]["delta"] < 0.01, b[(30, 45)]["delta"]
    assert b[(30, 45)]["far_frac"] > 0.35, b[(30, 45)]["far_frac"]
    assert b[(30, 45)]["status"] == "FLAG"
    assert rep["verdict"] == "BILATERAL_ASYMMETRIC"


def test_s06_one_sided_geometry_not_reported_symmetric():
    V, F, labels = _load("one_side.obj")
    rep = S.scan(V, F, BANDS, up_i=1, side_i=0)
    assert rep["verdict"] == labels["one_side.obj"]["verdict"], rep["verdict"]
    assert rep["verdict"] != "BILATERAL_OK"


def test_s07_one_sided_content_keeps_side_axis():
    """删掉一侧鞋面后中心会被拉偏；左右轴仍须是 x（跨度更大那条），不能翻到 z。"""
    V, F, _ = _load("asym_upper.obj")
    up_i, side_i, _asym = S.bilateral_axis(tuple(V[:, i] for i in range(3)), V, F)
    assert up_i == 1
    assert side_i == 0, S.__name__


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    bad = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"FAIL {fn.__name__}: {e}")
    print(f"{len(fns)-bad}/{len(fns)} passed")
    raise SystemExit(1 if bad else 0)