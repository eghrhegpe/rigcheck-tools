#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clearance_screen.py — 壳×方向 clearance 试件统一筛选驱动器（只读基线，写试件到 outdir）

## 为什么有这一件

2026-12-16 批 A/B 之前有三个各写各的一次性驱动：
  · `screen.py`（批 A：壳表 `[3,2,8,17,46]` 写死，用正则解析 si_split 的中文 stdout）；
  · `true_depth_trials.py`（批 B：9 个试件名写死，只查基线 892 对）；
  · `eval_true_depth_p2.py`（更简版，只跑 2 个试件）。
三者干的是同一件事：**对（壳, 方向, 位移量）生成试件 → 复测 → 记一行**。
本工具把这条回路收成一处：

  1. 调 `clearance_apply.py` 生成试件（读它 `--json` 的机器账，不解析 stdout 文案）；
  2. 位移向量账（moved / 幅度分位 / dx·dy·dz 范围 / 平均单位方向 / 与最近伙伴法线点积）
     —— 2026-12-16 `--mode cluster` 掉进 translate 默认轴 (0,0,1) 的 bug 靠它能当场看见；
  3. 全量重跑 `self_intersect` 重新分类（同件/跨件、旧口径过线对、**新增对/消失对**），
     不再只查基线固定 face 对（#3 c2n 新增的 21 对就是固定名单漏掉的）；
  4. 真深度复测（复用 `selfint_true_depth`）：绕数口径 >阈值 对/最深；
  5. 一行写进 `screen.csv` + `screen.json`，并在 stdout 打一张可读速查表。

## 用法

    python _rigcheck/clearance_screen.py <base.obj> --outdir OUT --shells 15,14 \
        --dirs away:2,radial:2,radial:-1.5 [--from-part 0] [--line-mm 5] [--thresholds 5,13]

cluster 模式（单簇试件，需 si_cluster 产出的 cluster_evidence.json）：

    python _rigcheck/clearance_screen.py <base.obj> --outdir OUT --shells 15 \
        --cid P0-15#0 --evidence cluster_evidence.json --dirs normal:2,normal:-1.5 \
        [--rings 3] [--seeds rep+bbox] [--bbox-margin-mm 3]

其它选项：`--samples full`（真深度补面心/边中点，默认 vertices）、`--skip-true-depth`
（只算旧口径，更快）、`--max-mm 15`（透传给 clearance_apply 的硬上限）、`--drop-trials`
（测完删试件 OBJ，默认保留）。

退出码：跑通 0；参数错/基线缺失/clearance_apply 拒答 2。不表 pass/fail。
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
_PARTS = _HERE / "part"
if str(_PARTS) not in sys.path:
    sys.path.insert(0, str(_PARTS))

import numpy as np

from core import si_geom

TOOL = "clearance_screen"
REV = 1
DEFAULT_LINE_MM = 5.0


DISK_CACHE_SCHEMA = 1


def _cache_fingerprint(base, line_mm, thresholds, samples, candidate_mode, si_sha16, td_rev):
    """缓存指纹：内容哈希 + 工具版本 + 影响结果的配置；任一变化旧缓存即失效。"""
    return dict(schema=DISK_CACHE_SCHEMA, base_sha16=_sha16(base),
                si_sha16=si_sha16, true_depth_rev=td_rev,
                line_mm=float(line_mm), thresholds=[float(t) for t in thresholds],
                samples=str(samples), candidate_mode=str(candidate_mode))


def _cache_encode(entries):
    out = []
    for k, v in entries.items():
        key = [k[0]] + list(k[1:])
        out.append([key, [float(v[0]), float(v[1]), bool(v[2]), bool(v[3])]])
    return out


def _cache_decode(raw):
    entries = {}
    if not isinstance(raw, list):
        raise ValueError("entries 不是列表")
    for item in raw:
        key, val = item
        if key[0] == "v":
            k = ("v", int(key[1]), int(key[2]))
        elif key[0] == "p":
            k = ("p", int(key[1]), float(key[2]), float(key[3]), float(key[4]))
        else:
            raise ValueError("未知 key 类型")
        entries[k] = (float(val[0]), float(val[1]), bool(val[2]), bool(val[3]))
    return entries


