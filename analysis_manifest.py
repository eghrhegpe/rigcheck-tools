#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""analysis_manifest：把一次白模体检的现行读数固化成单一事实来源，并反查一致性。

用法：
  python _rigcheck/analysis_manifest.py build --summary td_gate64/true_depth_summary.json \
      --buried td_gate64/buried_vertices.csv --obj <x.obj> [--si si_v3.json] --out analysis_manifest.json
  python _rigcheck/analysis_manifest.py verify analysis_manifest.json [--report <说明.md>]

verify 做三件事：① manifest 内部计数守恒且能从 CSV 反查到唯一顶点；② 原始 summary/CSV 再读一遍对得上；
③ 给了 --report 时，报告必须出现现行核心读数；输入哈希（obj/si）变了标 stale。
"""
from __future__ import annotations
import argparse
import collections
import csv
import hashlib
import json
import os
import sys

REV = "manifest-v1"


def sha16(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]


def build(summary_path, buried_path, obj=None, si=None, extra=None):
    with open(summary_path, encoding="utf-8") as f:
        s = json.load(f)
    with open(buried_path, encoding="utf-8") as f:
        rows_all = list(csv.DictReader(f))
    tmin = float(min(s.get("thresholds") or [5.0]))
    rows = [r for r in rows_all if float(r.get("dist_mm") or 0.0) > tmin]
    bw = s.get("buried_w") or {}
    vis = bw.get("visibility_gt") or {}
    # 现行口径：最小阈值那一档（>5 mm）
    tkeys = sorted(vis.keys(), key=float)
    k5 = tkeys[0] if tkeys else "5"
    c5 = vis.get(k5, {})
    visible_rows = [r for r in rows if r.get("visibility_status") == "sampled_visible"]
    hidden_rows = [r for r in rows if r.get("visibility_status") == "sampled_hidden"]
    strong = [r for r in rows if r.get("vis_frac") and float(r["vis_frac"]) >= 0.15]
    vcfg = (s.get("buried_w") or {}).get("visibility_cfg") or {}
    near_mm = float(vcfg.get("boundary_near_mm", 20.0))
    trusted = [r for r in strong if r.get("boundary_mm") not in (None, "")
               and float(r["boundary_mm"]) > near_mm]
    m = dict(
        rev=REV, dataset=extra.get("dataset") if extra else os.path.basename(os.path.dirname(os.path.abspath(buried_path))),
        candidate_mode=s.get("candidate_mode"),
        candidate_generation=s.get("candidate_generation"),
        geometry_health=s.get("geometry_health"),
        visibility_directions=vcfg.get("dirs"),
        opening_exclusion_mm=vcfg.get("boundary_near_mm"),
        thresholds_mm=s.get("thresholds"),
        buried_gt=bw.get("gt"), buried_max_mm=bw.get("max_mm"),
        min_threshold_mm=tmin, buried_vertices=int(len(rows)),
        visible_vertices=int(c5.get("visible", len(visible_rows))),
        hidden_vertices=int(c5.get("hidden", len(hidden_rows))),
        undetermined_vertices=int(c5.get("undetermined", 0)),
        strong_exterior_vertices=int(len(strong)),
        trusted_strong_exterior_vertices=int(len(trusted)),
        trusted_strong_vertices=[dict(vertex=int(r["vertex"]), source_part=int(r["source_part"]),
                                      target_shell=int(r["target_shell"]), dist_mm=float(r["dist_mm"]),
                                      vis_frac=float(r["vis_frac"]), boundary_mm=float(r["boundary_mm"]))
                                 for r in trusted],
        invariants=s.get("invariants"),
        sources=dict(
            obj_sha16=sha16(obj) if obj and os.path.exists(obj) else (s.get("src_sha16") if not obj else None),
            si_sha16=sha16(si) if si and os.path.exists(si) else None,
            summary_sha16=sha16(summary_path),
            buried_csv_sha16=sha16(buried_path),
            tool=dict(name=s.get("tool"), rev=s.get("rev")),
        ),
        files=dict(summary=os.path.abspath(summary_path), buried_csv=os.path.abspath(buried_path),
                   obj=os.path.abspath(obj) if obj else None, si=os.path.abspath(si) if si else None),
    )
    if extra:
        m.update({k: v for k, v in extra.items() if k != "dataset"})
    return m


def verify(manifest, report_text=None):
    issues = []
    g = manifest.get("candidate_generation") or {}
    if manifest.get("candidate_mode") != "all_cross":
        issues.append("candidate_mode=%r 非 all_cross，不能作为正式统计" % manifest.get("candidate_mode"))
    if g and not g.get("complete"):
        issues.append("候选集不完整（truncated=%s）" % g.get("truncated"))
    if (manifest.get("invariants") or {}).get("ok") is not True:
        issues.append("工具侧统计不变量未通过")
    n = int(manifest.get("buried_vertices", -1))
    vis = int(manifest.get("visible_vertices", 0))
    hid = int(manifest.get("hidden_vertices", 0))
    und = int(manifest.get("undetermined_vertices", 0))
    if vis + hid + und != n:
        issues.append("visible(%d)+hidden(%d)+undetermined(%d) != buried(%d)" % (vis, hid, und, n))
    gt = manifest.get("buried_gt") or {}
    if gt:
        lo = sorted(gt.keys(), key=float)[0]
        if int(gt[lo]) != n:
            issues.append("buried_gt[%s]=%s != rows %d" % (lo, gt[lo], n))
    if int(manifest.get("trusted_strong_exterior_vertices", 0)) > int(manifest.get("strong_exterior_vertices", 0)):
        issues.append("trusted_strong > strong")
    for tv in manifest.get("trusted_strong_vertices") or []:
        if tv.get("vis_frac", 0) < 0.15:
            issues.append("trusted vertex %s vis_frac<0.15" % tv.get("vertex"))
    # CSV 反查：唯一顶点数 = buried_vertices
    bur = (manifest.get("files") or {}).get("buried_csv")
    if bur and os.path.exists(bur):
        with open(bur, encoding="utf-8") as f:
            rows_all = list(csv.DictReader(f))
        tmin = float(manifest.get("min_threshold_mm", 5.0))
        rows = [r for r in rows_all if float(r.get("dist_mm") or 0.0) > tmin]
        if len(rows) != n:
            issues.append("CSV >%gmm 行数 %d != manifest %d" % (tmin, len(rows), n))
        uniq = {(r.get("vertex"), r.get("target_shell")) for r in rows}
        if len(uniq) != n:
            issues.append("CSV 唯一(顶点,目标壳) %d != %d" % (len(uniq), n))
        for tv in manifest.get("trusted_strong_vertices") or []:
            if not any(int(r["vertex"]) == tv["vertex"] and int(r["target_shell"]) == tv["target_shell"] for r in rows):
                issues.append("可信强外露顶点 %s 在 CSV 中找不到" % tv.get("vertex"))
        if sha16(bur) != (manifest.get("sources") or {}).get("buried_csv_sha16"):
            issues.append("buried CSV 哈希变化，manifest 过期")
    else:
        issues.append("找不到 buried CSV，无法反查")
    # 输入哈希是否变了
    sr = manifest.get("sources") or {}
    fl = manifest.get("files") or {}
    for key, hkey in (("obj", "obj_sha16"), ("si", "si_sha16")):
        p = fl.get(key)
        if p and os.path.exists(p) and sr.get(hkey) and sha16(p) != sr[hkey]:
            issues.append("输入 %s 哈希变化，旧 manifest/报告已过期" % key)
    if report_text is not None:
        must = [str(n), str(vis), str(hid)]
        for token in must:
            if token not in report_text:
                issues.append("报告缺少现行读数 %s" % token)
    return dict(ok=not issues, issues=issues)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--summary", required=True); b.add_argument("--buried", required=True)
    b.add_argument("--obj"); b.add_argument("--si"); b.add_argument("--dataset"); b.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("manifest"); v.add_argument("--report")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        m = build(a.summary, a.buried, a.obj, a.si, {"dataset": a.dataset} if a.dataset else None)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=2)
        r = verify(m)
        print("manifest built: %s  verify=%s" % (a.out, "OK" if r["ok"] else r["issues"]))
        return 0 if r["ok"] else 1
    with open(a.manifest, encoding="utf-8") as f:
        m = json.load(f)
    txt = None
    if a.report:
        with open(a.report, encoding="utf-8") as f:
            txt = f.read()
    r = verify(m, txt)
    print("manifest verify: %s" % ("OK" if r["ok"] else "; ".join(r["issues"])))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
