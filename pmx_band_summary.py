"""pmx_band_summary — 把 pmx_baseline_band/ 的 manifest 聚成「商用基线带」表

读 _rigcheck/reports/pmx_baseline_band/manifest.json + 每件 *.probe.json 的 worst 明细，
输出：逐件表 + p25/中位/p75/p90 分位 + 与自家交付件、旧 4 件点对照。

跑法（裸 python，-I 视需要）：
  python _rigcheck/pmx_band_summary.py [--write]
  # --write 把汇总落 reports/pmx_baseline_band/band_summary.json
"""
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BAND = HERE / "reports" / "pmx_baseline_band"

# 自家交付件对照：不硬编码——从 _rigcheck/reports/status.json 的 deform_summary 派生
# （toollint/hardcoded-asset-name 规矩；status 里没有的件自然不进表）
OLD4 = {  # docs/001 旧口径（超线边 = 峰值口径单值，非 Σ），只作历史锚
    "波塞冬": dict(sum_over=355, peak_mm=411), "Violet": dict(sum_over=222, peak_mm=73),
    "咩栗": dict(sum_over=178, peak_mm=31), "爱丽丝": dict(sum_over=141, peak_mm=37),
}


def ours_from_status():
    sf = HERE / "reports" / "status.json"
    if not sf.exists():
        return {}
    out = {}
    for a in json.loads(sf.read_text(encoding="utf-8")).get("assets", []):
        ds = a.get("deform") or {}
        if ds.get("over_total") is None:
            continue
        tri = a.get("tri") or 0
        n = ds.get("poses_run") or 0
        out[a.get("dir", "?")] = dict(
            sum_over=ds["over_total"], peak_mm=ds.get("peak_mm"), gate=ds.get("gate_mm"),
            poses=n, tri=tri,
            edge_per_ktri_pose=round(ds["over_total"] / (tri / 1000 * max(n, 1)), 3) if tri and n else None)
    return out


def pct(vals, p):
    vals = sorted(vals)
    if not vals:
        return None
    k = (len(vals) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(vals) - 1)
    return round(vals[f] + (vals[c] - vals[f]) * (k - f), 2)


def md_tables(band, rows, ours, old4, ours_caliber=None):
    """生成 markdown 表（数字全部来自机读汇总，不手抄）。"""
    L = []
    L.append("### 分位带（n=%d）\n" % band["failed_rate_p99"]["n"])
    L.append("| 指标 | min | p25 | 中位 | p75 | p90 | max |")
    L.append("|---|---:|---:|---:|---:|---:|---:|")
    names = {"failed_rate_p99": "p99 超线率 %", "sum_gt_edge": "Σ超线边",
             "sum_gt_2x": "Σ>2×线边", "edge_per_pose": "Σ超线边/姿态",
             "edge_per_ktri_pose": "Σ超线边/(千面×姿态)", "worst_max_mm": "单骨最坏 mm",
             "worst_p99_mm": "最坏姿态 p99 mm", "worst_p99_x_gate": "最坏 p99/gate"}
    for col, label in names.items():
        if col not in band:
            continue
        b = band[col]
        L.append(f"| {label} | {b['min']} | {b['p25']} | {b['median']} | {b['p75']} | {b['p90']} | {b['max']} |")
    L.append("\n### 逐件\n")
    L.append("| 件 | verdict | p99超线% | Σ超线边 | Σ2× | 最坏mm | 最坏p99/gate | e/ktri/pose |")
    L.append("|---|---|---:|---:|---:|---:|---:|---:|")
    short = lambda s: (s[:38] + "…") if len(s) > 38 else s
    for r in rows:
        if r.get("status") != "done":
            L.append(f"| {short(r['file'])} | {r['status']} | — | — | — | — | — | — |")
            continue
        L.append(f"| {short(r['file'])} | {r['verdict']} | {r['failed_rate_p99']} | {r['sum_gt_edge']} | "
                 f"{r['sum_gt_2x']} | {r['worst_max_mm']:.1f} | {r['worst_p99_x_gate']} | {r['edge_per_ktri_pose']} |")
    L.append("\n### 自家交付件（status.json deform 字段，旧口径）\n")
    L.append("| 资产 | Σ超线边 | 峰值 mm | gate mm | 姿态数 | e/ktri/pose |")
    L.append("|---|---:|---:|---:|---:|---:|")
    for name, d in ours.items():
        L.append(f"| {name} | {d['sum_over']} | {d['peak_mm']} | {d['gate']} | {d['poses']} | {d['edge_per_ktri_pose']} |")
    if ours_caliber:
        L.append("\n### 自家交付 GLB 同口径复测（glb_probe rev3，与 PMX 带同协议）\n")
        L.append("| 资产 | verdict | p99超线% | Σ超线边 | 最坏mm | e/ktri/pose | gate mm |")
        L.append("|---|---|---:|---:|---:|---:|---:|")
        for r in ours_caliber:
            L.append(f"| {r['file']} | {r['verdict']} | {r['failed_rate_p99']} | {r['sum_gt_edge']} | "
                     f"{r['worst_max_mm']:.1f} | {r['edge_per_ktri_pose']} | {r['gate_mm']} |")
    return "\n".join(L)


