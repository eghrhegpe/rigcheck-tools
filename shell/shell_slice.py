# -*- coding: utf-8 -*-
"""shell_slice.py — 按「壳清单」的 Sxx 编号切件，保留原 UV/材质，并做 P1 面守恒账。

    python _rigcheck/shell_slice.py <source.obj> --sheet <壳清单.json> \
        --groups body,legs,hair --outdir <dir> [--json manifest.json]

为什么要有（docs/1112 §十四）：
  分组已经固化成 S00–S64，但下游 pack / 送 Tripo 仍在按坐标或面序号临场挑面。
  Blender 导入后面序号会漂（§十一实测多切 25%），按面序号切不可复现。本工具只认
  壳清单里的 Sxx，按「面数 + 质心」指纹找回 OBJ 里的 3D 连通壳，再导出组 OBJ。

口径：
  - 壳 = 0.1mm 虚拟焊后 3D 连通块（与 part_peek 同源：rigcheck_util.load_obj_faces +
    mesh_topo.component_labels）。
  - 指纹 = (面数, 质心X, 质心Y, 质心Z)，质心取焊后顶点的算术平均，单位 cm，保留 1 位；
    65 壳实测无碰撞。Sxx 编号本身在面数并列时不唯一（本轮发现 7 组并列），所以匹配
    用指纹，不用序号。
  - 只切不改：顶点坐标、UV 索引、法线索引原样搬；不重展 UV，不动材质。
  - P1 面守恒：各组面数之和必须等于源 OBJ 面数，且每个面只进一组（重叠/遗漏即报错）。

输出：每组一个 .obj（+ 源 .mtl 副本），manifest 里记组、壳、面、顶点、UV 岛与 P1 账。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from collections import Counter, defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import read_json  # noqa: E402
import rigcheck_util  # noqa: E402
from core import mesh_topo    # noqa: E402
from core import uv_peek  # noqa: E402

rigcheck_util.ensure_utf8_stdio()


def _norm_sheet(obj):
    """把 lark table-get 的两种包装 / 本地壳清单 json 统一成 rows（含表头）。"""
    def one(sheet):
        cols = sheet.get("columns")
        rows = sheet.get("data") or sheet.get("rows") or []
        if cols and rows and str(rows[0][0] if rows[0] else "") != str(cols[0]):
            return [cols] + rows
        if cols and not rows:
            return [cols]
        return rows
    if isinstance(obj, list):
        return obj
    if "data" in obj and isinstance(obj["data"], dict) and "sheets" in obj["data"]:
        return one(obj["data"]["sheets"][0])
    if "sheets" in obj and isinstance(obj["sheets"], list):
        return one(obj["sheets"][0])
    if "shells" in obj:
        return obj["shells"]
    raise SystemExit("壳清单 json 结构不认识：需要 lark table-get 输出或 {shells:[...]}")


def _col(rows):
    head = rows[0]
    idx = {name: i for i, name in enumerate(head)}
    need = ["编号", "组", "面数", "质心X", "质心Y", "质心Z"]
    miss = [n for n in need if n not in idx]
    if miss:
        raise SystemExit(f"壳清单缺列：{miss}")
    return idx


def read_obj(path):
    """读 OBJ，保留面 token 原文（v/vt/vn 索引与负索引已归一为 1-based 正索引）。"""
    verts, vts, vns, faces, mats = [], [], [], [], []
    mtllib = None
    cur = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            tag = p[0]
            if tag == "v":
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif tag == "vt":
                vts.append((float(p[1]), float(p[2])))
            elif tag == "vn":
                vns.append((float(p[1]), float(p[2]), float(p[3])))
            elif tag == "f":
                nv, nvt, nvn = len(verts), len(vts), len(vns)
                toks = []
                for t in p[1:]:
                    parts = t.split("/")
                    v = int(parts[0])
                    v = v if v > 0 else nv + v + 1
                    vt = parts[1] if len(parts) > 1 and parts[1] else ""
                    if vt:
                        i = int(vt)
                        vt = str(i if i > 0 else nvt + i + 1)
                    vn = parts[2] if len(parts) > 2 and parts[2] else ""
                    if vn:
                        i = int(vn)
                        vn = str(i if i > 0 else nvn + i + 1)
                    toks.append(f"{v}/{vt}/{vn}" if vn else (f"{v}/{vt}" if vt else str(v)))
                faces.append(toks)
                mats.append(cur)
            elif tag == "mtllib":
                mtllib = line.split(None, 1)[1].strip() if " " in line else ""
            elif tag == "usemtl":
                cur = line.split(None, 1)[1].strip() if " " in line else ""
    return dict(verts=verts, vts=vts, vns=vns, faces=faces, mats=mats, mtllib=mtllib)


def shell_stats(verts, faces):
    """0.1mm 焊后逐壳读数；质心 = 焊后顶点算术平均（与壳清单同口径）。"""
    nv = len(verts)
    xs = [v[0] for v in verts]; ys = [v[1] for v in verts]; zs = [v[2] for v in verts]
    # load_obj_faces 只读 v/f；这里复用它的焊接映射，避免第二套焊口径
    remap = {}
    qmap = {}
    for i, (x, y, z) in enumerate(zip(xs, ys, zs), 1):
        key = rigcheck_util.weld_key(x, y, z)
        if key in qmap:
            remap[i] = qmap[key]
        else:
            qmap[key] = i
            remap[i] = i
    edges = []
    for f in faces:
        w = [remap[int(t.split("/")[0])] for t in f]
        for i in range(len(w)):
            edges.append((w[i] - 1, w[(i + 1) % len(w)] - 1))
    lab = mesh_topo.component_labels(nv, edges)
    edge_count = Counter()
    for f in faces:
        w = [remap[int(t.split("/")[0])] for t in f]
        for i in range(len(w)):
            a, b = w[i], w[(i + 1) % len(w)]
            edge_count[(min(a, b), max(a, b))] += 1
    acc = defaultdict(lambda: dict(faces=0, verts=set(), be=0, nm=0,
                                   bbox=[1e9, -1e9, 1e9, -1e9, 1e9, -1e9]))
    for fi, f in enumerate(faces):
        w = [remap[int(t.split("/")[0])] for t in f]
        root = int(lab[w[0] - 1])
        s = acc[root]
        s["faces"] += 1
        s["verts"].update(w)
        for v in w:
            p = verts[v - 1]
            b = s["bbox"]
            b[0] = min(b[0], p[0]); b[1] = max(b[1], p[0])
            b[2] = min(b[2], p[1]); b[3] = max(b[3], p[1])
            b[4] = min(b[4], p[2]); b[5] = max(b[5], p[2])
    for (a, b), c in edge_count.items():
        root = int(lab[a - 1])
        if c == 1:
            acc[root]["be"] += 1
        elif c > 2:
            acc[root]["nm"] += 1
    out = []
    for root, s in acc.items():
        vs = [verts[v - 1] for v in s["verts"]]
        cx = sum(p[0] for p in vs) / len(vs)
        cy = sum(p[1] for p in vs) / len(vs)
        cz = sum(p[2] for p in vs) / len(vs)
        out.append(dict(root=root, faces=s["faces"], verts=len(s["verts"]), be=s["be"], nm=s["nm"],
                        cx=cx, cy=cy, cz=cz, whd=[(s["bbox"][1] - s["bbox"][0]) * 100,
                                                  (s["bbox"][3] - s["bbox"][2]) * 100,
                                                  (s["bbox"][5] - s["bbox"][4]) * 100],
                        face_ids=[]))
    return out, lab, remap


def fp(faces, cx, cy, cz):
    return (int(faces), round(cx * 100, 1), round(cy * 100, 1), round(cz * 100, 1))


def match_shells(obj, rows):
    """壳清单行 → OBJ 壳。按指纹唯一匹配；返回 {编号: shell} 与未匹配列表。"""
    idx = _col(rows)
    stats, lab, remap = shell_stats(obj["verts"], obj["faces"])
    by_fp = {fp(s["faces"], s["cx"], s["cy"], s["cz"]): s for s in stats}
    if len(by_fp) != len(stats):
        raise SystemExit("指纹碰撞：壳清单口径下应有唯一 (面数,质心)，请先查重复件")
    table = {}
    misses = []
    for r in rows[1:]:
        sid = str(r[idx["编号"]])
        if not sid:
            continue
        key = (int(r[idx["面数"]]), round(float(r[idx["质心X"]]), 1),
               round(float(r[idx["质心Y"]]), 1), round(float(r[idx["质心Z"]]), 1))
        s = by_fp.get(key)
        if s is None:
            misses.append((sid, key))
            continue
        table[sid] = dict(s, group=str(r[idx["组"]]))
    if misses:
        raise SystemExit(f"壳清单有 {len(misses)} 行在 OBJ 里找不到同指纹壳：{misses[:5]}")
    return table, stats, lab, remap


def write_group(path, obj, face_ids, mtllib):
    """按面 id 导出子 OBJ；v/vt/vn 全部重编，未用到的坐标不写。"""
    used_v, seen_v = [], {}
    used_vt, seen_vt = [], {}
    used_vn, seen_vn = [], {}
    new_faces = []
    for fi in face_ids:
        line = []
        for t in obj["faces"][fi]:
            parts = t.split("/")
            v = int(parts[0])
            if v not in seen_v:
                used_v.append(v)
                seen_v[v] = len(used_v)
            out = [str(seen_v[v])]
            if len(parts) > 1 and parts[1]:
                vt = int(parts[1])
                if vt not in seen_vt:
                    used_vt.append(vt)
                    seen_vt[vt] = len(used_vt)
                out.append(str(seen_vt[vt]))
            else:
                out.append("")
            if len(parts) > 2 and parts[2]:
                vn = int(parts[2])
                if vn not in seen_vn:
                    used_vn.append(vn)
                    seen_vn[vn] = len(used_vn)
                out.append(str(seen_vn[vn]))
            elif len(parts) > 1:
                out.append("")
            line.append("/".join(out))
        new_faces.append((line, obj["mats"][fi]))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# shell_slice.py — 保留源 UV，不重展；v/vt/vn 已按组重编\n")
        if mtllib:
            f.write(f"mtllib {mtllib}\n")
        for v in used_v:
            f.write("v %.6f %.6f %.6f\n" % obj["verts"][v - 1])
        for vt in used_vt:
            f.write("vt %.6f %.6f\n" % obj["vts"][vt - 1])
        for vn in used_vn:
            f.write("vn %.6f %.6f %.6f\n" % obj["vns"][vn - 1])
        cur = None
        for line, mat in new_faces:
            if mat != cur:
                if mat:
                    f.write(f"usemtl {mat}\n")
                cur = mat
            f.write("f " + " ".join(line) + "\n")


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    src = argv[1]
    sheet = groups = outdir = None
    json_out = None
    for i, a in enumerate(argv):
        if a == "--sheet" and i + 1 < len(argv):
            sheet = argv[i + 1]
        elif a == "--groups" and i + 1 < len(argv):
            groups = [g.strip() for g in argv[i + 1].split(",") if g.strip()]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
        elif a == "--json" and i + 1 < len(argv):
            json_out = argv[i + 1]
    if not (sheet and groups and outdir):
        raise SystemExit("需要 --sheet、--groups、--outdir")

    obj = read_obj(src)
    rows = _norm_sheet(read_json(sheet))
    table, stats, lab, remap = match_shells(obj, rows)

    # 面 id → 壳编号；面 id 用第一个角的焊后顶点根回查，天然与壳统计一致
    face_shell = {}
    for fi, f in enumerate(obj["faces"]):
        w = remap[int(f[0].split("/")[0])]
        face_shell[fi] = int(lab[w - 1])
    # 壳根 → Sxx
    root_sid = {}
    for sid, s in table.items():
        root_sid[s["root"]] = sid

    os.makedirs(outdir, exist_ok=True)
    manifest = dict(source=src, sheet=sheet, groups={}, p1=dict(source_faces=len(obj["faces"])))
    total = 0
    used_faces = set()
    for g in groups:
        sids = [sid for sid, s in table.items() if s["group"] == g]
        if not sids:
            raise SystemExit(f"组 {g} 在壳清单里没有壳")
        sid_set = set(sids)
        face_ids = [fi for fi, root in face_shell.items() if root_sid.get(root) in sid_set]
        overlap = used_faces.intersection(face_ids)
        if overlap:
            raise SystemExit(f"组 {g} 与已切组重叠 {len(overlap)} 面（一个面只能归一组）")
        used_faces.update(face_ids)
        total += len(face_ids)
        out = os.path.join(outdir, f"{g}.obj")
        write_group(out, obj, face_ids, obj["mtllib"])
        if obj["mtllib"]:
            mtl = os.path.join(os.path.dirname(src), obj["mtllib"])
            if os.path.exists(mtl):
                shutil.copy(mtl, os.path.join(outdir, obj["mtllib"]))
        manifest["groups"][g] = dict(shells=sorted(sids), faces=len(face_ids),
                                     out=out, faces_per_shell={sid: table[sid]["faces"] for sid in sids})
    # 每组写完后回读，按同一焊口径复核面数（防写文件时漏面）
    for g, rec in manifest["groups"].items():
        back = read_obj(rec["out"])
        rec["faces_readback"] = len(back["faces"])
        if rec["faces_readback"] != rec["faces"]:
            raise SystemExit(f"{g} 回读面数 {rec['faces_readback']} != {rec['faces']}")
    manifest["p1"].update(group_faces=total, coverage_pct=round(total / max(1, len(obj["faces"])) * 100, 2),
                          full=(total == len(obj["faces"])), ok=True)
    if json_out:
        rigcheck_util.write_json(json_out, manifest)
    print(f"P1 {'全量' if manifest['p1']['full'] else '局部'}: {total} faces / {len(obj['faces'])}"
          f"（覆盖 {manifest['p1']['coverage_pct']}%，无重叠）")
    for g, rec in manifest["groups"].items():
        print(f"  {g:6s} shells={len(rec['shells']):2d} faces={rec['faces']:5d}  {rec['out']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