def load_disk_cache(path, fingerprint):
    """读磁盘缓存 → (entries, status)。status: miss / hit / invalid:<原因>。损坏或指纹不符都当 miss 重算。"""
    if not os.path.exists(path):
        return {}, "miss"
    try:
        with open(path, encoding="utf-8") as f:
            blob = json.load(f)
        if blob.get("fingerprint") != fingerprint:
            return {}, "invalid:fingerprint_mismatch"
        return _cache_decode(blob.get("entries")), "hit"
    except Exception as exc:  # 损坏缓存不阻塞，重算
        return {}, "invalid:%s" % type(exc).__name__


def save_disk_cache(path, fingerprint, entries):
    """原子写缓存：先写临时文件再替换，避免半成品文件被下次读进。"""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"fingerprint": fingerprint, "entries": _cache_encode(entries)}, f)
    os.replace(tmp, path)


def parse_kv_argv(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, kv


def _sha16(path):
    try:
        from rigcheck_util import sha256_of
        return sha256_of(path, short=16)
    except ImportError:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()[:16]


def parse_dirs(spec):
    """'away:2,radial:-1.5' → [('away', 2.0), ('radial', -1.5)]。

    支持 `translate:0,0,1:2`（固定轴）→ 返回 ('translate', 2.0, '0,0,1') 三元组。
    """
    raw = str(spec).strip()
    if ";" in raw or ("translate:" in raw and "," in raw and raw.count(":") >= 2 and "，" not in raw
                      and raw.startswith("translate:")):
        toks = raw.split(";") if ";" in raw else [raw]
    else:
        toks = raw.replace("，", ",").split(",")
    out = []
    for tok in [t.strip() for t in toks if t.strip()]:
        parts = tok.split(":")
        if len(parts) == 2:
            out.append((parts[0], float(parts[1])))
        elif len(parts) == 3 and parts[0] == "translate":
            out.append(("translate", float(parts[2]), parts[1]))
        else:
            raise ValueError("方向写法只认 mode:mm（radial:2 / away:2 / normal:2）或 translate:ax,ay,az:mm")
    return out


def _shell_tris(tris, tri_part, part):
    return tris[tri_part == part]


def _nearest_normal_dots(V0, Vt, tris, tri_part, shell):
    """位移方向与最近伙伴三角外法线的点积（p10/p50/min），用于发现「方向接错」。"""
    diff = Vt - V0
    mag = np.linalg.norm(diff, axis=1)
    moved = np.where(mag > 1e-9)[0]
    partner = tris[tri_part != shell]
    if len(moved) == 0 or len(partner) == 0:
        return None
    pts = V0[moved]
    A = V0[partner[:, 0]]
    B = V0[partner[:, 1]]
    C = V0[partner[:, 2]]
    dots = []
    for s in range(0, len(pts), 24):
        pc = pts[s:s + 24]
        cp = si_geom.closest_on_tris(pc, A, B, C)
        d2 = ((pc[:, None, :] - cp) ** 2).sum(-1)
        j = np.argmin(d2, axis=1)
        n = np.cross(B - A, C - A)
        nl = np.linalg.norm(n, axis=1)
        n = n / np.maximum(nl, 1e-30)[:, None]
        u = diff[moved[s:s + 24]] / np.maximum(mag[moved[s:s + 24]], 1e-30)[:, None]
        dots.extend(((u * n[j]).sum(1)).tolist())
    d = np.asarray(dots)
    return dict(min=round(float(d.min()), 3), p10=round(float(np.percentile(d, 10)), 3),
                p50=round(float(np.median(d)), 3), max=round(float(d.max()), 3),
                n_negative=int((d < 0).sum()))


def displacement_ledger(V0, Vt):
    """试件相对基线的位移向量账。"""
    diff = Vt - V0
    mag = np.linalg.norm(diff, axis=1) * 1000.0
    moved = np.where(mag > 1e-6)[0]
    if len(moved) == 0:
        return dict(moved=0, mag_mm=dict(min=0.0, p50=0.0, max=0.0),
                    dx_mm=[0.0, 0.0], dy_mm=[0.0, 0.0], dz_mm=[0.0, 0.0],
                    unit_dir_mean=[0.0, 0.0, 0.0])
    dm = diff[moved] * 1000.0
    u = diff[moved] / np.maximum(np.linalg.norm(diff[moved], axis=1, keepdims=True), 1e-30)
    return dict(
        moved=int(len(moved)),
        mag_mm=dict(min=round(float(mag[moved].min()), 3),
                    p50=round(float(np.median(mag[moved])), 3),
                    max=round(float(mag[moved].max()), 3)),
        dx_mm=[round(float(dm[:, 0].min()), 3), round(float(dm[:, 0].max()), 3)],
        dy_mm=[round(float(dm[:, 1].min()), 3), round(float(dm[:, 1].max()), 3)],
        dz_mm=[round(float(dm[:, 2].min()), 3), round(float(dm[:, 2].max()), 3)],
        unit_dir_mean=[round(float(u[:, k].mean()), 3) for k in range(3)],
    )


def _pair_key_table(si, tri_part, line_mm):
    """si 证据 → (all_pairs:set, gt_pairs:set, cross, same, line_same, line_cross)。"""
    diag_mm = float(si.get("diag", 0.0)) * 1000.0
    all_p, gt_p = set(), set()
    cross = same = line_same = line_cross = 0
    for e in si.get("evidence") or []:
        if e.get("face_b") is None or e.get("depth_rel") is None:
            continue
        fa, fb = int(e["face_a"]), int(e["face_b"])
        key = (fa, fb) if fa < fb else (fb, fa)
        pa, pb = int(tri_part[fa]), int(tri_part[fb])
        all_p.add(key)
        if pa != pb:
            cross += 1
        else:
            same += 1
        if float(e["depth_rel"]) * diag_mm > line_mm:
            gt_p.add(key)
            if pa != pb:
                line_cross += 1
            else:
                line_same += 1
    return all_p, gt_p, dict(pairs_all=len(all_p), cross=cross, same=same,
                             gt_line_cross=line_cross, gt_line_same=line_same)


def _run_clearance_apply(base, dst, args_list, json_path):
    cmd = [sys.executable, str(_HERE / "clearance_apply.py"), str(base), str(dst)] + args_list + ["--json", str(json_path)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        return None, (p.stdout or "") + (p.stderr or "")
    try:
        with open(json_path, encoding="utf-8") as f:
            return json.load(f), ""
    except Exception as e:  # noqa: BLE001
        return None, "clearance_apply JSON 读不出：%s" % e


def screen(base, outdir, shells, dirs, *, from_part=0, line_mm=DEFAULT_LINE_MM,
           thresholds=(5.0, 13.0), samples="vertices", cid=None, evidence=None,
           cluster_dir="normal", rings=3, seeds="rep+bbox", bbox_margin_mm=3,
           max_mm=None, skip_true_depth=False, drop_trials=False, progress=None,
           candidate_mode="all_cross", si_json=None, reuse_cache=True):
    """对每个（壳, 方向）生成试件并写一行结果。返回 dict(base, rows)。"""
    import self_intersect as SI
    import part_peek
    import selfint_true_depth as TD

    base = os.path.abspath(str(base))
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    trials_dir = out / "trials"
    trials_dir.mkdir(parents=True, exist_ok=True)

    V0, faces0, tris0, _ = si_geom.load_obj_tris(base)
    pk = part_peek.analyze(base, vertex_maps=True, with_bowtie=False)
    vc = np.asarray(pk["vertex_comp"], dtype=np.int64)
    tri_part0 = si_geom.tri_part_ids(tris0, vc, n_verts=len(V0))
    n_parts = len(pk["parts"])

    if si_json:
        with open(si_json, encoding="utf-8") as f:
            si_base = json.load(f)
    else:
        si_base = SI.check_file(base, max_candidates=None, max_report=10 ** 9)
    all0, gt0, bcounts = _pair_key_table(si_base, tri_part0, line_mm)
    diag_mm = float(si_base.get("diag", 0.0)) * 1000.0
    base_true = None
    base_cache = {}
    cache_stats = {"hits": 0, "misses": 0}
    si_sha = _sha16(si_json) if si_json and os.path.exists(si_json) else None
    fingerprint = _cache_fingerprint(base, line_mm, thresholds, samples, candidate_mode, si_sha, TD.REV)
    cache_path = out / "true_depth_cache.json"
    disk_status = "disabled"
    if not skip_true_depth and reuse_cache:
        loaded, disk_status = load_disk_cache(cache_path, fingerprint)
        if loaded:
            base_cache.update(loaded)
            cache_stats["disk_loaded"] = len(loaded)
    if not skip_true_depth:
        bpairs, _cmeta = TD.collect_candidates(si_base, tri_part0, line_mm, False, candidate_mode)
        if bpairs:
            rows_b, vrows_b = TD.measure_pairs(V0, tris0, tri_part0, bpairs, samples=samples,
                                               cache_out=base_cache)
        else:
            rows_b, vrows_b = [], []
        base_true = dict(
            gt={("%g" % t): int(sum(1 for r in rows_b if r["true_depth_w_mm"] > t)) for t in thresholds},
            max_mm=round(max([r["true_depth_w_mm"] for r in rows_b], default=0.0), 3),
            buried_gt=TD.buried_vertices(vrows_b, thresholds, "inside_w")["gt"],
        )

    rows = []
    idx = 0
    for shell in shells:
        shell = int(shell)
        if shell < 0 or shell >= n_parts:
            raise ValueError("壳号 %d 越界（该模共 %d 件）" % (shell, n_parts))
        for dspec in dirs:
            idx += 1
            mode = dspec[0]
            mm = dspec[1]
            axis = dspec[2] if len(dspec) > 2 else None
            tag = "s%d_%s_%+g" % (shell, mode if axis is None else "translate_" + axis.replace(",", "_"), mm)
            dst = trials_dir / ("trial_%s.obj" % tag)
            jpath = trials_dir / ("trial_%s.json" % tag)
            ca_args = ["--part", str(shell), "--mm", "%g" % mm, "--unit-scale", "0.001"]
            if axis is not None:
                ca_args += ["--mode", "translate", "--axis", axis]
            else:
                ca_args += ["--mode", mode]
            if mode == "away":
                ca_args += ["--from-part", str(int(from_part))]
            if mode in ("cluster", "normal", "nearest"):
                if not cid or not evidence:
                    raise ValueError("cluster/normal/nearest 方向需要 --cid 与 --evidence")
                if mode in ("normal", "nearest"):
                    ca_args = ["--part", str(shell), "--mm", "%g" % mm, "--unit-scale", "0.001",
                               "--mode", "cluster", "--cid", cid, "--evidence", str(evidence),
                               "--dir", mode, "--rings", str(int(rings)), "--seeds", str(seeds),
                               "--bbox-margin-mm", str(bbox_margin_mm)]
                else:
                    ca_args += ["--cid", cid, "--evidence", str(evidence), "--dir", str(cluster_dir),
                                "--rings", str(int(rings)), "--seeds", str(seeds),
                                "--bbox-margin-mm", str(bbox_margin_mm)]
            if max_mm is not None:
                ca_args += ["--max-mm", str(max_mm)]
            if dst.exists():
                dst.unlink()
            ca_sum, err = _run_clearance_apply(base, dst, ca_args, jpath)
            row = dict(idx=idx, shell=shell, mode=mode if axis is None else "translate:" + axis,
                       mm=mm, trial=str(dst), ok=True, error="")
            if ca_sum is None:
                row.update(ok=False, error=err.strip()[-300:])
                rows.append(row)
                if progress:
                    progress(row)
                continue
            row["verts_moved_apply"] = ca_sum.get("verts_moved")
            Vt, faces1, tris1, _ = si_geom.load_obj_tris(dst)
            # 拓扑不变硬断言（displacement only）
            topo_ok = (len(Vt) == len(V0) and len(tris1) == len(tris0)
                       and faces1 == faces0)
            row["topology_equal"] = bool(topo_ok)
            led = displacement_ledger(V0, Vt)
            row["moved"] = led["moved"]
            row["mag_p50_mm"] = led["mag_mm"]["p50"]
            row["mag_max_mm"] = led["mag_mm"]["max"]
            row["dx_mm"] = led["dx_mm"]
            row["dy_mm"] = led["dy_mm"]
            row["dz_mm"] = led["dz_mm"]
            row["unit_dir_mean"] = led["unit_dir_mean"]
            row["dot_normal"] = _nearest_normal_dots(V0, Vt, tris0, tri_part0, shell)

            si_t = SI.check_file(str(dst), max_candidates=None, max_report=10 ** 9)
            all_t, gt_t, tcounts = _pair_key_table(si_t, tri_part0, line_mm)
            row.update(
                pairs_all=tcounts["pairs_all"], same=tcounts["same"], cross=tcounts["cross"],
                gt_line_same=tcounts["gt_line_same"], gt_line_cross=tcounts["gt_line_cross"],
                new_pairs=len(gt_t - gt0), resolved_pairs=len(gt0 - gt_t),
                pairs_delta=tcounts["pairs_all"] - bcounts["pairs_all"],
                cross_delta=tcounts["cross"] - bcounts["cross"],
                gt_line_cross_delta=tcounts["gt_line_cross"] - bcounts["gt_line_cross"],
            )
            if not skip_true_depth:
                tpairs, _tcmeta = TD.collect_candidates(si_t, tri_part0, line_mm, False, candidate_mode)
                if tpairs:
                    moved_ids = np.where(np.linalg.norm(Vt - V0, axis=1) > 1e-9)[0]
                    trows, tvrows = TD.measure_pairs(
                        Vt, tris1, tri_part0, tpairs, samples=samples,
                        warm_cache=base_cache if reuse_cache else None,
                        stale_verts=moved_ids if reuse_cache else None,
                        stale_targets={shell} if reuse_cache else None,
                        cache_stats=cache_stats)
                else:
                    trows, tvrows = [], []
                row["true_gt"] = {("%g" % t): int(sum(1 for r in trows if r["true_depth_w_mm"] > t)) for t in thresholds}
                row["true_max_mm"] = round(max([r["true_depth_w_mm"] for r in trows], default=0.0), 3)
                row["true_delta_max_mm"] = round(row["true_max_mm"] - base_true["max_mm"], 3)
                bgt = TD.buried_vertices(tvrows, thresholds, "inside_w")["gt"]
                row["buried_gt"] = bgt
                row["buried_delta_gt"] = {k: int(bgt[k]) - int(base_true["buried_gt"][k]) for k in bgt}
            rows.append(row)
            if drop_trials:
                try:
                    dst.unlink()
                except OSError as exc:
                    row["drop_error"] = str(exc)
            if progress:
                progress(row)

    result = dict(tool=TOOL, rev=REV, base_path=base, src_sha16=_sha16(base), outdir=str(out),
                  line_mm=line_mm, thresholds=list(thresholds), samples=samples,
                  candidate_mode=candidate_mode,
                  cache=dict(reuse=bool(reuse_cache), key="(vertex_idx,target_shell)",
                             invalidation="stale_verts(norm move>1e-9)+stale_targets={shell}",
                             base_sha16=_sha16(base), true_depth_rev=TD.REV,
                             hits=int(cache_stats["hits"]), misses=int(cache_stats["misses"]),
                             disk_status=disk_status, disk_loaded=int(cache_stats.get("disk_loaded", 0)),
                             fingerprint=fingerprint),
                  base_stats=dict(pairs_all=bcounts["pairs_all"], same=bcounts["same"],
                                  cross=bcounts["cross"],
                                  gt_line_cross=bcounts["gt_line_cross"],
                                  gt_line_same=bcounts["gt_line_same"],
                                  diag_mm=round(diag_mm, 2), true=base_true))
    result["rows"] = rows
    # 落盘
    if rows:
        flat_cols = ["idx", "shell", "mode", "mm", "ok", "error", "verts_moved_apply", "topology_equal",
                     "moved", "mag_p50_mm", "mag_max_mm", "unit_dir_mean", "dot_normal",
                     "pairs_all", "same", "cross", "gt_line_cross", "gt_line_same",
                     "pairs_delta", "cross_delta", "gt_line_cross_delta",
                     "new_pairs", "resolved_pairs", "true_gt", "true_max_mm", "true_delta_max_mm"]
        with open(out / "screen.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=flat_cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)
    if not skip_true_depth and reuse_cache:
        try:
            save_disk_cache(str(cache_path), fingerprint, base_cache)
        except OSError as exc:
            result["cache"]["disk_save_error"] = str(exc)
    with open(out / "screen.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    pos, kv = parse_kv_argv(argv)
    if not pos or "outdir" not in kv or "shells" not in kv or "dirs" not in kv:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/clearance_screen.py <base.obj> --outdir OUT --shells 15,14 "
              "--dirs away:2,radial:-1.5 [--cid P0-15#0 --evidence ev.json]")
        return 2
    base = pos[0]
    if not os.path.isfile(base):
        print("clearance_screen: 找不到 %s" % base)
        return 2
    try:
        shells = [int(x) for x in str(kv["shells"]).replace("，", ",").split(",") if x.strip()]
        dirs = parse_dirs(kv["dirs"])
    except ValueError as e:
        print("clearance_screen: %s" % e)
        return 2
    thr = [float(x) for x in kv.get("thresholds", "5,13").replace("，", ",").split(",") if x.strip()]
    r = screen(base, kv["outdir"], shells, dirs,
               from_part=int(kv.get("from_part", 0)),
               line_mm=float(kv.get("line_mm", DEFAULT_LINE_MM)),
               thresholds=thr,
               samples=kv.get("samples", "vertices"),
               cid=kv.get("cid"), evidence=kv.get("evidence"),
               cluster_dir=kv.get("cluster_dir", "normal"),
               rings=int(kv.get("rings", 3)), seeds=kv.get("seeds", "rep+bbox"),
               bbox_margin_mm=float(kv.get("bbox_margin_mm", 3)),
               max_mm=float(kv["max_mm"]) if kv.get("max_mm") else None,
               skip_true_depth="skip_true_depth" in kv, drop_trials="drop_trials" in kv,
               candidate_mode=kv.get("candidates", "all_cross"),
               si_json=kv.get("si_json"), reuse_cache="no_cache" not in kv)
    b = r["base_stats"]
    print("SCREEN %s：基线 同件 %d / 跨件 %d（>%.1f mm 跨件 %d，真深度 %s）"
          % (os.path.basename(base), b["same"], b["cross"], r["line_mm"], b["gt_line_cross"],
             (b["true"] or {}).get("gt")))
    for x in r["rows"]:
        if not x.get("ok"):
            print("  ✗ 壳%-3d %-16s mm=%+g：%s" % (x["shell"], x["mode"], x["mm"], x["error"]))
            continue
        dn = x.get("dot_normal") or {}
        print("  壳%-3d %-16s mm=%+g | 动 %3d 最大%.2f | 跨件 %d(%+d) 过线跨件 %d(%+d) 新增%d 消失%d | 真%s 埋点(去重)%s max %.2f(%+.2f) | 法线点积 p50 %s"
              % (x["shell"], x["mode"], x["mm"], x["moved"], x["mag_max_mm"],
                 x["cross"], x["cross_delta"], x["gt_line_cross"], x["gt_line_cross_delta"],
                 x["new_pairs"], x["resolved_pairs"], x.get("true_gt"), x.get("buried_gt"),
                 x.get("true_max_mm", 0.0),
                 x.get("true_delta_max_mm", 0.0), dn.get("p50")))
    print("  → %s" % (Path(kv["outdir"]) / "screen.csv"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())