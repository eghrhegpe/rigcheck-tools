#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""analysis_manifest：把一次白模体检的现行读数固化成单一事实来源，并反查一致性。

用法：
  python _rigcheck/analysis_manifest.py build --summary td_gate64/true_depth_summary.json \
      --buried td_gate64/buried_vertices.csv --obj <x.obj> [--si si_v3.json] --out analysis_manifest.json
  python _rigcheck/analysis_manifest.py verify analysis_manifest.json [--report <说明.md>]

verify 做的事：① 从 buried CSV 现场重算计数（唯一行/唯一顶点/可见/隐藏/不可判定/强外露/可信外露），
与 manifest 及 summary 同时比对；② 校验 summary/CSV/OBJ/SI 的来源哈希与存在性（缺失也算过期）；
③ 给了 --report 时，报告必须带上下文标签地出现现行核心读数。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/asset)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import csv
import os
import re
import sys

REV = "manifest-v2"
STRONG_FRAC = 0.15

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import sha16_file as sha16  # noqa: E402


def _fnum(v, default=0.0):
    if v is None or v == "":
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _csv_stats(rows_all, tmin, near_mm):
    """从 CSV 现场重算；CSV 行过滤口径 = dist_mm > tmin（与 selfint_true_depth 一致）。"""
    rows = [r for r in rows_all if _fnum(r.get("dist_mm")) > tmin]
    pair_keys = [(str(r.get("vertex", "")).strip(), str(r.get("target_shell", "")).strip()) for r in rows]
    dup_pairs = len(pair_keys) - len(set(pair_keys))
    unique_vertices = len({str(r.get("vertex", "")).strip() for r in rows})
    visible_rows = [r for r in rows if r.get("visibility_status") == "sampled_visible"]
    hidden_rows = [r for r in rows if r.get("visibility_status") == "sampled_hidden"]
    undetermined = len(rows) - len(visible_rows) - len(hidden_rows)
    strong = [r for r in rows if _fnum(r.get("vis_frac")) >= STRONG_FRAC]
    trusted = []
    strong_exposed = 0
    for r in strong:
        braw = r.get("boundary_mm")
        near = braw not in (None, "") and _fnum(braw) <= near_mm
        if not near:
            strong_exposed += 1
        if braw not in (None, "") and _fnum(braw) > near_mm:
            trusted.append(r)
    return dict(rows=rows, n=len(rows), unique_vertices=unique_vertices, dup_pairs=dup_pairs,
                visible=len(visible_rows), hidden=len(hidden_rows), undetermined=undetermined,
                strong=len(strong), strong_exposed=strong_exposed, trusted=trusted,
                trusted_n=len(trusted))


def _threshold_key(vis, tmin):
    if not vis:
        return None
    keys = sorted(vis.keys(), key=float)
    for k in keys:
        if abs(float(k) - float(tmin)) < 1e-9:
            return k
    return keys[0]


