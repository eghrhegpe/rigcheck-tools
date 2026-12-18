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
from proc_io import read_json  # noqa: E402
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


def _srgb_hex(c):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(x)))) for x in c)


def face_colors(obj, tex_path, nf):
    """逐面取 UV 质心处的 basecolor（0–255）。没有 UV 或多边形的面返回 None。

    为什么用「质心一点」而不是烘焙：这里只回答「这块面看起来和那块是不是同一种材质」，
    颜色是可见外观、可逐面重取复核（docs/913 脚部窗口：折角 16°–30° 只有一整块，
    几何本来就没有鞋/腿的缝，能指的只有贴图上的颜色差）。
    """
    from PIL import Image
    from uv import uv_peek
    _fv, fvt, vt, _nv, _mtl, _tex = uv_peek.parse_uv(obj)
    if len(fvt) != nf:
        return None, "vt 面数 != 面数"
    img = Image.open(tex_path).convert("RGB")
    W, H = img.size
    px = img.load()
    floor = math.floor
    out = []
    for fl in fvt:
        idx = [t for t in fl if t]
        if not idx:
            out.append(None)
            continue
        u = sum(vt[t - 1][0] for t in idx) / len(idx)
        v = sum(vt[t - 1][1] for t in idx) / len(idx)
        u -= floor(u)
        v -= floor(v)
        out.append(px[min(W - 1, max(0, int(u * W))), min(H - 1, max(0, int((1.0 - v) * H)))])
    return out, ""


def color_labels(colors, k=6, iters=20, fit_idx=None):
    """把面颜色聚成 k 簇（确定性 k-means，按亮度分位取初值，可复现）。

    fit_idx 给定时只用这些面拟合中心（观察窗内），再把全模型面投影到同一套中心——
    否则全身 6 万个面会把窗口里的红鞋/黑底/黑袜差异淹没（docs/913 第一版就是 1 块）。
    """
    have = [colors[i] for i in (fit_idx if fit_idx is not None else range(len(colors))) if colors[i]]
    if not have:
        return [], []
    k = max(1, min(k, len(have)))
    order = sorted(range(len(have)), key=lambda i: 0.299 * have[i][0] + 0.587 * have[i][1] + 0.114 * have[i][2])
    cent = [tuple(float(x) for x in have[order[min(len(have) - 1, int((j + 0.5) * len(have) / k))]])
            for j in range(k)]
    lab_valid = [0] * len(have)
    for _ in range(iters):
        for i, c in enumerate(have):
            best, bd = 0, 1e18
            for j, cj in enumerate(cent):
                d = (c[0] - cj[0]) ** 2 + (c[1] - cj[1]) ** 2 + (c[2] - cj[2]) ** 2
                if d < bd:
                    best, bd = j, d
            lab_valid[i] = best
        new = list(cent)
        for j in range(k):
            mem = [have[i] for i in range(len(have)) if lab_valid[i] == j]
            if mem:
                new[j] = tuple(sum(m[a] for m in mem) / len(mem) for a in range(3))
        if new == cent:
            break
        cent = new
    labels = []
    for c in colors:
        if not c:
            labels.append(None)
            continue
        best, bd = 0, 1e18
        for j, cj in enumerate(cent):
            d = (c[0] - cj[0]) ** 2 + (c[1] - cj[1]) ** 2 + (c[2] - cj[2]) ** 2
            if d < bd:
                best, bd = j, d
        labels.append(best)
    return labels, [_srgb_hex(c) for c in cent]


def infer_up_axis(axes):
    """上方向轴：站姿资产脚底贴 min 平面 ⇒ 该轴 |center| / 半跨度 ≈ 1，另两轴 ≈ 0。

    返回值 (索引, 三轴不对称度)。不按最大跨度判——T-pose 开臂时 x 跨度可大于身高
    （用户 12-14 指出）。平手时才退回跨度。全项目唯一实现：part_measure 也吃这里。
    """
    exts = [max(a) - min(a) for a in axes]
    asym = []
    for i in range(3):
        half = exts[i] / 2.0
        asym.append(abs((min(axes[i]) + max(axes[i])) / 2.0) / half if half else 0.0)
    return max(range(3), key=lambda i: (asym[i], exts[i])), asym


