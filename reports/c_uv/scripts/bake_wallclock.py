#!/usr/bin/env python3
"""C 组烘焙墙钟实测：代表资产 × 路线，texture-baker 512px / dilation 4 实测单次烘焙耗时。

- 低模 OBJ 先经统一角点 UV 写盘器重写到 /tmp（Blender 导出的 OBJ 解析器兼容问题）；
- 高模取配对的可信 UV 源 OBJ；
- 烘焙 normal / AO / curvature，跳过 position；
- 记录总墙钟秒数、返回码、该路线缺陷面积占比（来自 results.json）。

输出 measurements/bake_wallclock.json 与 measurements/bake_wallclock.md。
"""
import csv
import json
import os
import re
import subprocess
import sys
import time

import numpy as np

ROOT = "/home/user/dev/AI-3d-model-library/upstream/bench-2026-12-19/round2/C"
WORKTREE = "/home/user/dev/AI-3d-model-library/upstream/bench-2026-12-19/round2/worktrees/C"
BAKER = "/home/user/dev/AI-3d-model-library/upstream/ref/texture-baker/target/release/texture-baker"
TMP = "/tmp/bake_wc"
MODELS = os.path.join(ROOT, "models")
MEAS = os.path.join(ROOT, "measurements")
REPS = ["U005", "U034", "U022"]
ROUTES = ["R1", "R2", "R3", "R4", "R5"]

sys.path.insert(0, WORKTREE)
from uv import uv_transfer_surface as ts  # noqa: E402


def write_uv_obj(path, V, F, UVc):
    UVc = np.where(np.isnan(UVc), 0.0, UVc)
    seen, VT, FT = {}, [], []
    for fi in range(len(UVc)):
        row = []
        for ki in range(3):
            key = tuple(np.round(UVc[fi, ki], 6))
            if key not in seen:
                seen[key] = len(VT)
                VT.append(UVc[fi, ki])
            row.append(seen[key])
        FT.append(row)
    with open(path, "w", encoding="utf-8") as fh:
        for p in V:
            fh.write("v %.6f %.6f %.6f\n" % tuple(p))
        for p in VT:
            fh.write("vt %.6f %.6f\n" % (p[0], p[1]))
        for f, row in zip(F, FT):
            fh.write("f %s\n" % " ".join("%d/%d" % (a, b + 1) for a, b in zip(f + 1, row)))


def load_pairs():
    out = {}
    with open(os.path.join(ROOT, "asset_pairs.csv"), encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out[r["uid"]] = r
    return out


def load_results():
    res = {}
    data = json.load(open(os.path.join(MEAS, "results.json"), encoding="utf-8"))
    for r in data:
        res[(r["uid"], r["route"])] = r
    return res


def main():
    os.makedirs(TMP, exist_ok=True)
    pairs = load_pairs()
    results = load_results()
    records = []

    for uid in REPS:
        src = pairs[uid]["u_obj"]
        for route in ROUTES:
            low = os.path.join(MODELS, "%s__%s.obj" % (uid, route))
            if not os.path.exists(low):
                print("MISSING", low, flush=True)
                continue
            V, F, UV = ts.read_obj_uv(low)
            rewritten = os.path.join(TMP, "%s_%s.obj" % (uid, route))
            write_uv_obj(rewritten, V, F, UV)

            cmd = [BAKER, "--lowpoly", rewritten, "--highpoly", src,
                   "--width", "512", "--height", "512", "--dilation", "4",
                   "--no-position", "--output", TMP, "--prefix", "%s_%s" % (uid, route)]
            t0 = time.time()
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                              env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"))
            wall = round(time.time() - t0, 3)
            m = re.search(r"Total time:\s*([0-9.]+)s", p.stdout + "\n" + p.stderr)
            baker_wall = float(m.group(1)) if m else None
            rec = results.get((uid, route), {})
            records.append(dict(uid=uid, route=route, wall_s=wall,
                                baker_total_s=baker_wall, rc=p.returncode,
                                defect_area_frac=rec.get("defect_area_frac"),
                                faces=int(len(F))))
            print("%s %s wall=%.2fs baker=%s rc=%s defect=%s" % (
                uid, route, wall, baker_wall, p.returncode,
                rec.get("defect_area_frac")), flush=True)

    json.dump(records, open(os.path.join(MEAS, "bake_wallclock.json"), "w"),
              ensure_ascii=False, indent=1)

    # 路线汇总中位墙钟 / 缺陷面积
    lines = ["| 路线 | 实测墙钟中位(s) | 区间(s) | 缺陷面积中位 | 样本 |",
             "|---|---|---|---|---|"]
    summary = {}
    for route in ROUTES:
        sub = [r for r in records if r["route"] == route and r["rc"] == 0]
        if not sub:
            continue
        walls = [r["wall_s"] for r in sub]
        defects = [r["defect_area_frac"] for r in sub if r["defect_area_frac"] is not None]
        summary[route] = dict(wall_median=round(float(np.median(walls)), 3),
                              wall_min=round(min(walls), 3), wall_max=round(max(walls), 3),
                              defect_median=round(float(np.median(defects)), 3) if defects else None,
                              n=len(sub))
        lines.append("| %s | %.2f | %.2f–%.2f | %s | %d |" % (
            route, summary[route]["wall_median"], summary[route]["wall_min"],
            summary[route]["wall_max"],
            ("%.3f" % summary[route]["defect_median"]) if summary[route]["defect_median"] is not None else "-",
            summary[route]["n"]))
    open(os.path.join(MEAS, "bake_wallclock.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("WROTE bake_wallclock.json / bake_wallclock.md")


if __name__ == "__main__":
    main()
