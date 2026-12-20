"""从 obj 直接量手臂剖面（§二十.156）：肘/腕位置由网格自己给出，不用比例注入。

为什么先做这个再做骨架：
  之前 T-pose 骨架的段间比例是「按医学 17.5:15.2:10.8 注入」的，测出来当然对得上——
  那是自证。要判断注入值是否站得住，必须让网格自己开口：沿手臂轴切薄片，看横截面半径
  在哪里出现局部极小（关节处收细），把肘、腕位置直接量出来。

坐标：Tripo 导出 forward_axis=Z，所以 横向=z、向上=y、前后=x。
输出：手臂剖面板 + 肘/腕读数 + 与医学比例的偏差。
纯计算口径（读入/剖面/极小/比例）在 `core/arm/profile_core.py`，本脚本只做 CLI 与出图。

用法: python3 arm_profile_obj.py <file.obj> [--side R] [--png out.png]
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.arm import profile_core as PC  # noqa: E402


def main():
    A = sys.argv[1:]
    src = A[0]
    side = A[A.index("--side") + 1] if "--side" in A else "R"
    png = A[A.index("--png") + 1] if "--png" in A else None
    V = PC.load_vertices(src)
    rows, H, amax = PC.profile(V, side)
    print("AP 顶点=%d 身高=%.1fmm 手端=%.1fmm 臂展=%.3fH" % (len(V), H * 1000, amax * 1000, 2 * amax / H))
    ms = PC.minima(rows)
    print("AP 局部极小 %d 处:" % len(ms))
    for x, rad, d in ms:
        print("AP   x=%.3fH  r=%.1fmm  收细=%.1fmm" % (x / H, rad * 1000, d * 1000))
    if len(ms) >= 2:
        R = PC.segment_ratios(0.10 * H, ms[0][0], ms[-1][0], amax)
        print("AP 实测 上臂:前臂:手 = %.1f:%.1f:%.1f (%.3f:%.3f:%.3f)" % (
            R["ua"] * 1000, R["fa"] * 1000, R["hd"] * 1000,
            R["frac"][0], R["frac"][1], R["frac"][2]))
        print("AP 医学  17.5:15.2:10.8 比例 = 0.401:0.348:0.247")
        print("AP 偏差  %+.1f%% / %+.1f%% / %+.1f%%" % R["dev_pct"])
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