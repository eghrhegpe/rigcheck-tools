"""从 obj 直接量手臂剖面（§二十.156）：肘/腕位置由网格自己给出，不用比例注入。

为什么先做这个再做骨架：
  之前 T-pose 骨架的段间比例是「按医学 17.5:15.2:10.8 注入」的，测出来当然对得上——
  那是自证。要判断注入值是否站得住，必须让网格自己开口：沿手臂轴切薄片，看横截面半径
  在哪里出现局部极小（关节处收细），把肘、腕位置直接量出来。

坐标：Tripo 导出 forward_axis=Z，所以 横向=z、向上=y、前后=x。
输出：手臂剖面板 + 肘/腕读数 + 与医学比例的偏差。

用法: python3 arm_profile_obj.py <file.obj> [--side R] [--png out.png]
"""
import sys, math, os

def load(p):
    V = []
    for line in open(p, errors="ignore"):
        if line.startswith("v "):
            a = line.split()
            V.append((float(a[1]), float(a[2]), float(a[3])))
    return V


def profile(V, side="R", bin_mm=2.0):
    ys = [v[1] for v in V]
    y0, H = min(ys), max(ys) - min(ys)
    lat = [v[2] for v in V]
    lx = lat if side == "R" else [-z for z in lat]
    amax = max(lx)
    # 肩部起算点：从体侧外扩，取 0.10H 作为躯干边界
    x0 = 0.10 * H
    # 先定手臂轴高度：取最外侧 5% 顶点的中位高度，再只保留轴附近 ±0.06H 的顶点，
    # 否则裙摆/发梢会被算进横截面，半径虚高（首测 197.9mm 就是这个原因）。
    far = sorted(((x, v[1]) for v, x in zip(V, lx) if x > 0.30 * H), key=lambda t: -t[0])[:max(50, len(V) // 40)]
    arm_y = sorted(y for _, y in far)[len(far) // 2] if far else 0.75 * H
    bins = {}
    for v, x in zip(V, lx):
        if x < x0 or abs(v[1] - arm_y) > 0.06 * H:
            continue
        k = int((x - x0) / (bin_mm / 1000.0))
        bins.setdefault(k, []).append((v[0], v[1] - y0, v[2]))
    rows = []
    for k in sorted(bins):
        pts = bins[k]
        if len(pts) < 6:
            continue
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        rad = max(math.hypot(p[0] - cx, p[1] - cy) for p in pts)
        rows.append(dict(x=x0 + (k + 0.5) * bin_mm / 1000.0, radial=rad, n=len(pts)))
    return rows, H, amax


def minima(rows, win=8):
    """局部极小：半径在 ±win 邻域内最小，且比两侧峰值明显低。"""
    out = []
    for i in range(win, len(rows) - win):
        seg = rows[i - win:i + win + 1]
        if rows[i]["radial"] <= min(r["radial"] for r in seg) + 1e-9:
            l = max(r["radial"] for r in rows[i - win:i])
            r = max(r["radial"] for r in rows[i + 1:i + win + 1])
            depth = min(l, r) - rows[i]["radial"]
            if depth > 0.004:
                out.append((rows[i]["x"], rows[i]["radial"], depth))
    # 合并相邻
    merged = []
    for x, rad, d in out:
        if merged and abs(x - merged[-1][0]) < 0.02:
            if d > merged[-1][2]:
                merged[-1] = (x, rad, d)
        else:
            merged.append((x, rad, d))
    return merged


def main():
    A = sys.argv[1:]
    src = A[0]
    side = A[A.index("--side") + 1] if "--side" in A else "R"
    png = A[A.index("--png") + 1] if "--png" in A else None
    V = load(src)
    rows, H, amax = profile(V, side)
    print("AP 顶点=%d 身高=%.1fmm 手端=%.1fmm 臂展=%.3fH" % (len(V), H * 1000, amax * 1000, 2 * amax / H))
    ms = minima(rows)
    print("AP 局部极小 %d 处:" % len(ms))
    for x, rad, d in ms:
        print("AP   x=%.3fH  r=%.1fmm  收细=%.1fmm" % (x / H, rad * 1000, d * 1000))
    if len(ms) >= 2:
        elbow, wrist = ms[0][0], ms[-1][0]
        sh = 0.10 * H
        ua = elbow - sh
        fa = wrist - elbow
        hd = amax - wrist
        tot = ua + fa + hd
        print("AP 实测 上臂:前臂:手 = %.1f:%.1f:%.1f (%.3f:%.3f:%.3f)" % (
            ua * 1000, fa * 1000, hd * 1000, ua / tot, fa / tot, hd / tot))
        print("AP 医学  17.5:15.2:10.8 比例 = 0.401:0.348:0.247")
        print("AP 偏差  %+.1f%% / %+.1f%% / %+.1f%%" % (
            (ua / tot / 0.401 - 1) * 100, (fa / tot / 0.348 - 1) * 100, (hd / tot / 0.247 - 1) * 100))
    if png:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            xs = [r["x"] / H for r in rows]
            rs = [r["radial"] * 1000 for r in rows]
            fig, ax = plt.subplots(figsize=(9, 3.2), dpi=130)
            ax.plot(xs, rs, lw=1.2, color="#2a6df4")
            for x, rad, d in ms:
                ax.axvline(x / H, color="#e0452b", ls="--", lw=1)
                ax.annotate("joint", (x / H, rad * 1000), textcoords="offset points",
                            xytext=(3, 10), fontsize=8, color="#e0452b")
            ax.set_xlabel("distance from shoulder (x/H)")
            ax.set_ylabel("cross-section radius (mm)")
            ax.set_title("arm radial profile  side=%s" % side)
            ax.grid(alpha=.25)
            fig.tight_layout()
            fig.savefig(png)
            print("AP PNG", png)
        except Exception as e:
            print("AP PNG_FAIL", e)


if __name__ == "__main__":
    main()