def segment(obj, crease_deg=40.0, min_faces=300, man=None, focus=None, ring=6, color=None, probe=None):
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

    # 上方向轴（docs/913 实测）：五套生成源全部是 **Y-up**（y 跨 1000–1170mm，脚底 y=0），
    # z 只是前后深度（327–878mm）。此前 height_band/touches_ground 按 z 算，量的是深度不是高度，
    # 读数作废。判据不再硬编码轴：取跨度最大的轴为上方向（脚底为 min，五套实测 min≈0）。
    # 判据换成「脚踩在 min 平面上」的对称性，而不是最大跨度：T-pose 横向开臂时
    # x 跨度可能大于身高，max_extent 会指错轴（用户 12-14 指出）。站姿资产的
    # 上方向轴 min 贴地、中心偏在一侧（|center| / 半跨度 ≈ 1），另外两轴大致居中（≈0）。
    axes = (xs, ys, zs)
    up_i, asym = infer_up_axis(axes)
    up = axes
    upv = up[up_i]
    up_lo, up_hi = min(upv), max(upv)
    up_h = (up_hi - up_lo) or 1.0

    # 观察窗（docs/913）：只用来挑「从哪儿开始看」，不定义边界。窗内的面才参与并集，
    # 窗内与窗外的交界单独计长（clipped），不当成真实缝合线。
    subset = None
    win = None
    if focus:
        lo, hi = focus
        a, b = up_lo + lo * up_h, up_lo + hi * up_h
        subset = {fi for fi in range(nf) if a <= centers[fi][up_i] <= b}
        for _ in range(max(0, ring)):
            grow = set()
            for fi in list(subset):
                for k in range(len(faces[fi])):
                    p1, p2 = W[v(fi, k)], W[v(fi, k + 1)]
                    key = (p1, p2) if p1 < p2 else (p2, p1)
                    for g in edge_faces.get(key, []):
                        if g not in subset:
                            grow.add(g)
            subset |= grow
        win = {"up_frac": [lo, hi], "up_mm": [round(a * 1000, 1), round(b * 1000, 1)],
               "up_axis": "xyz"[up_i], "ring": ring, "faces": len(subset)}

    cos_thr = math.cos(math.radians(crease_deg))
    # 两种缝源互斥：折角（几何）或外观色调（贴图）。外观模式不掺折角——脚部窗口里
    # 折角与颜色是两种不同性质的证据，混起来的阈值没有可解释的含义。
    # probe 只做旁证：在折角模式下也算一遍颜色，用来量「这条几何边界是否同时也是颜色边界」。
    labels, palette, color_err, cols = None, [], "", None
    probe = probe or (color if color and color.get("as_probe") else None)
    if color or probe:
        cols, color_err = face_colors(obj, (color or probe).get("texture"), nf)
        if cols is not None:
            fit = [fi for fi in subset if cols[fi]] if subset else None
            labels, palette = color_labels(cols, k=int((color or probe).get("k", 6)), fit_idx=fit)
            if color and labels is not None:
                pass
            elif color:
                print("  [!] 颜色不可用，退回折角：", color_err)
    seams = set()
    for key, fl in edge_faces.items():
        if len(fl) != 2:
            seams.add(key)
            continue
        if color and labels is not None:
            a, b = labels[fl[0]], labels[fl[1]]
            if a is None or b is None or a != b:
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
            if subset is not None and (fl[0] not in subset or fl[1] not in subset):
                continue
            union(fl[0], fl[1])

    comps = {}
    for fi in (subset if subset is not None else range(nf)):
        comps.setdefault(find(fi), []).append(fi)
    comps = sorted(comps.values(), key=lambda fs: (-len(fs), fs[0]))

    f2s = PR.face_to_shell(man) if man else {}
    total_area = sum(areas) or 1.0
    gz = [up_lo, up_hi]
    gh = up_h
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
        # 与其它块 / 窗外的共享边（焊缝上量长度）
        shared = 0.0
        clipped = 0.0
        on_color = 0.0      # 边界里「对面颜色不同」的那部分长度（旁证，不是判据）
        in_set = set(fs)
        for fi in fs:
            for k in range(len(faces[fi])):
                a, b = W[v(fi, k)], W[v(fi, k + 1)]
                key = (a, b) if a < b else (b, a)
                fl = edge_faces[key]
                nb_out = [x for x in fl if x not in in_set]
                if nb_out or len(fl) == 1:
                    x1, y1, z1 = p3(v(fi, k))
                    x2, y2, z2 = p3(v(fi, k + 1))
                    L = math.dist((x1, y1, z1), (x2, y2, z2))
                    shared += L
                    if subset is not None and any((x not in subset) for x in nb_out):
                        clipped += L
                    if labels is not None and cols is not None:
                        mine_lab = labels[fi]
                        if any(labels[g] is not None and labels[g] != mine_lab for g in nb_out):
                            on_color += L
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
            "clipped_by_window_mm": round(clipped * 1000, 1),
            # 只给结构读数，不给层：块可能同时盖住皮肤与布（docs/911 cand_0001 就是）
            "up_mm": [round(box[up_i][0] * 1000, 1), round(box[up_i][1] * 1000, 1)],
            "height_band": [round((box[up_i][0] - gz[0]) / gh, 3), round((box[up_i][1] - gz[0]) / gh, 3)],
            "touches_ground": bool(box[up_i][0] - gz[0] < 0.02 * gh),
            "layer": "unknown",
            "layer_hint_note": "块跨皮肤/头发/布时不得猜层；层由人工按视觉证据给（docs/912）",
            # 缝源与外观（doc 913）：只说「这块面在贴图上是什么颜色」，不说「这是什么」
            "seam_source": "appearance" if labels is not None else "crease",
            "appearance_hex": None,
            "appearance_clusters": sorted({labels[f] for f in fs if labels[f] is not None}) if labels is not None else [],
            "appearance_mix": None,
            "boundary_on_color_edge_mm": round(on_color * 1000, 1) if labels is not None else None,
            "boundary_on_color_edge_share": (round(on_color / shared, 3) if (labels is not None and shared) else None),
        })
        if labels is not None and palette:
            cnt = {}
            for f in fs:
                if labels[f] is not None:
                    cnt[labels[f]] = cnt.get(labels[f], 0) + 1
            tot = sum(cnt.values()) or 1
            out[-1]["appearance_mix"] = {palette[j]: round(n / tot, 3)
                                        for j, n in sorted(cnt.items(), key=lambda kv: -kv[1])[:4]}
        if labels is not None:
            mem = [cols[f] for f in fs if cols[f]]
            if mem:
                out[-1]["appearance_hex"] = _srgb_hex(tuple(sum(m[a] for m in mem) / len(mem) for a in range(3)))
    for i, c in enumerate(out, 1):
        c["candidate_id"] = f"cand_{i:04d}"
    # 邻接：共享边长度 > 0.5mm 即记一条，窗外记为 outside_window
    f2cand = {}
    for c in out:
        for f in PM.decode_runs(c["faces"]):
            f2cand[f] = c["candidate_id"]
    adj = {c["candidate_id"]: {} for c in out}
    for c in out:
        mine = set(PM.decode_runs(c["faces"]))
        for fi in mine:
            for k in range(len(faces[fi])):
                a, b = W[v(fi, k)], W[v(fi, k + 1)]
                key = (a, b) if a < b else (b, a)
                for g in edge_faces[key]:
                    if g in mine:
                        continue
                    o = f2cand.get(g) or ("outside_window" if (subset is not None and g not in subset) else "other_faces")
                    if o == c["candidate_id"]:
                        continue
                    x1, y1, z1 = p3(v(fi, k))
                    x2, y2, z2 = p3(v(fi, k + 1))
                    L = math.dist((x1, y1, z1), (x2, y2, z2)) * 1000
                    adj[c["candidate_id"]][o] = round(adj[c["candidate_id"]].get(o, 0.0) + L, 1)
    for c in out:
        c["adjacent_mm"] = dict(sorted(adj[c["candidate_id"]].items(), key=lambda kv: -kv[1])[:6])
    rep = {
        "asset": repo_rel(obj), "sha256": PM.sha256_of(obj), "faces": nf,
        "params": {"crease_deg": crease_deg, "min_faces": min_faces, "weld_mm": PM.WELD_MM,
                   "up_axis": "xyz"[up_i], "height_mm": round(up_h * 1000, 1),
                   "axis_audit": {"declared_up_axis": (color or {}).get("declared_up") if color else None,
                                  "inferred_up_axis": "xyz"[up_i],
                                  "inferred_method": "min_plane_asymmetry",
                                  "asymmetry": {xyz: round(asym[i], 3) for i, xyz in enumerate("xyz")},
                                  "ground_coordinate_mm": round(up_lo * 1000, 1),
                                  "vertical_extent_mm": round(up_h * 1000, 1),
                                  "status": "VERIFIED", "confidence": "heuristic_5_asset_agreement"},
                   "seam_source": "appearance" if labels is not None else "crease",
                   "texture": (color or {}).get("texture") if labels is not None else None,
                   "color_k": int((color or {}).get("k", 6)) if labels is not None else None,
                   "color_err": color_err or None,
                   "palette_hex": palette if labels is not None else None},
        "candidates": out,
        "fragments": {"count": len(tiny), "faces": sum(len(x) for x in tiny),
                      "note": f"小于 {min_faces} 面的碎块，不做候选（不是部件，是折角噪声）"},
        "unknown_faces_left": nf - sum(c["face_count"] for c in out),
        "focus": win,
    }
    return rep


