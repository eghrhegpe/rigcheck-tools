#!/usr/bin/env python3
"""C 组资产配对：可信 UV 网格 Uxxx ↔ 高模智能网格 Sxxx。

配对依据（逐级写进 CSV）：
  1. char + outfit 完全一致；
  2. 源文件描述符（文件名主干）一致；
  3. 几何核验：包围盒对角、顶点 / 面数、双向最近表面距离（KDTree 采样点）。

注意：Uxxx 来自「贴图生成」阶段，Sxxx 来自「智能网格」阶段；两者可能是同一 Tripo
源的不同导出版本。几何核验只做最近点距离对照，不做 Procrustes 配准；版本差异在
match_note 如实记录。
"""
import csv
import json
import os
import sys

import numpy as np

from _bench_paths import BENCH_DIR, C_ROOT, FULL_TMP, portable  # noqa: E402  路径配置去硬编码（2026-12-20）

ROOT = str(BENCH_DIR)
FULL = os.path.join(ROOT, "full")
OUT_CSV = os.path.join(C_ROOT, "asset_pairs.csv")
OUT_JSON = os.path.join(C_ROOT, "asset_pairs_geometry.json")

# 人工选定的可信 UV 样本（贴图生成 30 个内），覆盖不同角色 / 服装复杂度。
SELECTION = [
    "U005",  # 丛雨 私服（和服3）
    "U022",  # 茉子 忍者服
    "U034",  # 芳乃 制服
    "U041",  # 芳乃 寝衣装
    "U052",  # 芳乃 私服（FBX 源）
    "U105",  # 小春 甜品店服 全身（GLB 源）
    "U120",  # 春琉 休闲裙 v2（FBX 源）
    "U121",  # 春琉 休闲裙 v4（FBX 源）
    "U153",  # 莲 常服 水手服
    "U158",  # 莲 睡衣（FBX 源）
    "U171",  # 百可花 和服
]


def load_geom(path):
    V, F = [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("v "):
            V.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("f "):
            vs = [int(t.split("/")[0]) - 1 for t in line.split()[1:]]
            for k in range(1, len(vs) - 1):
                F.append([vs[0], vs[k], vs[k + 1]])
    return np.array(V, float), F


def sample_surface(V, F, n=12000, seed=7):
    """在三角面上按面积比例采样 n 个重心点（均匀采样，不做面积加权也可接受）。"""
    if not F:
        return V[:0]
    rng = np.random.default_rng(seed)
    F = np.asarray(F)
    pts = V[F]
    areas = 0.5 * np.linalg.norm(
        np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0]), axis=1)
    areas = np.maximum(areas, 1e-18)
    probs = areas / areas.sum()
    idx = rng.choice(len(F), size=n, p=probs)
    a = rng.random((n, 3))
    a = a / a.sum(axis=1, keepdims=True)
    return (a[:, None, :] * pts[idx]).sum(axis=1)


def nearest_stats(src_pts, tgt_pts):
    """src 点到 tgt 采样点的最近距离统计（scipy KDTree）。"""
    from scipy.spatial import cKDTree
    tree = cKDTree(tgt_pts)
    d, _ = tree.query(src_pts, k=1, workers=1)
    return dict(
        mean=round(float(d.mean()), 5),
        median=round(float(np.median(d)), 5),
        p95=round(float(np.percentile(d, 95)), 5),
        max=round(float(d.max()), 5),
    )


def resolve_u_path(rec):
    p = rec["obj"]
    if os.path.exists(p):
        return p, "源 OBJ 直读"
    alt = os.path.join(FULL_TMP, "uv_objs", rec["uid"] + ".obj")
    if os.path.exists(alt):
        return alt, "转换体 OBJ（%s）" % os.path.join(FULL_TMP, "uv_objs")
    return None, "缺失"


def main():
    uv_objs = {x["uid"]: x for x in json.load(open(os.path.join(FULL, "uv_objs.json")))}
    assets = json.load(open(os.path.join(FULL, "full_assets.json")))

    by_co = {}
    for a in assets:
        by_co.setdefault((a["char"], a["outfit"]), []).append(a)

    rows, geom = [], []
    for uid in SELECTION:
        rec = uv_objs[uid]
        u_path, u_kind = resolve_u_path(rec)
        cands = by_co.get((rec["char"], rec["outfit"]), [])
        if not cands:
            rows.append(dict(uid=uid, char=rec["char"], outfit=rec["outfit"],
                             u_obj=u_path or "", s_asset="", s_obj="",
                             basis="无同 char/outfit 的 Sxxx", match_note="未配对"))
            continue
        # 文件名主干最接近者优先：取文件名包含同一描述符的候选；否则首件。
        stem_u = os.path.splitext(os.path.basename(rec["file"]))[0]
        def score(a):
            stem_s = os.path.splitext(os.path.basename(a["file"]))[0]
            return -len(set(stem_u) & set(stem_s))
        cands = sorted(cands, key=score)
        s = cands[0]
        s_path = os.path.join(FULL_TMP, "assets", s["asset"] + "_welded.obj")

        v_u, f_u = load_geom(u_path)
        v_s, f_s = load_geom(s_path)
        diag_u = float(np.linalg.norm(np.ptp(v_u, axis=0))) if len(v_u) else 0.0
        diag_s = float(np.linalg.norm(np.ptp(v_s, axis=0))) if len(v_s) else 0.0

        sample_u = sample_surface(v_u, f_u)
        sample_s = sample_surface(v_s, f_s)
        u2s = nearest_stats(v_u, sample_s)
        s2u = nearest_stats(v_s, sample_u)
        rms_diag = u2s["median"] / max(diag_s, 1e-12)

        if rms_diag < 0.01:
            verdict = "near-identical"
        elif rms_diag < 0.03:
            verdict = "close"
        else:
            verdict = "diverged"

        note = ("同 char/outfit；源文件 %s ↔ %s；版本号 U=%s S=%s；几何中位最近距 %.4f（占对角 %.2f%%）"
                % (os.path.basename(rec["file"]), os.path.basename(s["file"]),
                   rec.get("version", "?"), s["version"], u2s["median"], rms_diag * 100))
        rows.append(dict(
            uid=uid, char=rec["char"], outfit=rec["outfit"],
            u_obj=portable(u_path), u_source_kind=u_kind,   # 仓内路径写相对（换机可用），仓外保留绝对
            s_asset=s["asset"], s_obj=s_path, s_version=s["version"],
            u_verts=len(v_u), u_faces=len(f_u), s_verts=len(v_s), s_faces=len(f_s),
            diag_u=round(diag_u, 4), diag_s=round(diag_s, 4),
            geo_verdict=verdict, geo_u2s=json.dumps(u2s), geo_s2u=json.dumps(s2u),
            basis="char+outfit 一致，文件名主干相近，双向最近表面距离核验",
            match_note=note,
        ))
        geom.append(rows[-1])

    fields = list(rows[0].keys())
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    json.dump(geom, open(OUT_JSON, "w"), ensure_ascii=False, indent=1)
    for r in rows:
        print(r["uid"], r.get("s_asset"), r.get("geo_verdict"), r["match_note"])
    print("WROTE", OUT_CSV)


if __name__ == "__main__":
    main()
