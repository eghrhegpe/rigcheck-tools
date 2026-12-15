#!/usr/bin/env python3
"""clearance_apply.py — 按件做 clearance 位移（只动顶点坐标，不动拓扑）

## 为什么单独一件

`si_split` 告诉我们有多少对跨件层叠、多深；`si_cluster` 告诉我们它们落在几个壳上。
但「把壳推开」这一步此前只有 Blender 侧的实现（`gap_offset.py` 要 .blend + 具名对象、
`skirt/skirt_pushout.py` 要 glb + 权重），白模 OBJ 上无路可走。

本工具只做一件事：**取一个连通壳，按指定方式整体位移它的顶点**，其余字节原样写回。
拓扑（面表、顶点数、UV 状态）不变——这是 S3d 卡的硬边界，改动面越窄越容易复核。

## 两种位移方式

· `radial`    —— 以该壳自身质心为原点做径向膨胀（衣层/袜/袖这类**包住身体**的壳用这个；
                 整体平移会把壳的一侧推进身体另一侧）
· `away`      —— 沿「参考件质心 → 本件质心」的整体方向平移（贴在一侧的挂件用这个，
                 它不会像径向膨胀那样把壳的内侧推进去）
· `translate` —— 全体沿一个固定方向平移
· `cluster`   —— **只动一个空间簇的接触带**（按 `si_cluster` 的 cluster_id 取代表面，
                 种子面 1 环…N 环做衰减，每顶点沿最近伙伴三角的**外法线**推）。
                 `--dir normal`（默认）走向外法线；`--dir nearest` 走向「顶点 − 最近点」
                 （顶点已陷进伙伴实体时后者指向内部，只留作对照）。
                 种子默认 `--seeds rep+bbox`：代表面 + 落在簇 bbox（`--bbox-margin-mm` 默认 3）
                 里的本件顶点；`--seeds rep` 只取代表面（密壳上 bbox 会抓进大半壳，见 #3）。
                 可选 `--rings N`（默认 3）。
                 整壳平移会把一处接触撕成几处时用这个（实测 #3：away 2mm 使簇 4→5、最深 16→17.7）
                 需要 `--cid <cluster_id> --evidence <cluster_evidence.json>`

## 用法

    python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part 18 --mode radial --mm 2.0
    python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part 18 --mode away --from-part 0 --mm 3.0
    python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part 23 --mode translate --axis 0,1,0 --mm 3.0
    python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part 15 --mode cluster --cid P0-15#0 \
        --evidence .work/clearance_audit_2026-12-15/cluster_evidence.json --mm 2.0

可选：`--no-y` 径向时先把竖直分量清零（只做水平外扩，避免把裙/袜上下拉长）；
`--dry-run` 只报统计不写文件；`--json out.json` 落一份机器可读账。

## 纪律

· 不焊点、不删面、不改件数——写回后 `part_peek` 的件数与面数必须与输入一致（工具自己会验）；
· 位移量由人给，工具不猜；`--mm` 是**位移距离**，不是目标间隙；
· 输出路径已存在时拒绝覆盖（要覆盖加 `--force`），避免把上一批的结果当基线。
"""
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "part"))


def parse_args(argv):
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


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def _bbox(coords, ids):
    xs = [coords[i][0] for i in ids]
    ys = [coords[i][1] for i in ids]
    zs = [coords[i][2] for i in ids]
    return [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]


def _read_obj_polys(path):
    """返回多边形表（1-based 顶点号），顺序与 si_cluster._read_obj 一致。"""
    faces = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("f "):
                faces.append([int(t.split("/")[0]) for t in ln.split()[1:]])
    return faces


