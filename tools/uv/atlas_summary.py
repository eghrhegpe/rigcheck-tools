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


def _short(path):
    return "/".join(path.split("/")[-3:])


def _collect(rows):
    ok = [r for r in rows if "error" not in r]
    bad = [r for r in rows if "error" in r]
    n_uv = sum(1 for r in ok if r["uv"])
    n_weld = sum(1 for r in ok if r["welded_shells"] >= 1)
    n_deb = sum(1 for r in ok if r["debris"] > 0)
    n_deb_big = sum(1 for r in ok if r["debris"] >= 500)
    clean = [r for r in ok if r["uv"] and r["welded_shells"] == 0 and r["debris"] == 0]
    stats = dict(total=len(rows), ok=len(ok), error=len(bad), uv=n_uv, welded=n_weld,
                 debris=n_deb, debris_big=n_deb_big, no_uv=len(ok) - n_uv, clean=len(clean))
    groups = {
        "bad": bad,
        "welded": sorted([r for r in ok if r["welded_shells"] >= 1], key=lambda r: -r["verts"])[:20],
        "debris": sorted(ok, key=lambda r: -r["debris"])[:12],
        "clean": sorted(clean, key=lambda r: -r["verts"])[:10],
    }
    return ok, stats, groups


def _print_report(stats, groups):
    print("SCAN files=%d ok=%d error=%d" % (stats["total"], stats["ok"], stats["error"]))
    for r in groups["bad"]:
        print("SCAN ERR %-52s %s" % (_short(r["file"]), r["error"]))
    print("SCAN uv=%d/%d  welded=%d  debris>0=%d  debris>=500=%d" % (
        stats["uv"], stats["ok"], stats["welded"], stats["debris"], stats["debris_big"]))

    print("\n-- 焊死（M0 分不开袖与躯干）n=%d" % stats["welded"])
    for r in groups["welded"]:
        print("  W %-50s v=%-6d uv=%-5s arm_maxd=%.3f welded=%d" % (
            _short(r["file"]), r["verts"], r["uv"], r["arm_maxd"], r["welded_shells"]))

    print("\n-- 碎屑最多 n=%d" % stats["debris"])
    for r in groups["debris"]:
        print("  D %-50s debris=%-6d shells=%-5d valid=%-3d v=%d" % (
            _short(r["file"]), r["debris"], r["shells"], r["shells_valid"], r["verts"]))

    print("\n-- 无 UV（M2 不可用）n=%d" % stats["no_uv"])
    print("\n-- 干净（有UV、无焊死、无碎屑）n=%d" % stats["clean"])
    for r in groups["clean"]:
        print("  G %-50s v=%-6d uv_islands=%d" % (_short(r["file"]), r["verts"], r["uv_islands"]))


def _draw_chart(ok, stats, pre):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axs = plt.subplots(1, 2, figsize=(15, 6.2))
        ax = axs[0]
        top = sorted(ok, key=lambda r: -r["debris"])[:16][::-1]
        ax.barh([_short(r["file"])[-34:] for r in top], [r["debris"] for r in top],
                color=["#c0392b" if r["welded_shells"] else "#4a7fb5" for r in top])
        ax.set_title("碎屑壳顶点（<10 顶点壳），红=同时焊死", fontsize=10)
        ax.tick_params(labelsize=7)
        ax.grid(axis="x", alpha=0.25)

        ax = axs[1]
        cats = [("干净\n(UV+无焊死+无碎屑)", stats["clean"]),
                ("焊死\n(M0 分不开)", stats["welded"]),
                ("无 UV\n(M2 不可用)", stats["no_uv"]),
                ("有碎屑\n(>=1)", stats["debris"]),
                ("碎屑多\n(>=500)", stats["debris_big"])]
        ax.bar([c[0] for c in cats], [c[1] for c in cats],
               color=["#2e8b57", "#c0392b", "#8e7cc3", "#e0a030", "#b03a2e"])
        for i, c in enumerate(cats):
            ax.text(i, c[1] + 0.3, str(c[1]), ha="center", fontsize=9)
        ax.set_title("全库 %d 件状态分布（可重叠）" % stats["ok"], fontsize=10)
        ax.tick_params(labelsize=7)
        ax.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        fig.savefig(pre + "_chart.png", dpi=140)
        print("SCAN chart " + pre + "_chart.png")
    except Exception as e:
        print("SCAN no_chart " + str(e)[:60])


def main(argv=None):
    A = sys.argv[1:] if argv is None else list(argv)
    src = A[0]
    pre = A[A.index("--out") + 1] if "--out" in A else os.path.splitext(src)[0]
    rows = read_jsonl(src)
    ok, stats, groups = _collect(rows)
    _print_report(stats, groups)
    write_json(pre + '_summary.json', dict(
        total=stats["total"], ok=stats["ok"], error=stats["error"], uv=stats["uv"],
        welded=stats["welded"], debris=len([r for r in ok if r['debris'] > 0]),
        debris_big=len([r for r in ok if r['debris'] >= 500])), indent=1)
    print("\nSCAN summary " + pre + "_summary.json")
    _draw_chart(ok, stats, pre)

if __name__ == "__main__":
    main()
