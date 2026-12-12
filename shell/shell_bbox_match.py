"""输入壳 ↔ 输出壳的 bbox/质心匹配：Tripo 贴错壳的快速判据。

用法：
    python3 shell_bbox_match.py input.obj output.obj [--json]
只读 OBJ 的 v/f，按 3D 顶点连通分壳；输出每对匹配的质心距离、bbox IoU、
面数比，以及未匹配/歧义壳。用于 W0：先判“Tripo 是否把 A 壳贴到 B 壳上”，
再谈先验强弱。
"""
from __future__ import annotations

import argparse
import json
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def load_obj(path):
    vs, fs = [], []
    with open(path, errors="ignore", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("v "):
                vs.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("f "):
                idx = [int(t.split("/")[0]) - 1 for t in line.split()[1:]]
                for k in range(1, len(idx) - 1):
                    fs.append([idx[0], idx[k], idx[k + 1]])
    return np.asarray(vs, dtype=np.float64), np.asarray(fs, dtype=np.int64)


def shells(V, F):
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # round4 量化后再连通，避免 Tripo 导出重复顶点把每个面算成一壳
    keys = [tuple(np.round(V[i], 4).tolist()) for i in range(len(V))]
    for tri in F:
        union(keys[int(tri[0])], keys[int(tri[1])])
        union(keys[int(tri[1])], keys[int(tri[2])])
    roots = [find(keys[int(t[0])]) for t in F]
    uniq = {r for r in roots}
    ids = {r: i for i, r in enumerate(uniq)}
    sid = np.asarray([ids[r] for r in roots], dtype=np.int64)
    out = []
    for s in range(len(ids)):
        tris = F[sid == s]
        pts = V[tris.reshape(-1)]
        out.append({
            "shell": s,
            "faces": int(len(tris)),
            "verts": int(len(np.unique(tris))),
            "bbox_min": pts.min(0).round(4).tolist(),
            "bbox_max": pts.max(0).round(4).tolist(),
            "centroid": pts.mean(0).round(4).tolist(),
        })
    return out


def bbox_iou(a, b):
    lo = np.maximum(a["bbox_min"], b["bbox_min"])
    hi = np.minimum(a["bbox_max"], b["bbox_max"])
    inter = np.prod(np.maximum(0.0, hi - lo))
    va = np.prod(np.asarray(a["bbox_max"]) - np.asarray(a["bbox_min"]))
    vb = np.prod(np.asarray(b["bbox_max"]) - np.asarray(b["bbox_min"]))
    return float(inter / (va + vb - inter)) if (va + vb - inter) > 0 else 0.0


def match(src, dst):
    pairs = []
    for i, a in enumerate(src):
        for j, b in enumerate(dst):
            da = np.asarray(a["centroid"])
            db = np.asarray(b["centroid"])
            dist = float(np.linalg.norm(da - db))
            diag = max(np.linalg.norm(np.asarray(a["bbox_max"]) - np.asarray(a["bbox_min"])), 1e-9)
            iou = bbox_iou(a, b)
            frac = min(a["faces"], b["faces"]) / max(a["faces"], b["faces"], 1)
            # 质心距离归一化 + bbox IoU + 面数比；距离权重最高
            score = dist / diag + (1.0 - iou) * 0.5 + (1.0 - frac) * 0.2
            pairs.append((score, i, j, dist, iou, frac))
    pairs.sort(key=lambda x: x[0])
    used_s, used_d, out = set(), set(), []
    for score, i, j, dist, iou, frac in pairs:
        if i in used_s or j in used_d:
            continue
        used_s.add(i); used_d.add(j)
        out.append({
            "src": src[i]["shell"], "dst": dst[j]["shell"],
            "score": round(float(score), 4),
            "centroid_dist": round(float(dist), 4),
            "bbox_iou": round(float(iou), 4),
            "face_ratio": round(float(frac), 4),
            "src_faces": src[i]["faces"], "dst_faces": dst[j]["faces"],
        })
    unmatched_src = [src[i]["shell"] for i in range(len(src)) if i not in used_s]
    unmatched_dst = [dst[j]["shell"] for j in range(len(dst)) if j not in used_d]
    return out, unmatched_src, unmatched_dst


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    vs, fs = load_obj(args.src)
    vd, fd = load_obj(args.dst)
    ss, ds = shells(vs, fs), shells(vd, fd)
    pairs, us, ud = match(ss, ds)
    report = {
        "src": args.src, "dst": args.dst,
        "src_shells": len(ss), "dst_shells": len(ds),
        "matched": len(pairs), "unmatched_src": us, "unmatched_dst": ud,
        "pairs": pairs,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"src shells {len(ss)} / dst shells {len(ds)} / matched {len(pairs)}")
        for p in pairs:
            print(f"  S{p['src']:02d}({p['src_faces']}f) -> D{p['dst']:02d}({p['dst_faces']}f) "
                  f"dist={p['centroid_dist']} iou={p['bbox_iou']} frac={p['face_ratio']}")
        if us:
            print("  unmatched src:", us)
        if ud:
            print("  unmatched dst:", ud)
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
