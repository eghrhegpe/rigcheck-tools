# -*- coding: utf-8 -*-
"""test_split_gate.py — split_gate 的判据钉住（docs/1018）

纯函数测试：不启 Blender、不读资产。每个用例只回答「哪种形态该过 / 该拦」。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import split_gate as g  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402


def mk(name, verts=100, tris=50, bound=True, mats=("m",), uv=True):
    return {"name": name, "verts": verts, "tris": tris, "bound": bound,
            "materials": list(mats), "has_uv": uv}


def parts(n=10, **kw):
    out = [mk(f"part_{i}", mats=(f"m{i % 3}",), **kw) for i in range(n)]
    out += [mk("iris_L", 20, 10, mats=("eye",)), mk("iris_R", 20, 10, mats=("eye",))]
    return out


def test_pass_normal():
    r = g.judge(parts(), 3)
    assert r["verdict"] == "SPLIT_PASS", r
    assert not r["codes"]


def test_fail_monolith():
    r = g.judge([mk("Body", 5000, 9000, mats=("m",))], 1)
    codes = {c["code"] for c in r["codes"]}
    assert r["verdict"] == "SPLIT_FAIL"
    assert {"G1", "G2", "G3", "G6", "G4"} <= codes, codes


def test_fail_single_material():
    r = g.judge(parts(), 1)
    assert "G3" in {c["code"] for c in r["codes"]}


def test_fail_no_eyes():
    ps = [mk(f"part_{i}", mats=(f"m{i % 3}",)) for i in range(10)]
    r = g.judge(ps, 3)
    assert "G4" in {c["code"] for c in r["codes"]}


def test_aux_parts_not_counted():
    ps = parts() + [mk("WGT-RIG-hips", 4, 2), mk("WGT-RIG-head", 4, 2)]
    r = g.judge(ps, 3)
    assert r["stats"]["parts"] == 12, r["stats"]   # 10 + iris_L/R，WGT 不算


def test_unbound_cards_tolerated_but_not_body():
    ps = parts()
    ps[0]["bound"] = False                     # 一个身体件掉绑定 → 拦
    assert "G5" in {c["code"] for c in g.judge(ps, 3)["codes"]}

    ps = parts()
    for p in ps:
        if p["name"].startswith("iris"):
            p["bound"] = False                 # 只有眼部卡片掉 → 容差内
    assert g.judge(ps, 3)["ok"], g.judge(ps, 3)


def test_strict_rejects_any_unbound():
    ps = parts()
    for p in ps:
        if p["name"].startswith("iris"):
            p["bound"] = False
    assert not g.judge(ps, 3, strict=True)["ok"]


def test_big_head_part_blocked():
    ps = parts()
    ps[1]["verts"] = 4000                      # 单件吃掉大半顶点
    r = g.judge(ps, 3)
    assert "G2" in {c["code"] for c in r["codes"]}


if __name__ == "__main__":
    ensure_utf8_stdio()
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    bad = 0
    for fn in fns:
        try:
            fn()
        except AssertionError as e:
            bad += 1
            print(f"FAIL {fn.__name__}: {e}")
            continue
        print(f"PASS {fn.__name__}")
    print(f"{len(fns) - bad}/{len(fns)} 通过")
    sys.exit(1 if bad else 0)
