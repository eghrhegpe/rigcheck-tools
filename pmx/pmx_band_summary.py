"""pmx_band_summary — 把 pmx_baseline_band/ 的 manifest 聚成「商用基线带」表

读 _rigcheck/reports/pmx_baseline_band/manifest.json + 每件 *.probe.json 的 worst 明细，
输出：逐件表 + p25/中位/p75/p90 分位 + 与自家交付件、旧 4 件点对照。

跑法（裸 python，-I 视需要）：
  python _rigcheck/pmx_band_summary.py [--write]
  # --write 把汇总落 reports/pmx_baseline_band/band_summary.json
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 族目录：上提一层到 _rigcheck/
from rigcheck_util import pct  # noqa: E402
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # 族目录：脚本的「仓库根」是 _rigcheck/，不是本文件所在目录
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
def ours_owner_audit():
    """主导骨归属：owner 远挂（ours_attr/*.owner.txt）+ response 跨区（*.response.json）。

    远挂 = 顶点主导骨几何上够不着（>150mm），owner_dist_probe 口径（docs/1067 §六）；
    跨区 = 件主导骨不在自身最近骨 / 挂了个寂寞，response_probe 口径。
    交付 blend 多为单 Body 件，cross-side 不可量（side_mix 0 件），不进本表。
    """
    import re
    wh = {}
    if (BAND / "ours_weight_hist.json").exists():
        wh = {r["asset"]: r for r in json.loads(
            (BAND / "ours_weight_hist.json").read_text(encoding="utf-8"))}
    out = {}
    for f in sorted((BAND / "ours_attr").glob("*.owner.txt")):
        a = f.name[:-len(".owner.txt")]
        txt = f.read_text(encoding="utf-8")
        m = re.search(r"\[own\] 合计：有权顶点 (\d+)｜远挂 (\d+)（([\d.]+)%）", txt)
        w = re.search(r"最远 (\d+)mm @\S+→(\S+)", txt)
        entry = {"weighted_verts": int(m.group(1)) if m else None,
                 "far_hung": int(m.group(2)) if m else None,
                 "far_pct": float(m.group(3)) if m else None,
                 "far_worst_mm": int(w.group(1)) if w else None,
                 "far_worst_bone": w.group(2) if w else None}
        rh = re.search(r"RESPONSE SUMMARY owner_off=(\d+) rigid=(\d+) class_hint=(\d+) parts=(\d+)",
                       txt)
        if rh:  # owner 与 response 同批跑，文本里各有一段
            entry.update(owner_off=int(rh.group(1)), rigid=int(rh.group(2)),
                         class_hint=int(rh.group(3)), resp_parts=int(rh.group(4)))
        else:  # response.json 单源（owner 日志没带 summary 行）
            rf = BAND / "ours_attr" / f"{a}.response.json"
            if rf.exists():
                s = json.loads(rf.read_text(encoding="utf-8")).get("summary") or {}
                entry.update(owner_off=s.get("owner_off"), rigid=s.get("rigid"),
                             class_hint=s.get("class_hint"), resp_parts=s.get("parts"))
        wha = wh.get(a)
        entry["single_pct"] = wha.get("single_pct") if wha else None
        out[a] = entry
    return out


# 7 核心语义骨族——两边命名姿态**同族同变体**（arm/fist/leg/knee/elbow/torso/walk）。
# 自家 head_turn 只跑出 1 个变体（PMX 7 个，head_turn 匹配在自家 DEF- 骨架上不稳），
# 剔除后两边都恰好 48 个命名姿态——这是跨骨密度唯一「同姿态集」通道。
CORE_POSES = ("arm_raise", "elbow_bend", "fist", "leg_raise", "knee_bend",
              "torso_twist", "walk")


def core_channel(path, tris):
    """核心 7 族命名姿态 e/(千面×姿态)——按族匹配、不依赖骨命名（q_/_dummy_ 两侧通用）。

    返回 (密度, 跑的 core 姿态数, 其中 FAIL 姿态数)——FAIL 率是与 PMX 带同协议、
    最干净的可比项（同 48 姿态集、同为 gate 判定），比密度值少受面密度/gate 混叠。
    """
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    sel = [n for n in (d.get("named_poses") or []) if n.get("pose") in CORE_POSES]
    if not sel or not tris:
        return None, len(sel), 0
    return (round(sum(n.get("gt_edge", 0) for n in sel) / (tris / 1000 * len(sel)), 3),
            len(sel), sum(1 for n in sel if n.get("verdict") == "FAIL"))


def core_band():
    """PMX 带与自家交付件同通道对照。

    两个可比项：
      1. 密度 e/(千面×core姿态)——受两边面密度/gate 混叠，只作参考；
      2. 命名姿态 FAIL 率——同 48 姿态集、同 gate 判定，**最干净**（两边姿态集、判据完全相同，
         不掺面密度），作为主判据。
    PMX 侧 tris 取 manifest 往返场景，自家取 status.json（与 e/ktri/pose 列同源）。
    """
    mf = json.loads((BAND / "manifest.json").read_text(encoding="utf-8"))
    pmx_dens, pmx_fail, pmx_runs = [], [], []
    for key, rec in mf["items"].items():
        if rec.get("status") != "done":
            continue
        rt = rec.get("roundtrip")
        scene = (rt or {}).get("scene")
        tris = (scene or {}).get("tris")
        v, n, fail = core_channel(BAND / f"{Path(key).stem[:60].replace(' ', '_')}.probe.json", tris)
        if v is not None:
            pmx_dens.append(v)
            pmx_fail.append(fail)
            pmx_runs.append(n)
    per_asset, ours_dens, ours_fail, ours_runs = {}, [], [], []
    st = {a.get("dir"): a.get("tri") for a in
          json.loads((HERE / "reports" / "status.json").read_text(encoding="utf-8")).get("assets", [])}
    for f in sorted(BAND.glob("ours_*.probe.json")):
        a = f.name[len("ours_"):-len(".probe.json")]
        v, n, fail = core_channel(f, st.get(a) or 0)
        if v is not None:
            per_asset[a] = v
            ours_dens.append(v)
            ours_fail.append(fail)
            ours_runs.append(n)
    med = lambda vs: round(statistics.median(vs), 3) if vs else None
    fr = lambda fs, rs: round(100 * sum(fs) / max(sum(rs), 1), 1)
    return {
        "pmx": {"n": len(pmx_dens), "median": med(pmx_dens),
                "p10": pct(pmx_dens, 10), "p90": pct(pmx_dens, 90),
                "named_fail_rate": fr(pmx_fail, pmx_runs)},
        "ours": {"n": len(ours_dens), "median": med(ours_dens),
                 "min": min(ours_dens) if ours_dens else None,
                 "max": max(ours_dens) if ours_dens else None,
                 "named_fail_rate": fr(ours_fail, ours_runs)},
        "ratio": round(med(ours_dens) / med(pmx_dens), 1) if med(pmx_dens) else None,
        "per_asset": per_asset,
        "families": list(CORE_POSES)}


def owner_md(owner, core):
    """主导骨归属表：单影响 / 远挂 / 跨区 / 核心骨 e/(千面×姿态) 逐件对照。"""
    L = ["\n### 主导骨归属（单影响 × 远挂 × 跨区 × 核心骨通道）\n"]
    L.append("| 资产 | 单影响 % | 远挂(>150mm) | 最远 mm@骨 | 跨区 owner_off/rigid | 核心骨 e/(千面×姿态) |")
    L.append("|---|---:|---:|---|---|---:|")
    per = (core.get("per_asset") or {})
    for a, e in owner.items():
        L.append(f"| {a} | {e.get('single_pct')} | {e.get('far_pct')}% | "
                 f"{e.get('far_worst_mm') or '—'}@{e.get('far_worst_bone') or '—'} | "
                 f"{e.get('owner_off')}/{e.get('rigid')} | {per.get(a)} |")
    L.append(f"\n核心骨通道（7 个语义关节族、**剔除 head_turn**，两边同姿态集 48 个）：")
    L.append(f"  - **命名姿态 FAIL 率（主判据，同 48 姿态集 + 同 gate 判定）**："
             f"PMX {core['pmx']['named_fail_rate']}% vs 自家 {core['ours']['named_fail_rate']}%——"
             f"自家 48 个语义姿态几乎每个都判 FAIL，PMX 带中位只 {core['pmx']['named_fail_rate']}%；")
    L.append(f"  - 密度 e/(千面×姿态)（参考，受面密度/gate 混叠）：PMX 中位 "
             f"{core['pmx']['median']}（p90 {core['pmx']['p90']}） vs 自家 {core['ours']['median']}"
             f"（{core['ours']['min']}–{core['ours']['max']}）。")
    return "\n".join(L)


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
           "ours_same_caliber": ours_same_caliber(),
           "ours_owner": ours_owner_audit(), "core_channel": core_band()}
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
        if out["ours_owner"]:
            md += "\n" + owner_md(out["ours_owner"], out["core_channel"])
        (BAND / "band_tables.md").write_text(md, encoding="utf-8")
        print(f"wrote {BAND / 'band_tables.md'}")


def time_now():
    import time
    return time.strftime("%F %T")


if __name__ == "__main__":
    main()