def _closest_on_tris(p, A, B, C):
    """p:(c,3) 三角 A/B/C:(m,3) → (c,3) 最近点。Ericson 区域法，numpy 向量化。"""
    import numpy as np
    p = p[:, None, :]
    ab = (B - A)[None]
    ac = (C - A)[None]
    ap = p - A[None]
    d1 = (ab * ap).sum(-1)
    d2 = (ac * ap).sum(-1)
    bp = p - B[None]
    d3 = (ab * bp).sum(-1)
    d4 = (ac * bp).sum(-1)
    cp = p - C[None]
    d5 = (ab * cp).sum(-1)
    d6 = (ac * cp).sum(-1)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    den = va + vb + vc
    with np.errstate(divide="ignore", invalid="ignore"):
        vv = np.where(den != 0, vb / np.where(den != 0, den, 1.0), 0.0)
        ww = np.where(den != 0, vc / np.where(den != 0, den, 1.0), 0.0)
    u = 1.0 - vv - ww
    v = vv.copy()
    w = ww.copy()

    def _set(mask, uu, vv_, ww_):
        u[mask] = uu[mask] if hasattr(uu, "shape") else uu
        v[mask] = vv_[mask] if hasattr(vv_, "shape") else vv_
        w[mask] = ww_[mask] if hasattr(ww_, "shape") else ww_

    m = (d1 <= 0) & (d2 <= 0)
    _set(m, 1.0, 0.0, 0.0)
    m = (d3 >= 0) & (d4 <= d3)
    _set(m, 0.0, 1.0, 0.0)
    m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = d1 / np.where((d1 - d3) != 0, d1 - d3, 1.0)
    _set(m, 1.0 - t, t, 0.0)
    m = (d6 >= 0) & (d5 <= d6)
    _set(m, 0.0, 0.0, 1.0)
    m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = d2 / np.where((d2 - d6) != 0, d2 - d6, 1.0)
    _set(m, 1.0 - t, 0.0, t)
    m = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        den2 = (d4 - d3) + (d5 - d6)
        t = (d4 - d3) / np.where(den2 != 0, den2, 1.0)
    _set(m, 0.0, 1.0 - t, t)
    return (u[..., None] * A[None] + v[..., None] * B[None] + w[..., None] * C[None])


def _nearest_partner_dirs(coords, moved_ids, part, vc, polys, chunk=24,
                          dir_mode="nearest"):
    """每个待动顶点返回单位方向。

    dir_mode="nearest"：沿「顶点 − 最近点」方向（顶点在伙伴件外时是向外，
      顶点已陷进伙伴件时反而指向内部——2026-12-16 袜 #15 实测证实）；
    dir_mode="normal"：沿最近伙伴三角的外法线（已用有符号体积验证三件壳体
      法线一致朝外），顶点在内、在外都指向「离开伙伴实体」的一侧。

    伙伴件 = 不是 part 的多边形；用 numpy 对全部伙伴三角做最近点（分块避免爆内存）。
    方向退化时回退到「壳质心 → 顶点」径向。
    """
    import numpy as np
    tri = []
    for f in polys:
        if not f:
            continue
        cs = [vc[v - 1] for v in f if 0 <= v - 1 < len(vc)]
        if not cs:
            continue
        if max(set(cs), key=cs.count) == part:
            continue
        for k in range(1, len(f) - 1):
            tri.append((f[0] - 1, f[k] - 1, f[k + 1] - 1))
    if not tri:
        return None
    T = np.array(tri, dtype=np.int64)
    V = np.asarray(coords, dtype=np.float64)
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]

    shell = [v for v, c in enumerate(vc) if c == part]
    cx = sum(coords[i][0] for i in shell) / len(shell)
    cy = sum(coords[i][1] for i in shell) / len(shell)
    cz = sum(coords[i][2] for i in shell) / len(shell)

    out = {}
    pts = np.array([coords[i] for i in moved_ids], dtype=np.float64)
    for s in range(0, len(moved_ids), chunk):
        pc = pts[s:s + chunk]
        cp = _closest_on_tris(pc, A, B, C)          # (c, m, 3)
        d2 = ((pc[:, None, :] - cp) ** 2).sum(-1)     # (c, m)
        j = np.argmin(d2, axis=1)
        near = cp[np.arange(len(pc)), j]
        for k, i in enumerate(moved_ids[s:s + chunk]):
            if dir_mode == "normal":
                jj = int(j[k])
                dv = np.cross(B[jj] - A[jj], C[jj] - A[jj])
                n = float(np.sqrt((dv ** 2).sum()))
                if n > 1e-18:
                    out[i] = [float(dv[0] / n), float(dv[1] / n), float(dv[2] / n)]
                    continue
            dv = np.array(coords[i]) - near[k]
            n = float(np.sqrt((dv ** 2).sum()))
            if n < 1e-9:
                dv = np.array(coords[i]) - np.array([cx, cy, cz])
                n = float(np.sqrt((dv ** 2).sum())) or 1.0
            out[i] = [float(dv[0] / n), float(dv[1] / n), float(dv[2] / n)]
    return out


