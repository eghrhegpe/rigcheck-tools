"""全库体检定级 + 出图（§二十.159）。

读 obj_scan / atlas_batch 合并后的 jsonl，按"物理连体程度"分三档：

  MONO      max_shell_share ≥ 0.80   整件几乎一个壳：M0 完全不可分，只能靠 M2
  WELD_ARM  0 < share < 0.80 且有焊死壳  躯干/四肢各自成件，但手臂与躯干被焊在一起
  CLEAN     无焊死壳                   M0 就能分开

用法: python3 atlas_class.py <scan.jsonl> [--out prefix]
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from proc_io import read_jsonl  # noqa: E402
import sys, os, json, collections
import numpy as np
from rigcheck_util import write_json  # noqa: E402


def _classify(row):
    if row["welded_shells"] == 0:
        return "CLEAN"
    return "MONO" if row["max_shell_share"] >= 0.80 else "WELD_ARM"


def _series_of(row):
    p = row["file"].split("/")
    return p[1] if len(p) > 1 else "?"


def _annotate(rows):
    for r in rows:
        r["cls"] = _classify(r)
        r["series"] = _series_of(r)


def _summaries(rows):
    cnt = collections.Counter(r["cls"] for r in rows)
    uv = sum(1 for r in rows if r["uv"])
    ser = collections.Counter(r["series"] for r in rows)
    return cnt, uv, ser


def _print_overview(rows, cnt, uv, ser):
    print("CLASS total=%d uv=%d/%d" % (len(rows), uv, len(rows)))
    for k in ("MONO", "WELD_ARM", "CLEAN"):
        sub = [r for r in rows if r["cls"] == k]
        print("CLASS %-9s n=%-3d uv=%-3d avg_v=%.0f" % (
            k, len(sub), sum(1 for r in sub if r["uv"]),
            np.mean([r["verts"] for r in sub]) if sub else 0))
    print("CLASS series=%d" % len(ser))
    for s, n in ser.most_common():
        sub = [r for r in rows if r["series"] == s]
        w = sum(1 for r in sub if r["welded_shells"] > 0)
        print("CLASS  %-24s n=%-3d welded=%-3d uv=%-3d" % (s, n, w, sum(1 for r in sub if r["uv"])))


def _write_class_json(pre, rows, uv, cnt, ser):
    series = {s: dict(
        n=n,
        welded=sum((1 for r in rows if r['series'] == s and r['welded_shells'] > 0)),
        uv=sum((1 for r in rows if r['series'] == s and r['uv'])))
        for s, n in ser.items()}
    write_json(pre + '_class.json',
               dict(total=len(rows), uv=uv, count=dict(cnt), series=series), indent=1)


def _draw_class_counts(ax, rows):
    order = ["MONO", "WELD_ARM", "CLEAN"]
    uv_only = [sum(1 for r in rows if r["cls"] == k and r["uv"]) for k in order]
    no_uv = [sum(1 for r in rows if r["cls"] == k and not r["uv"]) for k in order]
    ax.bar(range(3), uv_only, color=["#3b7dd8"] * 3, label="有 UV（M2 可用）")
    ax.bar(range(3), no_uv, bottom=uv_only, color=["#c94f4f"] * 3, label="无 UV（只剩 M0/M3）")
    for i in range(3):
        ax.text(i, uv_only[i] + no_uv[i] + 1, str(uv_only[i] + no_uv[i]), ha="center", fontsize=10)
    ax.set_xticks(range(3))
    ax.set_xticklabels(["MONO\n整体一块", "WELD_ARM\n袖焊进躯干", "CLEAN\nM0 可分开"], fontsize=9)
    ax.set_ylabel("文件数")
    ax.set_title("全库 %d 件：物理连体程度 × 有无 UV" % len(rows), fontsize=10)
    ax.legend(fontsize=8)
    ax.grid(axis="y", alpha=0.25)


def _draw_series_counts(ax, rows, ser):
    ss = sorted(ser, key=lambda s: -sum(1 for r in rows if r["series"] == s))
    w = [sum(1 for r in rows if r["series"] == s and r["welded_shells"] > 0) for s in ss]
    t = [ser[s] for s in ss]
    ax.barh(range(len(ss))[::-1], w, color="#c94f4f")
    ax.barh(range(len(ss))[::-1], [t[i] - w[i] for i in range(len(ss))],
            left=w, color="#9ec5a0")
    for i, s in enumerate(ss):
        ax.text(t[i] + 0.3, len(ss) - 1 - i, "%d/%d" % (w[i], t[i]), va="center", fontsize=8)
    ax.set_yticks(range(len(ss))[::-1])
    ax.set_yticklabels(ss, fontsize=8)
    ax.set_xlabel("件数（红=有焊死壳，绿=干净）")
    ax.set_title("按角色系列", fontsize=10)
    ax.grid(axis="x", alpha=0.25)


def _save_chart(pre, rows, ser):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(1, 2, figsize=(15.5, 6.4))
    _draw_class_counts(axs[0], rows)
    _draw_series_counts(axs[1], rows, ser)
    fig.tight_layout()
    fig.savefig(pre + "_class.png", dpi=140)
    print("CLASS chart " + pre + "_class.png")


def main(argv=None):
    A = sys.argv[1:] if argv is None else argv
    src = A[0]
    pre = A[A.index("--out") + 1] if "--out" in A else os.path.splitext(src)[0]
    rows = [r for r in read_jsonl(src) if "error" not in r]
    _annotate(rows)
    cnt, uv, ser = _summaries(rows)
    _print_overview(rows, cnt, uv, ser)
    _write_class_json(pre, rows, uv, cnt, ser)
    print("CLASS json " + pre + "_class.json")
    try:
        _save_chart(pre, rows, ser)
    except Exception as e:
        print("CLASS no_chart " + str(e)[:70])


if __name__ == "__main__":
    main()
