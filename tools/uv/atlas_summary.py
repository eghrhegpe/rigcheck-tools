"""全库体检汇总（§二十.158）：读 atlas_batch 的 jsonl，出分类表 + 一张图。

用法:
  python3 atlas_summary.py <atlas.jsonl> [--out prefix]
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from proc_io import read_jsonl  # noqa: E402
import sys, os, json
import numpy as np
from rigcheck_util import write_json  # noqa: E402


def main():
    A = sys.argv[1:]
    src = A[0]
    pre = A[A.index("--out") + 1] if "--out" in A else os.path.splitext(src)[0]

    rows = read_jsonl(src)
    ok = [r for r in rows if "error" not in r]
    bad = [r for r in rows if "error" in r]

    def short(p):
        return "/".join(p.split("/")[-3:])

    print("SCAN files=%d ok=%d error=%d" % (len(rows), len(ok), len(bad)))
    for r in bad:
        print("SCAN ERR %-52s %s" % (short(r["file"]), r["error"]))

    n_uv = sum(1 for r in ok if r["uv"])
    n_weld = sum(1 for r in ok if r["welded_shells"] >= 1)
    n_deb = sum(1 for r in ok if r["debris"] > 0)
    n_deb_big = sum(1 for r in ok if r["debris"] >= 500)
    print("SCAN uv=%d/%d  welded=%d  debris>0=%d  debris>=500=%d" % (n_uv, len(ok), n_weld, n_deb, n_deb_big))

    print("\n-- 焊死（M0 分不开袖与躯干）n=%d" % n_weld)
    for r in sorted([r for r in ok if r["welded_shells"] >= 1], key=lambda r: -r["verts"])[:20]:
        print("  W %-50s v=%-6d uv=%-5s arm_maxd=%.3f welded=%d" % (
            short(r["file"]), r["verts"], r["uv"], r["arm_maxd"], r["welded_shells"]))

    print("\n-- 碎屑最多 n=%d" % n_deb)
    for r in sorted(ok, key=lambda r: -r["debris"])[:12]:
        print("  D %-50s debris=%-6d shells=%-5d valid=%-3d v=%d" % (
            short(r["file"]), r["debris"], r["shells"], r["shells_valid"], r["verts"]))

    print("\n-- 无 UV（M2 不可用）n=%d" % (len(ok) - n_uv))
    print("\n-- 干净（有UV、无焊死、无碎屑）n=%d" % len([r for r in ok if r["uv"] and r["welded_shells"] == 0 and r["debris"] == 0]))
    for r in sorted([r for r in ok if r["uv"] and r["welded_shells"] == 0 and r["debris"] == 0], key=lambda r: -r["verts"])[:10]:
        print("  G %-50s v=%-6d uv_islands=%d" % (short(r["file"]), r["verts"], r["uv_islands"]))

    write_json(pre + '_summary.json', dict(total=len(rows), ok=len(ok), error=len(bad), uv=n_uv, welded=n_weld, debris=len([r for r in ok if r['debris'] > 0]), debris_big=len([r for r in ok if r['debris'] >= 500])), indent=1)
    print("\nSCAN summary " + pre + "_summary.json")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axs = plt.subplots(1, 2, figsize=(15, 6.2))
        ax = axs[0]
        top = sorted(ok, key=lambda r: -r["debris"])[:16][::-1]
        ax.barh([short(r["file"])[-34:] for r in top], [r["debris"] for r in top],
                color=["#c0392b" if r["welded_shells"] else "#4a7fb5" for r in top])
        ax.set_title("碎屑壳顶点（<10 顶点壳），红=同时焊死", fontsize=10)
        ax.tick_params(labelsize=7)
        ax.grid(axis="x", alpha=0.25)

        ax = axs[1]
        cats = [("干净\n(UV+无焊死+无碎屑)", len([r for r in ok if r["uv"] and r["welded_shells"] == 0 and r["debris"] == 0])),
                ("焊死\n(M0 分不开)", n_weld),
                ("无 UV\n(M2 不可用)", len(ok) - n_uv),
                ("有碎屑\n(>=1)", n_deb),
                ("碎屑多\n(>=500)", n_deb_big)]
        ax.bar([c[0] for c in cats], [c[1] for c in cats],
               color=["#2e8b57", "#c0392b", "#8e7cc3", "#e0a030", "#b03a2e"])
        for i, c in enumerate(cats):
            ax.text(i, c[1] + 0.3, str(c[1]), ha="center", fontsize=9)
        ax.set_title("全库 %d 件状态分布（可重叠）" % len(ok), fontsize=10)
        ax.tick_params(labelsize=7)
        ax.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        fig.savefig(pre + "_chart.png", dpi=140)
        print("SCAN chart " + pre + "_chart.png")
    except Exception as e:
        print("SCAN no_chart " + str(e)[:60])


if __name__ == "__main__":
    main()
