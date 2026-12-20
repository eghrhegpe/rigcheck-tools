# -*- coding: utf-8 -*-
"""test_uv_regen.py — uv_regen 的最小钉桩（不跑引擎，只钉「清点」和「交给尺子」两段）

三根桩：
  1) 孤立顶点必须被丢掉，且面的索引被正确重映射（OptCuts 拒收就是栽在这里）；
  2) 重复角标（退化面）必须被丢掉，不能带进引擎；
  3) engine=none 时整条链要能跑通并返回读数（证明 measure 接线对）。
"""
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_regen as R
def _box_obj(path, extra_loose=True, extra_degenerate=True):
    V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    if extra_loose:
        V.append((5, 5, 5))                      # 没被任何面引用
    with open(path, "w", encoding="utf-8") as fh:
        for c in V:
            fh.write("v %.4f %.4f %.4f\n" % c)
        for c in [(0, 0), (1, 0), (1, 1), (0, 1)]:
            fh.write("vt %.4f %.4f\n" % c)
        fh.write("f 1/1 2/2 3/3\n")
        fh.write("f 1/1 3/3 4/4\n")
        if extra_degenerate:
            fh.write("f 1/1 1/1 2/2\n")           # 退化面
    return path


def t_tidy_drops_loose_vertex():
    with tempfile.TemporaryDirectory() as d:
        p = _box_obj(os.path.join(d, "a.obj"))
        V, VT, F = R.read_obj(p)
        V2, VT2, F2, rep = R.tidy(V, VT, F)
    assert rep["loose_dropped"] == 1, "应丢 1 个孤立点，实读 %d" % rep["loose_dropped"]
    assert rep["verts_out"] == 4, "清点后应剩 4 点，实读 %d" % rep["verts_out"]
    assert rep["faces_out"] == 2, "退化面应被丢，实读 %d 面" % rep["faces_out"]
    flat = [i for vs, _ in F2 for i in vs]
    assert min(flat) == 1 and max(flat) <= 4, "面索引必须落在 1..4，实读 %s" % sorted(set(flat))


def t_tidy_keeps_uv_per_corner():
    with tempfile.TemporaryDirectory() as d:
        p = _box_obj(os.path.join(d, "b.obj"))
        V, VT, F = R.read_obj(p)
        V2, VT2, F2, rep = R.tidy(V, VT, F)
    # 两个面共用顶点 1 和 3，但角上 UV 相同 → 允许共用同一个新 vt，数量不应爆
    assert rep["vt_out"] <= 4, "vt 不应膨胀，实读 %d" % rep["vt_out"]
    for vs, ts in F2:
        assert len(vs) == len(ts) == 3


def t_regen_none_engine_measures():
    with tempfile.TemporaryDirectory() as d:
        src = _box_obj(os.path.join(d, "c.obj"))
        dst = os.path.join(d, "out.obj")
        rep = R.regen(src, dst, engine="none", pack=False, do_tidy=True)
    m = rep["metrics"]
    assert m["charts"] == 1, "两块三角共边应读 1 片，实读 %d" % m["charts"]
    assert rep["steps"][0]["step"] == "tidy"


def t_protect_mask_band_and_box():
    # 三点：左下前、右上后、带外
    P = np.array([[0.0, 1000.0, 10.0],
                  [10.0, 1050.0, -10.0],
                  [0.0, 1200.0, 10.0]])
    band = R.protect_mask(P, "1000:1100")
    assert band.tolist() == [True, True, False], "高度带应只圈中点，实读 %s" % band.tolist()
    # front：本带内 z 大于中位（中位 = 0.0）→ 只剩 z=10 那个
    front = R.protect_mask(P, "1000:1100:front")
    assert front.tolist() == [True, False, False], "front 应只留前侧，实读 %s" % front.tolist()
    # 三向盒（不带轴名，按 x,y,z）：x 不限、y 1000..1100、z 0..20
    box = R.protect_mask(P, "*:*,1000:1100,0:20")
    assert box.tolist() == [True, False, False], "盒式应剔掉 z=-10，实读 %s" % box.tolist()
    # 三向盒（带轴名 + 顺序打乱）
    named = R.protect_mask(P, "z=0:20,y=1000:1100")
    assert named.tolist() == [True, False, False], "带轴名应等价，实读 %s" % named.tolist()
    # 取反：整件保护，只留这条带交给引擎切（四肢唯一那条环要压到袖口/踝口）
    inv = R.protect_mask(P, "!1000:1100")
    assert inv.tolist() == [False, False, True], "取反应等于补集，实读 %s" % inv.tolist()
    inv_box = R.protect_mask(P, "!*:*,1000:1100,0:20")
    assert inv_box.tolist() == [False, True, True], "盒式取反实读 %s" % inv_box.tolist()


def main():
    for fn in (t_tidy_drops_loose_vertex, t_tidy_keeps_uv_per_corner,
               t_regen_none_engine_measures, t_protect_mask_band_and_box):
        fn()
        print("PASS %s" % fn.__name__)
    print("4/4 PASS")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:          # toollint/test-exit：失败必须退非 0，否则 selftest 零判别力
        print("FAIL %s" % exc)
        raise SystemExit(1)
    raise SystemExit(0)
