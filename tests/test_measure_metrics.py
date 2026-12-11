"""单尺度量内核的快照测试：钉住「短边不算数」「尖刺要同时看比值与绝对伸长」。"""
import sys

import numpy as np
import measure_metrics as mm


def _line(n=4, step=0.2):
    return np.array([[i * step, 0.0, 0.0] for i in range(n)]), \
           np.array([[i, i + 1] for i in range(n - 1)])


def test_short_edges_excluded_repro_kimono():
    """再现 kimono_02 的口径差：中位边 5cm 时，相对阈（0.02×中位=1mm）会放进
    1.5mm 的短边，而闸门的 MIN_EDGE=2mm 会丢掉它 → 短边一拉伸，p99.9 被打高。"""
    n_long, n_short = 100, 100
    l0 = np.concatenate([np.full(n_long, 0.05), np.full(n_short, 0.0015)])
    l1 = l0.copy()
    l1[n_long:] = l0[n_long:] * 20          # 短边拉伸 20 倍，长边不动
    p_abs, sp_abs = mm.score(l0, l1)        # MIN_EDGE 2mm → 短边不计
    assert p_abs == 1.0 and sp_abs == 0.0
    rel = l0 >= 0.02 * float(np.median(l0))
    assert rel[n_long:].all()               # 相对阈确实放进短边
    assert float(np.quantile(mm.ratios(l0, l1, rel), 0.999)) > 1.0


def test_spike_needs_ratio_and_absolute():
    """比值高但绝对伸长不到 10mm 不算尖刺（细长件的常见假阳性）。"""
    l0 = np.array([0.2, 0.2, 0.2, 0.003, 0.003])
    l1 = l0.copy()
    l1[0] = l0[0] * 3.0      # 比值 3，伸长 0.4m → 尖刺
    l1[1] = l0[1] * 3.0      # 同上
    l1[3] = l0[3] * 3.0      # 比值 3，但只伸长 6mm → 不算
    assert abs(mm.spike_rate(l0, l1) - 2 / 5) < 1e-9


def test_rank_score_tiebreak():
    assert mm.rank_score(2.0, 0.0) == 2.0
    assert mm.rank_score(2.0, 0.001) > mm.rank_score(2.0, 0.0)


def test_abs_pass_boundaries():
    assert mm.abs_pass(3.0, 0.005) is True
    assert mm.abs_pass(3.001, 0.0) is False
    assert mm.abs_pass(1.0, 0.006) is False


def test_report_short_edge_not_judged_by_els():
    """ADR §二十.45：1.5mm 边拉 20× 会让比值 p99.9 很高，但 ELS / 绝对毫米都小——
    判词要能用后两列把「短边分母放大」与「真拉开」分开。"""
    l0 = np.array([0.05] * 9000 + [0.0015] * 10)
    l1 = l0.copy()
    l1[9000:] = 0.030                      # 1.5mm → 30mm（比值 20×，绝对 +28.5mm）
    rep = mm.report(l0, l1)
    assert rep["n"] == 9000               # <2mm 的边不进闸门边集
    assert rep["p999"] == 1.0             # 闸门口径看不到那条短边
    loose = mm.report(l0, l1, min_edge=0.0)
    assert loose["p999"] > 10.0           # 松口径立刻被放大
    # 绝对毫米：真拉开 28.5mm，该显形
    assert abs(loose["abs_max_mm"] - 28.5) < 0.01
    # ELS 是均值：10/9010 条边拉 20×，均值 ~0.021（不抓少量单边，抓整体塌陷）
    assert loose["els"] < 0.05


def test_report_stable_fields():
    l0 = np.array([0.05, 0.05, 0.05])
    l1 = np.array([0.05, 0.10, 0.05])
    rep = mm.report(l0, l1)
    assert rep["n"] == 3 and 1.9 < rep["p999"] <= 2.0 and abs(rep["els"] - 1 / 3) < 1e-3
    assert abs(rep["abs_max_mm"] - 50.0) < 1e-9
    for k in ("p999", "max", "els", "abs_p999_mm", "abs_max_mm", "spike_rate", "spikes", "n"):
        assert k in rep and k in mm.union_metrics([(l0, l1)])


def test_union_metrics_els_consistent():
    l0 = np.array([0.02, 0.02])
    l1 = np.array([0.02, 0.03])
    u = mm.union_metrics([(l0, l1)])
    assert abs(u["p999"] - 1.5) < 1e-3 and abs(u["els"] - 0.25) < 1e-9
    assert abs(u["abs_max_mm"] - 10.0) < 1e-9


if __name__ == "__main__":
    fns = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for k, v in fns:
        v()
        print("ok  " + k)
    print(f"{len(fns)} 项全过")
    sys.exit(0)
