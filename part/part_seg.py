# AI生成
"""part_seg.py — 结构候选切分（只给「哪块是连续的」，绝不给名字）

    python3 _rigcheck/part/part_seg.py <x.obj> --crease 40 --min-faces 300 --out cand.json

为什么（docs/910 §四 / 911）：
  蕾娜 v1 的 z=0 对切已经被否决，但「正确分界在哪」不能用另一个坐标平面去猜。
  这里只做一件事：按 **缝合折角 + 连通性** 把网格切成可解释的连续块（crease segmentation），
  每块给出原始面号区间、面积占比、壳关联、与相邻块的共享边界长度。
  名字（front_panel / back_panel …）由人给，工具不命名—— geometries may not name。

判据：一条边是「缝」当且仅当 (a) 只有 1 个相邻面（开边），或 (b) 两邻面法线夹角 > crease_deg。
跨缝不合并 ⇒ 每个连通块内部不存在超过 crease_deg 的折角，边界是可指着说的折线，而不是坐标平面。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
import part_manifest as PM  # noqa: E402
import part_region as PR  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, load_obj_faces, repo_rel  # noqa: E402


def _normal(pts):
    """Newell 法向（兼容非三角面）。"""
    nx = ny = nz = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1, z1 = pts[i]
        x2, y2, z2 = pts[(i + 1) % n]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return (nx / ln, ny / ln, nz / ln)


def _area(pts):
    nx = ny = nz = 0.0
    for i in range(len(pts)):
        x1, y1, z1 = pts[i]
        x2, y2, z2 = pts[(i + 1) % len(pts)]
        nx += y1 * z2 - y2 * z1
        ny += z1 * x2 - z2 * x1
        nz += x1 * y2 - x2 * y1
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)


def segment(obj, crease_deg=40.0, min_faces=300, man=None):
    _nv, (xs, ys, zs), faces, remap, _nq = load_obj_faces(obj)
    nf = len(faces)
    W = [(remap.get(i, i)) for i in range(len(xs) + 1)]      # 1-based → 焊接代表号

    def v(fi, k):
        return faces[fi][k % len(faces[fi])]

    def p3(vi):
        return (xs[vi - 1], ys[vi - 1], zs[vi - 1])

    normals, areas, centers = [], [], []
    for fi, f in enumerate(faces):
        pts = [p3(v(fi, k)) for k in range(len(f))]
        normals.append(_normal(pts))
        areas.append(_area(pts))
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        cz = sum(p[2] for p in pts) / len(pts)
        centers.append((cx, cy, cz))

    edge_faces = {}
    for fi, f in enumerate(faces):
        n = len(f)
        for k in range(n):
            a, b = W[v(fi, k)], W[v(fi, k + 1)]
            key = (a, b) if a < b else (b, a)
            edge_faces.setdefault(key, []).append(fi)

    cos_thr = math.cos(math.radians(crease_deg))
    seams = set()
    for key, fl in edge_faces.items():
        if len(fl) != 2:
            seams.add(key)
            continue
        n1, n2 = normals[fl[0]], normals[fl[1]]
        if n1[0] * n2[0] + n1[1] * n2[1] + n1[2] * n2[2] < cos_thr:
            seams.add(key)

    parent = list(range(nf))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for key, fl in edge_faces.items():
        if len(fl) == 2 and key not in seams:
            union(fl[0], fl[1])

    comps = {}
    for fi in range(nf):
        comps.setdefault(find(fi), []).append(fi)
    comps = sorted(comps.values(), key=lambda fs: (-len(fs), fs[0]))

    f2s = PR.face_to_shell(man) if man else {}
    total_area = sum(areas) or 1.0
    gz = [min(zs), max(zs)]
    gh = (gz[1] - gz[0]) or 1.0
    out, tiny = [], []
    for fs in comps:
        if len(fs) < min_faces:
            tiny.append(fs)
            continue
        box = [[1e9, -1e9], [1e9, -1e9], [1e9, -1e9]]
        for fi in fs:
            for k in range(len(faces[fi])):
                x, y, z = p3(v(fi, k))
                for ax, val in enumerate((x, y, z)):
                    box[ax][0] = min(box[ax][0], val)
                    box[ax][1] = max(box[ax][1], val)
        # 与其它块共享的边（焊缝上量长度）
        shared = 0.0
        in_set = set(fs)
        for fi in fs:
            for k in range(len(faces[fi])):
                a, b = W[v(fi, k)], W[v(fi, k + 1)]
                key = (a, b) if a < b else (b, a)
                fl = edge_faces[key]
                if any(x not in in_set for x in fl) or len(fl) == 1:
                    x1, y1, z1 = p3(v(fi, k))
                    x2, y2, z2 = p3(v(fi, k + 1))
                    shared += math.dist((x1, y1, z1), (x2, y2, z2))
        shells = sorted({f2s[f] for f in fs if f in f2s})
        out.append({
            "faces": PM.encode_runs(fs), "face_count": len(fs),
            "share": round(len(fs) / nf, 4),
            "area_mm2": round(sum(areas[f] for f in fs), 1),
            "area_share": round(sum(areas[f] for f in fs) / total_area, 4),
            "bbox_mm": [[round(box[a][0] * 1000, 2), round(box[a][1] * 1000, 2)] for a in range(3)],
            "size_mm": [round((box[a][1] - box[a][0]) * 1000, 2) for a in range(3)],
            "centroid_mm": [round(sum(centers[f][a] for f in fs) / len(fs) * 1000, 2) for a in range(3)],
            "shells": shells, "shell_count": len(shells),
            "open_boundary_mm": round(shared * 1000, 1),
            # 只给结构读数，不给层：块可能同时盖住皮肤与布（docs/911 cand_0001 就是）
            "z_mm": [round(box[2][0] * 1000, 1), round(box[2][1] * 1000, 1)],
            "height_band": [round((box[2][0] - gz[0]) / gh, 3), round((box[2][1] - gz[0]) / gh, 3)],
            "touches_ground": bool(box[2][0] - gz[0] < 0.02 * gh),
            "layer": "unknown",
            "layer_hint_note": "块跨皮肤/头发/布时不得猜层；层由人工按视觉证据给（docs/912）",
        })
    for i, c in enumerate(out, 1):
        c["candidate_id"] = f"cand_{i:04d}"
    rep = {
        "asset": repo_rel(obj), "sha256": PM.sha256_of(obj), "faces": nf,
        "params": {"crease_deg": crease_deg, "min_faces": min_faces, "weld_mm": PM.WELD_MM},
        "candidates": out,
        "fragments": {"count": len(tiny), "faces": sum(len(x) for x in tiny),
                      "note": f"小于 {min_faces} 面的碎块，不做候选（不是部件，是折角噪声）"},
        "unknown_faces_left": nf - sum(c["face_count"] for c in out),
    }
    return rep


def report(rep) -> str:
    lines = [f"[SEG] {rep['asset']} · {rep['faces']} 面 · crease {rep['params']['crease_deg']}° · "
             f"候选 {len(rep['candidates'])} 块 / 碎片 {rep['fragments']['count']}（{rep['fragments']['faces']} 面）",
             "  id          面      占比   面积占比  尺寸 mm            壳   开口边界 mm"]
    for c in rep["candidates"]:
        lines.append(f"  {c['candidate_id']} {c['face_count']:7d} {c['share']*100:6.2f}% {c['area_share']*100:8.2f}%  "
                     f"{c['size_mm'][0]:7.1f}x{c['size_mm'][1]:7.1f}x{c['size_mm'][2]:7.1f}  "
                     f"{c['shell_count']:3d}  {c['open_boundary_mm']:10.1f}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    obj = argv[0]

    def opt(flag, default=None):
        return argv[argv.index(flag) + 1] if flag in argv else default

    man = json.loads(Path(opt("--manifest")).read_text(encoding="utf-8")) if opt("--manifest") else None
    rep = segment(obj, float(opt("--crease", 40.0)), int(opt("--min-faces", 300)), man)
    print(report(rep))
    if opt("--out"):
        Path(opt("--out")).parent.mkdir(parents=True, exist_ok=True)
        Path(opt("--out")).write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"[out] {opt('--out')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())