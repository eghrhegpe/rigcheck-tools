"""hair_spring_sweep.py — 发链弹簧参数可行域扫描（纯 python，不需要 Blender）

模型：链根段角 θ 满足 θ'' = -k·θ - c·θ' - α_head，α 由头转曲线二次差分得到。
度量：链尖相对刚性位的滞后峰值（mm）、回摆次数（带 0.3° 回滞的过零数）、收敛到 2% 峰值的时刻。
等效半径 R=276mm 由实测标定（h0 链：2.5°→12mm、9.9°→48mm 两点一致）。

用法:
  python3 hair_spring_sweep.py --out sweep.json --png hair_sweep.png
"""
import argparse
import json
import math

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from rigcheck_util import write_json  # noqa: E402

FPS, SUB, FRAMES = 30, 20, 120
DT = 1.0 / FPS
H = DT / SUB
R_MM = 276.0
YAW_DEG, RAMP_FR = 30.0, 3


def _smoothstep(f, ramp):
    x = min(1.0, max(0.0, f / max(1, ramp)))
    return x * x * (3 - 2 * x)


YAW = np.array([YAW_DEG * _smoothstep(f, RAMP_FR) for f in range(FRAMES)])
ACC = np.gradient(np.gradient(YAW, 1.0 / FPS), 1.0 / FPS)


def run(k, c, integrator="euler"):
    th = om = 0.0
    out = []
    t = 0.0
    def acc(tt):
        return math.radians(float(np.interp(tt, np.arange(FRAMES), ACC)))
    def deriv(tt, s):
        return s[1], -k * s[0] - c * s[1] - acc(tt)
    for f in range(FRAMES):
        for _ in range(SUB):
            if integrator == "rk4":
                k1h, k1o = deriv(t, (th, om))
                k2h, k2o = deriv(t + H / 2, (th + H / 2 * k1h, om + H / 2 * k1o))
                k3h, k3o = deriv(t + H / 2, (th + H / 2 * k2h, om + H / 2 * k2o))
                k4h, k4o = deriv(t + H, (th + H * k3h, om + H * k3o))
                th += H / 6 * (k1h + 2 * k2h + 2 * k3h + k4h)
                om += H / 6 * (k1o + 2 * k2o + 2 * k3o + k4o)
            else:
                th += om * H
                om += (-k * th - c * om - acc(t)) * H
            t += H
            out.append(math.degrees(th))
    return np.array(out)


def metrics(a, k=None, c=None):
    pk = float(np.abs(a).max())
    ip = int(np.argmax(np.abs(a)))
    lag = R_MM * math.radians(pk)
    zc, sgn = 0, 0
    for v in a:
        if abs(v) > 0.3:
            s = 1 if v > 0 else -1
            if sgn == 0:
                sgn = s
            elif s != sgn:
                zc += 1
                sgn = s
    thr = 0.02 * pk
    settle = next((i / (FPS * SUB) for i in range(ip, len(a))
                   if np.all(np.abs(a[i:]) < thr)), None)
    return dict(k=float(k or 0), c=float(c or 0), ang_peak=round(pk, 2), lag_mm=round(lag, 1),
                zeta=round(c / (2 * math.sqrt(k)), 3), swings=zc,
                settle=None if settle is None else round(settle, 2))


def feasible(m):
    return 25 <= m["lag_mm"] <= 60 and 2 <= m["swings"] <= 6 and m["settle"] is not None and m["settle"] <= 0.8


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="sweep.json")
    ap.add_argument("--png", default="")
    ap.add_argument("--k", type=float, nargs=2, default=(150, 1500))
    ap.add_argument("--c", type=float, nargs=2, default=(5, 40))
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--k-pick", type=float, default=360.0)
    ap.add_argument("--c-pick", type=float, default=14.7)
    ap.add_argument("--r-mm", type=float, default=R_MM,
                    help="等效摆动半径 mm（审查 P2：发根短发/前垂发/马尾应各自标定）")
    ap.add_argument("--integrator", choices=("euler", "rk4", "both"), default="euler")
    a = ap.parse_args()
    if a.r_mm != R_MM:
        globals()["R_MM"] = a.r_mm
    if a.integrator == "both":
        # 数值稳定性对照（审查 P2）：扫描边界区确认振荡不是积分器制造的
        worst = 0.0
        for k in np.geomspace(*a.k, a.n):
            for c in np.geomspace(*a.c, 26):
                d = float(np.abs(run(k, c, "euler") - run(k, c, "rk4")).max())
                worst = max(worst, d)
        print("SWEEP integrator_gap euler_vs_rk4 max=%.3f deg" % worst)
        rows = [metrics(run(k, c, "rk4"), k, c) for k in np.geomspace(*a.k, a.n) for c in np.geomspace(*a.c, 26)]
    else:
        rows = [metrics(run(k, c, a.integrator), k, c) for k in np.geomspace(*a.k, a.n) for c in np.geomspace(*a.c, 26)]
    write_json(a.out, rows)
    ok = [r for r in rows if feasible(r)]
    print("SWEEP n=%d feasible=%d" % (len(rows), len(ok)))
    for r in sorted(ok, key=lambda x: abs(x["lag_mm"] - 42))[:8]:
        print("SWEEP k=%6.1f c=%5.2f zeta=%.2f lag=%3.0fmm swings=%d settle=%.2fs"
              % (r["k"], r["c"], r["zeta"], r["lag_mm"], r["swings"], r["settle"]))
    if a.png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        K = np.array([r["k"] for r in rows])
        C = np.array([r["c"] for r in rows])
        fig, ax = plt.subplots(1, 3, figsize=(14, 4), dpi=160)
        for i, key in enumerate(("lag_mm", "swings", "settle")):
            V = np.array([r[key] if r[key] is not None else 9 for r in rows])
            sc = ax[i].scatter(K, C, c=V, s=16, cmap="viridis")
            ax[i].set_xscale("log")
            ax[i].set_yscale("log")
            ax[i].set_title(key)
            ax[i].set_xlabel("k")
            ax[i].set_ylabel("c")
            plt.colorbar(sc, ax=ax[i])
        import matplotlib.ticker as mt
        mask = np.array([feasible(r) for r in rows])
        ax[0].scatter(K[mask], C[mask], s=40, facecolors="none", edgecolors="w", linewidths=0.6)
        for i in range(3):
            ax[i].xaxis.set_major_locator(mt.LogLocator(numticks=4))
            ax[i].xaxis.set_major_formatter(mt.ScalarFormatter())
            ax[i].scatter([a.k_pick], [a.c_pick], marker="*", s=170, color="#e74c3c", zorder=5)
        ax[0].set_title("lag_mm  (★ = k=%.0f c=%.1f)" % (a.k_pick, a.c_pick))
        fig.tight_layout()
        fig.savefig(a.png, bbox_inches="tight")
        print("SWEEP png", a.png)


if __name__ == "__main__":
    main()
