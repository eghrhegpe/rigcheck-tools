# -*- coding: utf-8 -*-
"""shell_list_audit.py — 核「壳清单」与源 OBJ 是否同源，并复核 P1/P2/P5。

    python _rigcheck/shell_list_audit.py <source.obj> --sheet <壳清单.json> [--json out.json]

它回答三件事（docs/1112 §十三/§十四）：
  1. 清单每一行的面数/顶点/UV岛/开边/非流形/宽高厚/质心是否与 OBJ 实测一致；
  2. Sxx 编号在面数并列时是否稳定（并列组 = 序号会随排序键漂移，必须用指纹引用）；
  3. 镜像配对与 P5：成对件面数差、质心镜像误差（按组汇总）。

口径与 shell_slice.py 完全同源：0.1mm 焊后连通壳；质心 = 焊后顶点算术平均。
只读，不改源文件；--json 落机器可读审计结果。
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import read_json  # noqa: E402
import rigcheck_util  # noqa: E402
from shell_slice import _norm_sheet, _col, read_obj, shell_stats, fp  # noqa: E402

rigcheck_util.ensure_utf8_stdio()

# 字段名 → 列名；tolerance 按清单的显示精度给（尺寸/质心 0.1cm，计数精确）
_FIELDS = [
    ("faces", "面数", 0),
    ("verts", "顶点", 0),
    ("uv", "UV岛", 0),
    ("be", "开边", 0),
    ("nm", "非流形边", 0),
    ("w", "宽cm", 0.06),
    ("h", "高cm", 0.06),
    ("d", "厚cm", 0.06),
    ("cx", "质心X", 0.16),
    ("cy", "质心Y", 0.16),
    ("cz", "质心Z", 0.16),
]


def uv_island_per_face(obj):
    from core import uv_peek
    faces_v, faces_vt, vt, nv, _, _ = uv_peek.parse_uv(obj["path"])
    # 与 shell_stats 同一焊接映射：从坐标重建（避免再读一遍 v/f）
    remap, qmap = {}, {}
    for i, p in enumerate(obj["verts"], 1):
        key = rigcheck_util.weld_key(*p)
        if key in qmap:
            remap[i] = qmap[key]
        else:
            qmap[key] = i
            remap[i] = i
    corner_lab, _ = uv_peek.uv_island_labels(faces_v, faces_vt, vt, nv, weld_remap=remap)
    return corner_lab


def mirror_candidates(shells):
    """成对件候选：大件面数差 ≤2%，小件允许 1–2 面（贴片件只有 20 面，2% 容不下 1 面）；
    质心镜像 ≤10mm、三向尺寸差 ≤5mm。"""
    pairs = []
    for i, a in enumerate(shells):
        for j, b in enumerate(shells):
            if j <= i:
                continue
            maxf = max(a["faces"], b["faces"])
            if abs(a["faces"] - b["faces"]) > max(2, 0.02 * maxf):
                continue
            if abs(a["cx"] - b["cx"]) * 100 > 0.5:
                continue
            if abs(a["cy"] - b["cy"]) * 100 > 1.0:
                continue
            if abs(a["cz"] + b["cz"]) * 100 > 1.0:
                continue
            if any(abs(a["whd"][k] - b["whd"][k]) > 0.5 for k in range(3)):
                continue
            pairs.append((i, j))
    return pairs


def mirror_surface_mm(va, vb):
    """把 B 按 z 镜像后，A 的每个顶点到 B 最近点的平均距离（mm）。≤5mm 才算真镜像件。"""
    import numpy as np
    A = np.asarray(va, dtype=float)
    B = np.asarray(vb, dtype=float)
    B[:, 2] = -B[:, 2]
    d = np.sqrt(((A[:, None, :] - B[None, :, :]) ** 2).sum(2)).min(1)
    return float(d.mean() * 1000), float(np.percentile(d, 95) * 1000)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    src = argv[1]
    sheet = json_out = None
    for i, a in enumerate(argv):
        if a == "--sheet" and i + 1 < len(argv):
            sheet = argv[i + 1]
        elif a == "--json" and i + 1 < len(argv):
            json_out = argv[i + 1]
    if not sheet:
        print("需要 --sheet", file=sys.stderr)
        raise SystemExit(2)

    obj = read_obj(src)
    obj["path"] = src
    rows = _norm_sheet(read_json(sheet))
    idx = _col(rows)
    shells, lab, remap = shell_stats(obj["verts"], obj["faces"])
    corner_lab = uv_island_per_face(obj)
    # 每壳 UV 岛数
    root_uv = defaultdict(set)
    for fi, roots in enumerate(corner_lab):
        if not roots:
            continue
        w = remap[int(obj["faces"][fi][0].split("/")[0])]
        root_uv[int(lab[w - 1])].add(roots[0])
    for s in shells:
        s["uv"] = len(root_uv.get(s["root"], ()))
    by_fp = {fp(s["faces"], s["cx"], s["cy"], s["cz"]): s for s in shells}

    checks = []
    for r in rows[1:]:
        sid = str(r[idx["编号"]])
        if not sid:
            continue
        key = (int(r[idx["面数"]]), round(float(r[idx["质心X"]]), 1),
               round(float(r[idx["质心Y"]]), 1), round(float(r[idx["质心Z"]]), 1))
        s = by_fp.get(key)
        if s is None:
            checks.append(dict(id=sid, missing=True, key=key))
            continue
        calc = dict(faces=s["faces"], verts=s["verts"], uv=s["uv"], be=s["be"], nm=s["nm"],
                    w=s["whd"][0], h=s["whd"][1], d=s["whd"][2],
                    cx=s["cx"] * 100, cy=s["cy"] * 100, cz=s["cz"] * 100)
        diffs = []
        for fkey, col, tol in _FIELDS:
            want = r[idx[col]]
            if want is None:
                continue
            got = calc[fkey]
            if isinstance(want, (int, float)):
                if abs(got - want) > tol:
                    diffs.append(f"{col}:{round(got, 2)}≠{want}(tol {tol})")
            elif str(got) != str(want):
                diffs.append(f"{col}:{got}≠{want}")
        checks.append(dict(id=sid, diffs=diffs, faces=s["faces"]))
    bad = [c for c in checks if c.get("missing") or c.get("diffs")]
    total = sum(s["faces"] for s in shells)

    # Sxx 并列组：仅按面数排序时，组内序号不唯一 → 必须用指纹
    tie = {f: [str(r[idx["编号"]]) for r in rows[1:] if r[idx["面数"]] == f]
           for f, n in Counter(s["faces"] for s in shells).items() if n > 1}

    # 镜像配对
    pairs = mirror_candidates(shells)
    root_sid = {}
    for r in rows[1:]:
        key = (int(r[idx["面数"]]), round(float(r[idx["质心X"]]), 1),
               round(float(r[idx["质心Y"]]), 1), round(float(r[idx["质心Z"]]), 1))
        s = by_fp.get(key)
        if s:
            root_sid[s["root"]] = str(r[idx["编号"]])
    idof = {i: root_sid[s["root"]] for i, s in enumerate(shells) if s["root"] in root_sid}
    sid2shell = {idof[i]: s for i, s in enumerate(shells) if idof.get(i)}
    auto = sorted({tuple(sorted((idof[i], idof[j]))) for i, j in pairs})
    sheet_pairs = set()
    for r in rows[1:]:
        sid, partner = str(r[idx["编号"]]), r[idx.get("镜像配对")] if "镜像配对" in idx else None
        if partner:
            sheet_pairs.add(tuple(sorted((sid, str(partner)))))
    # 清单声明的每一对，按「镜像后最近点距离」复核（质心近不代表形状是镜像）
    rv = defaultdict(list)
    for v, p in zip(remap, obj["verts"]):
        rv[int(lab[v - 1])].append(p)
    pair_checks = []
    for a, b in sorted(sheet_pairs):
        if a not in sid2shell or b not in sid2shell:
            continue
        mean_mm, p95_mm = mirror_surface_mm(rv[sid2shell[a]["root"]], rv[sid2shell[b]["root"]])
        pair_checks.append(dict(a=a, b=b, faces=[sid2shell[a]["faces"], sid2shell[b]["faces"]],
                                surface_mean_mm=round(mean_mm, 2), surface_p95_mm=round(p95_mm, 2),
                                ok=(mean_mm <= 5.0)))
    mirror = dict(auto=auto, sheet=sorted(sheet_pairs),
                  missing=sorted(set(auto) - sheet_pairs),
                  extra=sorted(sheet_pairs - set(auto)),
                  pair_checks=pair_checks)

    # 组汇总
    groups = {}
    root_group = {}
    for r in rows[1:]:
        root_group[str(r[idx["编号"]])] = str(r[idx["组"]])
    for sid, g in root_group.items():
        groups.setdefault(g, []).append(sid)
    gstat = {}
    for g, sids in groups.items():
        ss = [sid2shell[x] for x in sids if x in sid2shell]
        pov = dict(shells=len(ss), faces=sum(s["faces"] for s in ss),
                   uv=sum(s["uv"] for s in ss), be=sum(s["be"] for s in ss),
                   nm=sum(s["nm"] for s in ss))
        # P5：按清单声明的成对件算，不用几何候选（候选只作补漏提示）
        gp = [(a, b) for a, b in sheet_pairs if a in sids and b in sids]
        if gp:
            fd = max(abs(sid2shell[a]["faces"] - sid2shell[b]["faces"]) /
                     max(1, (sid2shell[a]["faces"] + sid2shell[b]["faces"]) / 2) for a, b in gp) * 100
            md = max(max(abs(sid2shell[a]["cx"] - sid2shell[b]["cx"]),
                         abs(sid2shell[a]["cy"] - sid2shell[b]["cy"]),
                         abs(sid2shell[a]["cz"] + sid2shell[b]["cz"])) * 1000 for a, b in gp)
            pov.update(p5_face_diff_pct=round(fd, 2), p5_mirror_mm=round(md, 2), p5_pairs=gp)
        gstat[g] = pov

    result = dict(source=src, sheet=sheet, tool="shell_list_audit",
                  shells=len(shells), faces=total,
                  p1=dict(sum_faces=total, sheet_total=sum(int(r[idx["面数"]]) for r in rows[1:] if r[idx["编号"]]),
                          ok=(total == sum(int(r[idx["面数"]]) for r in rows[1:] if r[idx["编号"]]))),
                  checks=checks, bad=bad, ties=tie, mirror=mirror, groups=gstat)
    print(f"壳 {len(shells)} / 面 {total}；清单逐行不符 {len(bad)} 行")
    for b in bad[:10]:
        print("  ", b)
    print(f"面数并列组 {len(tie)} 组（序号不稳，须按指纹引用）：")
    for f, ids in sorted(tie.items(), reverse=True):
        print(f"   {f} 面 × {len(ids)}：{','.join(ids)}")
    print("镜像配对：候选 %d 对，清单 %d 对；候选缺 %s；候选多 %s" %
          (len(auto), len(sheet_pairs), mirror["missing"], mirror["extra"]))
    badpairs = [p for p in mirror["pair_checks"] if not p["ok"]]
    for p in mirror["pair_checks"]:
        mark = "✓" if p["ok"] else "✗ 非镜像"
        print(f"   {p['a']}↔{p['b']} 面{p['faces'][0]}/{p['faces'][1]} 面距 {p['surface_mean_mm']}mm {mark}")
    if badpairs:
        print(f"   × {len(badpairs)} 对声明为镜像但面距 >5mm：{[(p['a'], p['b']) for p in badpairs]}")
    for g, s in gstat.items():
        print(f"  {g:6s} 壳{s['shells']:2d} 面{s['faces']:5d} 岛{s['uv']:3d}"
              + (f"  P5面差{s['p5_face_diff_pct']}% 镜像{s['p5_mirror_mm']}mm" if "p5_pairs" in s else ""))
    if json_out:
        rigcheck_util.write_json(json_out, result)
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