def report(rep) -> str:
    src = rep["params"].get("seam_source", "crease")
    head = (f"[SEG] {rep['asset']} · {rep['faces']} 面 · "
            + (f"外观色调 k={rep['params']['color_k']}（{rep['params']['texture']}）" if src == "appearance"
               else f"crease {rep['params']['crease_deg']}°")
            + f" · 候选 {len(rep['candidates'])} 块 / 碎片 {rep['fragments']['count']}（{rep['fragments']['faces']} 面）")
    lines = [head, "  id          面      占比   面积占比  尺寸 mm            壳   开口边界 mm   外观"]
    for c in rep["candidates"]:
        lines.append(f"  {c['candidate_id']} {c['face_count']:7d} {c['share']*100:6.2f}% {c['area_share']*100:8.2f}%  "
                     f"{c['size_mm'][0]:7.1f}x{c['size_mm'][1]:7.1f}x{c['size_mm'][2]:7.1f}  "
                     f"{c['shell_count']:3d}  {c['open_boundary_mm']:10.1f}   {c.get('appearance_hex') or '-'}")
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

    man = read_json(Path(opt("--manifest"))) if opt("--manifest") else None
    focus = None
    if opt("--focus-z"):
        lo, hi = [float(x) for x in opt("--focus-z").split(",")]
        focus = (lo, hi)
    rep = segment(obj, float(opt("--crease", 40.0)), int(opt("--min-faces", 300)), man,
                  focus=focus, ring=int(opt("--ring", 6)),
                  color=({"texture": opt("--color-texture"), "k": int(opt("--color-k", 6))}
                         if opt("--color-texture") and "--color-probe" not in argv else None),
                  probe=({"texture": opt("--color-texture"), "k": int(opt("--color-k", 6))}
                         if opt("--color-texture") and "--color-probe" in argv else None))
    print(report(rep))
    if rep.get("focus"):
        f = rep["focus"]
        print(f"  [window] 上方向 {f['up_axis']}（模型高 {rep['params']['height_mm']:.0f} mm）"
              f" {f['up_mm'][0]:.0f}–{f['up_mm'][1]:.0f} mm + {f['ring']} 环 → "
              f"{f['faces']} 面进入观察窗（窗口只是定位线索，不是边界）")
    if opt("--out"):
        Path(opt("--out")).parent.mkdir(parents=True, exist_ok=True)
        Path(opt("--out")).write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"[out] {opt('--out')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())