def build(summary_path, buried_path, obj=None, si=None, extra=None):
    if not os.path.exists(summary_path):
        raise FileNotFoundError("summary 不存在: %s" % summary_path)
    if not os.path.exists(buried_path):
        raise FileNotFoundError("buried CSV 不存在: %s" % buried_path)
    if obj and not os.path.exists(obj):
        raise FileNotFoundError("OBJ 不存在: %s" % obj)
    if si and not os.path.exists(si):
        raise FileNotFoundError("SI 不存在: %s" % si)
    s = read_json(summary_path)
    with open(buried_path, encoding="utf-8") as f:
        rows_all = list(csv.DictReader(f))
    tmin = float(min(s.get("thresholds") or [5.0]))
    bw = s.get("buried_w") or {}
    vis = bw.get("visibility_gt") or {}
    vcfg = bw.get("visibility_cfg") or {}
    near_mm = float(vcfg.get("boundary_near_mm", 20.0))
    st = _csv_stats(rows_all, tmin, near_mm)
    trusted = st["trusted"]
    m = dict(
        rev=REV, dataset=extra.get("dataset") if extra else os.path.basename(os.path.dirname(os.path.abspath(buried_path))),
        candidate_mode=s.get("candidate_mode"),
        candidate_generation=s.get("candidate_generation"),
        geometry_health=s.get("geometry_health"),
        visibility_directions=vcfg.get("dirs"),
        opening_exclusion_mm=vcfg.get("boundary_near_mm"),
        thresholds_mm=s.get("thresholds"),
        buried_gt=bw.get("gt"), buried_max_mm=bw.get("max_mm"),
        min_threshold_mm=tmin,
        buried_vertices=st["n"],
        buried_rows=len(rows_all),
        unique_buried_vertices=st["unique_vertices"],
        visible_vertices=st["visible"],
        hidden_vertices=st["hidden"],
        undetermined_vertices=st["undetermined"],
        strong_exterior_vertices=st["strong"],
        strong_exposed_vertices=st["strong_exposed"],
        trusted_strong_exterior_vertices=len(trusted),
        trusted_strong_vertices=[dict(vertex=int(r["vertex"]), source_part=int(r["source_part"]),
                                      target_shell=int(r["target_shell"]), dist_mm=float(r["dist_mm"]),
                                      vis_frac=float(r["vis_frac"]), boundary_mm=float(r["boundary_mm"]))
                                 for r in trusted],
        invariants=s.get("invariants"),
        sources=dict(
            obj_sha16=sha16(obj) if obj else (s.get("src_sha16") if not obj else None),
            si_sha16=sha16(si) if si else None,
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


def _report_metric(text, labels, value):
    v = str(int(value))
    pat = r"(?:%s)[^\d\n]{0,12}(?<!\d)%s(?!\d)" % ("|".join(labels), re.escape(v))
    return re.search(pat, text, re.I) is not None


def verify(manifest, report_text=None):
    issues = []
    g = manifest.get("candidate_generation")
    if not isinstance(g, dict) or not g:
        issues.append("缺少候选集完整性信息 candidate_generation")
    elif g.get("complete") is not True:
        issues.append("候选集不完整（truncated=%s）" % g.get("truncated"))
    if manifest.get("candidate_mode") != "all_cross":
        issues.append("candidate_mode=%r 非 all_cross，不能作为正式统计" % manifest.get("candidate_mode"))
    if (manifest.get("invariants") or {}).get("ok") is not True:
        issues.append("工具侧统计不变量未通过")
    n = int(manifest.get("buried_vertices", -1))
    vis = int(manifest.get("visible_vertices", 0))
    hid = int(manifest.get("hidden_vertices", 0))
    und = int(manifest.get("undetermined_vertices", 0))
    strong_n = int(manifest.get("strong_exterior_vertices", 0))
    strong_exp_n = int(manifest.get("strong_exposed_vertices", -1))
    trusted_n = int(manifest.get("trusted_strong_exterior_vertices", 0))
    if vis + hid + und != n:
        issues.append("visible(%d)+hidden(%d)+undetermined(%d) != buried(%d)" % (vis, hid, und, n))
    if not (0 <= trusted_n <= strong_exp_n <= strong_n):
        issues.append("强外露统计不单调：trusted(%d) <= strong_exposed(%d) <= strong(%d)"
                      % (trusted_n, strong_exp_n, strong_n))
    trusted_tv = manifest.get("trusted_strong_vertices") or []
    if len(trusted_tv) != trusted_n:
        issues.append("trusted_strong_vertices 行数 %d != trusted_strong_exterior_vertices %d"
                      % (len(trusted_tv), trusted_n))
    for tv in trusted_tv:
        if tv.get("vis_frac", 0) < STRONG_FRAC:
            issues.append("trusted vertex %s vis_frac<%.2f" % (tv.get("vertex"), STRONG_FRAC))
    gt = manifest.get("buried_gt") or {}
    if gt:
        lo = sorted(gt.keys(), key=float)[0]
        if int(gt[lo]) != n:
            issues.append("buried_gt[%s]=%s != rows %d" % (lo, gt[lo], n))
    sr = manifest.get("sources") or {}
    fl = manifest.get("files") or {}
    tmin = float(manifest.get("min_threshold_mm", 5.0))
    near_mm = float(manifest.get("opening_exclusion_mm") or 20.0)

    # summary：必须存在且哈希未变；再读 summary 与 CSV 重算值互证
    sp = fl.get("summary")
    if not sp:
        issues.append("manifest 缺少 summary 路径")
    elif not os.path.exists(sp):
        issues.append("找不到原始 summary，无法确认来源: %s" % sp)
    else:
        if sr.get("summary_sha16") and sha16(sp) != sr["summary_sha16"]:
            issues.append("summary 哈希变化，manifest 过期")
        elif not sr.get("summary_sha16"):
            issues.append("manifest 缺少 summary 哈希")
        else:
            try:
                s = read_json(sp)
                bw = s.get("buried_w") or {}
                vis_gt = bw.get("visibility_gt") or {}
                k = _threshold_key(vis_gt, tmin)
                c = vis_gt.get(k, {}) if k is not None else {}
                if not c:
                    issues.append("summary 缺少最小阈值 %g mm 的 visibility_gt" % tmin)
                else:
                    for label, key, got in (("total", "total", n), ("visible", "visible", vis),
                                            ("hidden", "hidden", hid),
                                            ("undetermined", "undetermined", und),
                                            ("strong", "strong", strong_n),
                                            ("strong_exposed", "strong_exposed", strong_exp_n)):
                        if int(c.get(key, -1)) != got:
                            issues.append("summary visibility_gt[%s].%s=%s 与 manifest %d 不一致"
                                          % (k, key, c.get(key), got))
                scfg = bw.get("visibility_cfg") or {}
                if scfg.get("boundary_near_mm") is not None and \
                        abs(float(scfg.get("boundary_near_mm")) - near_mm) > 1e-9:
                    issues.append("summary visibility_cfg.boundary_near_mm=%s 与 manifest %.3f 不一致"
                                  % (scfg.get("boundary_near_mm"), near_mm))
                sg = bw.get("gt") or {}
                if sg:
                    kk = sorted(sg.keys(), key=float)[0]
                    if int(sg[kk]) != n:
                        issues.append("summary buried_w.gt[%s]=%s 与 manifest rows %d 不一致" % (kk, sg[kk], n))
            except Exception as e:
                issues.append("无法读取 summary 复核: %s" % e)

    # buried CSV：必须存在且哈希未变；现场重算反查所有派生计数与可信明细
    bur = fl.get("buried_csv")
    if not bur or not os.path.exists(bur):
        issues.append("找不到 buried CSV，无法反查")
    else:
        if sr.get("buried_csv_sha16") and sha16(bur) != sr["buried_csv_sha16"]:
            issues.append("buried CSV 哈希变化，manifest 过期")
        elif not sr.get("buried_csv_sha16"):
            issues.append("manifest 缺少 buried CSV 哈希")
        with open(bur, encoding="utf-8") as f:
            rows_all = list(csv.DictReader(f))
        st = _csv_stats(rows_all, tmin, near_mm)
        if st["dup_pairs"]:
            issues.append("CSV 存在 %d 条重复 (vertex,target_shell) 行" % st["dup_pairs"])
        if st["n"] != n:
            issues.append("CSV >%gmm 行数 %d != manifest %d" % (tmin, st["n"], n))
        if st["unique_vertices"] != int(manifest.get("unique_buried_vertices", st["unique_vertices"])):
            issues.append("CSV 唯一顶点数 %d != manifest %s"
                          % (st["unique_vertices"], manifest.get("unique_buried_vertices")))
        for label, key, got in (("visible", "visible", vis), ("hidden", "hidden", hid),
                                ("undetermined", "undetermined", und), ("strong", "strong", strong_n),
                                ("strong_exposed", "strong_exposed", strong_exp_n),
                                ("trusted_strong", "trusted_n", trusted_n)):
            if st[key] != got:
                issues.append("CSV 重算 %s=%d != manifest %d" % (label, st[key], got))
        row_keys = {(str(r.get("vertex", "")).strip(), str(r.get("target_shell", "")).strip())
                    for r in st["rows"]}
        for tv in trusted_tv:
            key = (str(tv.get("vertex", "")).strip(), str(tv.get("target_shell", "")).strip())
            if key not in row_keys:
                issues.append("可信强外露顶点 %s 在 CSV 中找不到" % tv.get("vertex"))
        for r in st["trusted"]:
            key = (str(r.get("vertex", "")).strip(), str(r.get("target_shell", "")).strip())
            if not any((str(tv.get("vertex", "")).strip(), str(tv.get("target_shell", "")).strip()) == key
                       for tv in trusted_tv):
                issues.append("CSV 可信强外露顶点 %s 未列入 manifest" % r.get("vertex"))

    # 输入文件存在性与哈希：缺失与变化都算过期
    for key, hkey in (("obj", "obj_sha16"), ("si", "si_sha16")):
        p = fl.get(key)
        if p:
            if not os.path.exists(p):
                issues.append("输入 %s 文件缺失（%s）" % (key, p))
            elif not sr.get(hkey):
                issues.append("manifest 缺少输入 %s 哈希" % key)
            elif sha16(p) != sr[hkey]:
                issues.append("输入 %s 哈希变化，旧 manifest/报告已过期" % key)

    if report_text is not None:
        if not _report_metric(report_text, ("埋点", "埋入", "buried", "buried_rows", "总数"), n):
            issues.append("报告缺少带标签的现行埋点数 %d" % n)
        if not _report_metric(report_text, ("可见", "visible"), vis):
            issues.append("报告缺少带标签的现行可见数 %d" % vis)
        if not _report_metric(report_text, ("隐藏", "hidden"), hid):
            issues.append("报告缺少带标签的现行隐藏数 %d" % hid)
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
        write_json(a.out, m, indent=2)
        r = verify(m)
        print("manifest built: %s  verify=%s" % (a.out, "OK" if r["ok"] else r["issues"]))
        return 0 if r["ok"] else 1
    m = read_json(a.manifest)
    txt = None
    if a.report:
        with open(a.report, encoding="utf-8") as f:
            txt = f.read()
    r = verify(m, txt)
    print("manifest verify: %s" % ("OK" if r["ok"] else "; ".join(r["issues"])))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