def ours_same_caliber():
    """读 ours_*.probe.json（自家交付 GLB 同口径复测），与 PMX 带同一口径。"""
    tri = {a.get("dir"): a.get("tri") for a in
           json.loads((HERE / "reports" / "status.json").read_text(encoding="utf-8")).get("assets", [])}
    rows = []
    for f in sorted(BAND.glob("ours_*.probe.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        dv = d.get("deform_verdict") or {}
        n = d.get("poses_run") or 0
        gt = sum(a.get("gt_edge", 0) for a in d.get("all_poses", []))
        name = f.name[len("ours_"):-len(".probe.json")]
        t = tri.get(name) or 0
        rows.append({
            "file": name, "verdict": dv.get("verdict"), "poses_run": n,
            "failed_p99": d.get("failed_poses_p99"), "failed_spike": d.get("failed_poses_spike"),
            "failed_rate_p99": round(100 * (d.get("failed_poses_p99") or 0) / max(n, 1), 1),
            "sum_gt_edge": gt, "worst_max_mm": max((a.get("max_mm", 0) for a in d.get("all_poses", [])), default=0),
            "edge_per_ktri_pose": round(gt / (t / 1000 * n), 3) if t and n else None,
            "gate_mm": d.get("gate_mm"),
        })
    return rows


def main(argv=None):
    argv = sys.argv if argv is None else argv
    mf = json.loads((BAND / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for key, rec in mf["items"].items():
        if rec.get("status") != "done":
            rows.append({"file": key, "status": rec.get("status"),
                         "err": (rec.get("err") or "")[:160]})
            continue
        pr = rec["probe"]
        rt = rec.get("roundtrip") or {}
        scene = rt.get("scene") or {}
        rig = rt.get("rig") or {}
        stem = Path(key).stem[:60].replace(" ", "_")
        worst = []
        pf = BAND / f"{stem}.probe.json"
        if pf.exists():
            full = json.loads(pf.read_text(encoding="utf-8"))
            w = (full.get("worst") or [{}])[0]
            worst = [w.get("p99_mm"), round((w.get("p99_mm") or 0) / max(pr["gate_mm"], 0.01), 1)]
        rows.append({
            "file": key, "status": "done", "verdict": pr["verdict"],
            "tris": scene.get("tris"), "bones": rig.get("bones"),
            "bones_deform": pr["bones_deform"], "poses_run": pr["poses_run"],
            "morphs": scene.get("shape_keys"),
            "failed_p99": pr["failed_p99"], "failed_spike": pr["failed_spike"],
            "failed_rate_p99": round(pr["failed_p99"] / max(pr["poses_run"], 1) * 100, 1),
            "sum_gt_edge": pr["sum_gt_edge"], "sum_gt_2x": pr["sum_gt_2x"],
            "edge_per_pose": round(pr["sum_gt_edge"] / max(pr["poses_run"], 1), 1),
            "edge_per_ktri_pose": round(
                pr["sum_gt_edge"] / max((scene.get("tris") or 0) / 1000 * pr["poses_run"], 1e-9), 3),
            "worst_max_mm": pr["worst_max_mm"], "worst_p99_mm": worst[0],
            "worst_p99_x_gate": worst[1], "gate_mm": pr["gate_mm"],
            "named_failed": pr.get("named_failed"), "named_runs": pr.get("named_runs"),
        })

    ok = [r for r in rows if r.get("status") == "done"]
    band = {}
    for col in ("failed_rate_p99", "sum_gt_edge", "sum_gt_2x", "edge_per_pose",
                "edge_per_ktri_pose", "worst_max_mm", "worst_p99_mm", "worst_p99_x_gate"):
        vals = [r[col] for r in ok if r.get(col) is not None]
        if vals:
            band[col] = {"n": len(vals), "min": min(vals), "p25": pct(vals, 25),
                         "median": round(statistics.median(vals), 2), "p75": pct(vals, 75),
                         "p90": pct(vals, 90), "max": max(vals)}
    out = {"generated": time_now(), "n_sample": len(rows), "n_done": len(ok),
           "n_fail": len(rows) - len(ok), "band": band, "rows": rows,
           "ours_reference": ours_from_status(), "old4_reference": OLD4,
           "ours_same_caliber": ours_same_caliber()}
    print(json.dumps(band, ensure_ascii=False, indent=1))
    print("\n逐件：")
    for r in ok:
        print(f"  {r['file'][:44]:<46} verdict={r['verdict']:<8} "
              f"failed_p99={r['failed_rate_p99']:>5}%  Σedge={r['sum_gt_edge']:>7}  "
              f"Σ2x={r['sum_gt_2x']:>6}  worst={r['worst_max_mm']:>7.1f}mm  "
              f"e/ktri/pose={r['edge_per_ktri_pose']}")
    for r in rows:
        if r.get("status") != "done":
            print(f"  [FAILED] {r['file'][:50]}: {r.get('status')} {(r.get('err') or '')[:100]}")
    if "--write" in argv:
        (BAND / "band_summary.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nwrote {BAND / 'band_summary.json'}")
    if "--md" in argv and ok:
        md = md_tables(band, rows, out["ours_reference"], OLD4, out["ours_same_caliber"])
        (BAND / "band_tables.md").write_text(md, encoding="utf-8")
        print(f"wrote {BAND / 'band_tables.md'}")


def time_now():
    import time
    return time.strftime("%F %T")


if __name__ == "__main__":
    main()