def main(argv=None):
    pos, kv = parse_args(argv if argv is not None else sys.argv[1:])
    if len(pos) < 2:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part N "
              "--mode radial|translate --mm X [--axis 0,0,1] [--no-y] [--dry-run] [--json out.json]")
        return 2
    src, dst = Path(pos[0]), Path(pos[1])
    if not src.is_file():
        print("clearance_apply：找不到 %s" % src)
        return 2
    if dst.exists() and not kv.get("force"):
        print("clearance_apply：%s 已存在（要覆盖加 --force）" % dst)
        return 2
    part = int(kv["part"]) if "part" in kv else None
    if part is None:
        print("clearance_apply：必须给 --part N")
        return 2
    mode = kv.get("mode", "radial")
    if mode not in ("radial", "translate", "away", "cluster"):
        print("clearance_apply：--mode 只认 radial / away / translate / cluster")
        return 2
    mm = float(kv.get("mm", ""))
    drop_y = "no_y" in kv
    # 模型单位是米（同 si_split：diag*1000 才是 mm），`--mm` 是毫米，这里换成模型单位。
    scale = float(kv.get("unit_scale", "0.001"))
    step = mm * scale
    if abs(mm) > float(kv.get("max_mm", "15")) and "force" not in kv:
        print("clearance_apply：单次位移 %.1f mm 超过 --max-mm（默认 15，属批 D 禁区）；"
              "确要试加 --force" % abs(mm))
        return 2

    import part_peek

    pk = part_peek.analyze(str(src), vertex_maps=True, with_bowtie=False)
    vc, coords, parts = pk["vertex_comp"], pk["coords"], pk["parts"]
    if part < 0 or part >= len(parts):
        print("clearance_apply：件号 %d 越界（该模共 %d 件）" % (part, len(parts)))
        return 2
    ids = [v for v, c in enumerate(vc) if c == part]
    if not ids:
        print("clearance_apply：件 %d 没有顶点" % part)
        return 2

    weights = None
    if mode == "cluster":
        cid = kv.get("cid")
        ev_path = kv.get("evidence")
        if not cid or not ev_path:
            print("clearance_apply：cluster 模式要给 --cid 与 --evidence")
            return 2
        with open(ev_path, "r", encoding="utf-8") as f:
            ev = json.load(f)
        crow = next((c for c in ev.get("cluster_rows", []) if c.get("cid") == cid), None)
        if crow is None:
            print("clearance_apply：evidence 里找不到 cluster %s" % cid)
            return 2
        if part not in crow.get("part_ids", []):
            print("clearance_apply：cluster %s 的件对是 %s，不含 --part %d"
                  % (cid, crow.get("part_ids"), part))
            return 2
        polys = _read_obj_polys(str(src))
        t2p = []
        for pi, f in enumerate(polys):
            t2p.extend([pi] * max(0, len(f) - 2))

        def _tri_part(tri):
            if tri < 0 or tri >= len(t2p):
                return None
            cs = [vc[v - 1] for v in polys[t2p[tri]] if 0 <= v - 1 < len(vc)]
            return max(set(cs), key=cs.count) if cs else None

        seeds = set()
        for pair in crow.get("representative_faces", []):
            for tri in pair:
                if _tri_part(int(tri)) == part:
                    for v in polys[t2p[int(tri)]]:
                        seeds.add(v - 1)
        if not seeds:
            print("clearance_apply：cluster %s 的代表面里没有属于件 %d 的——先核口径"
                  % (cid, part))
            return 2
        # 代表面只是「最深 3 对」的样本，簇还可能更宽：把落在簇 bbox（+ margin）里的
        # 本件顶点也并进种子，否则只推了最深那一点、周围照旧穿。
        bbox = crow.get("bbox_mm") if kv.get("seeds", "rep+bbox") == "rep+bbox" else None
        if bbox:
            mg = float(kv.get("bbox_margin_mm", "3"))
            ys_all = [c[1] for c in coords]
            y0, y1 = min(ys_all), max(ys_all)
            span = (y1 - y0) or 1.0
            x0, x1, z0, z1 = bbox
            ylo = crow.get("y_min", 0.0) - mg / 1000.0
            yhi = crow.get("y_max", 1.0) + mg / 1000.0
            for v in ids:
                p = coords[v]
                xm, zm = p[0] * 1000.0, p[2] * 1000.0
                yn = (p[1] - y0) / span
                if x0 - mg <= xm <= x1 + mg and z0 - mg <= zm <= z1 + mg and ylo <= yn <= yhi:
                    seeds.add(v)
        rings = int(kv.get("rings", "3"))
        # 件内邻接
        adj = {}
        for f in polys:
            cs = [v - 1 for v in f if 0 <= v - 1 < len(coords) and vc[v - 1] == part]
            if len(cs) < 2:
                continue
            for k in range(len(f)):
                a = f[k] - 1
                b = f[(k + 1) % len(f)] - 1
                if 0 <= a < len(coords) and 0 <= b < len(coords) and vc[a] == part and vc[b] == part:
                    adj.setdefault(a, set()).add(b)
                    adj.setdefault(b, set()).add(a)
        dist = {v: 0 for v in seeds}
        frontier = set(seeds)
        for r in range(1, rings + 1):
            nxt = set()
            for v in frontier:
                for w in adj.get(v, ()):
                    if w not in dist:
                        dist[w] = r
                        nxt.add(w)
            if not nxt:
                break
            frontier = nxt
        ids = sorted(dist)
        dir_mode = kv.get("dir", "normal")
        if dir_mode not in ("normal", "nearest"):
            print("clearance_apply：--dir 只认 normal / nearest")
            return 2
        dirs = _nearest_partner_dirs(coords, ids, part, vc, polys, dir_mode=dir_mode)
        if dirs is None:
            print("clearance_apply：找不到伙伴件 %s 的面（cluster %s）"
                  % (crow.get("part_ids"), cid))
            return 2
        weights = {v: 1.0 - dist[v] / (rings + 1.0) for v in ids}
        center = None
        summary_extra = dict(cid=cid, rings=rings, dir=dir_mode, seeds=kv.get("seeds", "rep+bbox"),
                             ring_hist={str(r): sum(1 for v in ids if dist[v] == r)
                                        for r in range(rings + 1)},
                             seed_count=len(seeds))

    if mode == "cluster":
        pass                 # dirs 已在上面算好；下面这条链只能接 away/radial/translate
    elif mode == "away":
        ref = int(kv.get("from_part", "0"))
        ref_ids = [v for v, c in enumerate(vc) if c == ref]
        if not ref_ids:
            print("clearance_apply：--from-part %d 没有顶点" % ref)
            return 2
        rx = sum(coords[i][0] for i in ref_ids) / len(ref_ids)
        ry = sum(coords[i][1] for i in ref_ids) / len(ref_ids)
        rz = sum(coords[i][2] for i in ref_ids) / len(ref_ids)
        px = sum(coords[i][0] for i in ids) / len(ids)
        py = sum(coords[i][1] for i in ids) / len(ids)
        pz = sum(coords[i][2] for i in ids) / len(ids)
        center = [px, py, pz]
        u = _unit([px - rx, 0.0 if drop_y else py - ry, pz - rz])
        dirs = {i: u for i in ids}
    elif mode == "radial":
        cx = sum(coords[i][0] for i in ids) / len(ids)
        cy = sum(coords[i][1] for i in ids) / len(ids)
        cz = sum(coords[i][2] for i in ids) / len(ids)
        center = [cx, cy, cz]
        dirs = {}
        for i in ids:
            d = [coords[i][0] - cx, (0.0 if drop_y else coords[i][1] - cy), coords[i][2] - cz]
            if sum(c * c for c in d) < 1e-18:
                dirs[i] = [0.0, 0.0, 0.0]
            else:
                dirs[i] = _unit(d)
    else:
        ax = [float(x) for x in (kv.get("axis") or "0,0,1").split(",")]
        u = _unit(ax)
        center = None
        dirs = {i: u for i in ids}

    assert dirs is not None, "dirs 没算出来（mode=%s）" % mode
    new = {}
    disp = []
    for i in ids:
        d = dirs[i]
        w = 1.0 if weights is None else weights.get(i, 1.0)
        p = [coords[i][k] + d[k] * step * w for k in range(3)]
        new[i] = p
        disp.append(math.dist(p, coords[i]) if weights is not None
                    else (abs(step) if mode == "translate" else math.dist(p, coords[i])))

    bb0 = _bbox(coords, ids)
    bb1 = _bbox([new.get(i, coords[i]) for i in range(len(coords))], ids)

    out_lines = []
    non_v_before = 0
    with open(src, "r", encoding="utf-8", errors="replace") as f:
        vi = -1
        for ln in f:
            if ln.startswith("v "):
                vi += 1
                if vi in new:
                    p = new[vi]
                    rest = ln.split()[4:]
                    out_lines.append("v %.6f %.6f %.6f%s\n" %
                                     (p[0], p[1], p[2], (" " + " ".join(rest)) if rest else ""))
                    continue
            out_lines.append(ln)
            if not ln.startswith("v "):
                non_v_before += 1
    if vi + 1 != len(coords):
        print("clearance_apply：顶点数对不上（OBJ %d vs part_peek %d）——先修口径"
              % (vi + 1, len(coords)))
        return 2

    summary = {
        "src": str(src),
        "dst": str(dst),
        "part": part,
        "mode": mode,
        "mm": mm,
        "unit_scale": scale,
        "model_units_moved": round(abs(step), 6),
        "part_faces": parts[part].get("faces") if isinstance(parts[part], dict) else None,
        "verts_moved": len(ids),
        "total_verts": len(coords),
        "displacement_min_mm": round(min(disp) * 1000, 3),
        "displacement_max_mm": round(max(disp) * 1000, 3),
        "bbox_before": [round(x, 4) for x in bb0],
        "bbox_after": [round(x, 4) for x in bb1],
        "bbox_growth_mm": [round((bb1[k] - bb0[k]) * 1000, 3) for k in range(3)]
                          + [round((bb1[k + 3] - bb0[k + 3]) * 1000, 3) for k in range(3)],
        "radial_center": None if center is None else [round(c, 4) for c in center],
        "dry_run": "dry_run" in kv,
    }
    if mode == "cluster":
        summary.update(summary_extra)

    if "dry_run" not in kv:
        tmp = dst.with_suffix(dst.suffix + ".%d.tmp" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            f.writelines(out_lines)
        os.replace(tmp, dst)
        pk2 = part_peek.analyze(str(dst), vertex_maps=True, with_bowtie=False)
        summary["verify"] = {
            "verts_equal": len(pk2["coords"]) == len(coords),
            "parts_equal": len(pk2["parts"]) == len(parts),
            "faces_equal": (pk2["parts"][part].get("faces") ==
                            parts[part].get("faces")),
        }

    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if kv.get("json"):
        with open(kv["json"], "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())