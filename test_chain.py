"""chain.py 的用例（环境无 pytest，逐个手跑）。"""
from chain import resolve, coverage, chain_verdict, full_chain
import numpy as np


def _W(cols):
    return np.array(cols, dtype=float).reshape(-1, 1) if len(cols) == 1 else np.array(cols, dtype=float)


def t_sort_by_head_tail():
    geo = {"DEF-shin.L": (357.2, 222.6), "DEF-shin.L.001": (222.6, 88.1)}
    segs = resolve("shin", "L", geo, {"DEF-shin.L": 0, "DEF-shin.L.001": 1})
    assert [s["name"] for s in segs] == ["DEF-shin.L", "DEF-shin.L.001"], segs
    print("PASS t_sort_by_head_tail")


def t_missing_seg_ignored():
    geo = {"DEF-shin.L": (357.2, 222.6)}
    segs = resolve("shin", "L", geo, {"DEF-shin.L": 0})
    assert len(segs) == 1
    print("PASS t_missing_seg_ignored")


def t_full_chain_z_order():
    geo = {"DEF-toe.L": (8, 0), "DEF-foot.L": (88, 8), "DEF-shin.L.001": (222, 88),
           "DEF-shin.L": (357, 222), "DEF-thigh.L": (593, 475)}
    g = {n: i for i, n in enumerate(geo)}
    ch = full_chain("L", geo, g)
    zs = [s["top"] for s in ch]
    assert zs == sorted(zs, reverse=True), zs
    assert ch[0]["name"] == "DEF-thigh.L"
    print("PASS t_full_chain_z_order")


def t_coverage_and_broken():
    # koharu 实测：shin 912 / shin.001 0 → 应判 CHAIN_BROKEN
    geo = {"DEF-shin.L": (357.2, 222.6), "DEF-shin.L.001": (222.6, 88.1)}
    g = {"DEF-shin.L": 0, "DEF-shin.L.001": 1}
    W = np.array([[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
    cov = coverage(resolve("shin", "L", geo, g), W)
    v, why = chain_verdict(cov)
    assert v == "CHAIN_BROKEN", (v, why)
    print("PASS t_coverage_and_broken")


def t_unbalanced():
    # luhua 实测比例 677 : 1634 → 2.41:1，超过 2.0 判 UNBALANCED
    geo = {"DEF-shin.L": (357.2, 222.6), "DEF-shin.L.001": (222.6, 88.1)}
    g = {"DEF-shin.L": 0, "DEF-shin.L.001": 1}
    W = np.array([[0.3, 0.7]] * 10)
    cov = coverage(resolve("shin", "L", geo, g), W)
    v, why = chain_verdict(cov)
    assert v == "CHAIN_UNBALANCED", (v, why)
    print("PASS t_unbalanced")


def t_ok():
    geo = {"DEF-shin.L": (357.2, 222.6), "DEF-shin.L.001": (222.6, 88.1)}
    g = {"DEF-shin.L": 0, "DEF-shin.L.001": 1}
    W = np.array([[0.45, 0.55]] * 10)
    v, _ = chain_verdict(coverage(resolve("shin", "L", geo, g), W))
    assert v == "CHAIN_OK", v
    print("PASS t_ok")


def main():
    for f in (t_sort_by_head_tail, t_missing_seg_ignored, t_full_chain_z_order,
              t_coverage_and_broken, t_unbalanced, t_ok):
        f()
    print("ALL 6 PASS")
    return 0


if __name__ == "__main__":
    # 显式失败码：断言炸了要走自己的退出路径，别只指望 traceback 的 1（toollint/test-exit）
    raise SystemExit(main())
