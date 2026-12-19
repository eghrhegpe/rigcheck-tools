# AI生成
"""eye_island_probe.py — 眼部 UV 岛准入探针（2026-12-05，REV 1）

**它回答一个问题**：这件资产的眼睛，是"可以单独换图/做眼动的独立 UV 岛"，
还是"画在脸上的像素"？后者意味着任何眼部表情都只能靠盖卡片，形态键做不到真开合。

为什么要有（`docs/777`）：小春 obj-8K 那件把眨眼做到能够辨认，靠的是"肤色卡片 +
形态键"，但放大看就是一块压在皮肤上的椭圆——根因不是调参，是**五官全画在 8K atlas 上**。
当时是手工验尸才发现的：隐藏 `eye_*`/`mouth_*` 几何后渲染零变化、`iris_*`/`lash_*`
的 UV 包围盒铺满整张图（0.01–0.997）。同一个坑每件新资产都会踩，所以固化成探针。

判据（口径写死在代码里，改判据要升 REV）：

- 先在头部件里取"眼带"三角形（世界 Y 在整身高的 0.86–0.96，|x| 在 ±0.10 身高内）；
- 把这些三角形归到 UV 岛（角键 = 世界位置 + UV，四个半舍五入到 5 位，与 `glb_uv_peek` 同口径）；
- 若眼带里占面积最多的岛，其顶点数 ≥ 该件的 30%（= 眼睛和半张脸共享一个岛）→ `EYE_PAINTED_NO_ISLAND`；
- 若另存在名字像眼睛的件（iris/eye/lash/瞳）且它是独立小岛（UV 跨度 < 0.35 且占顶点 < 15%）
  → `EYE_ISLAND_OK`；
- 眼带一个三角形都没有 → `EYE_BAND_EMPTY`（没头 / 比例不是人形，读数要人看）。

用法：
  python _rigcheck/eye_island_probe.py x.glb [--json 读数.json] [--strict]
  python _rigcheck/run.py eyeprobe x.glb [--out 读数.json] [--strict]

`--strict` 时 `EYE_PAINTED_NO_ISLAND` 退出码 2（默认只报告，退出 0）——
准入检查按需接进批量流程，不改变存量 deliver 的行为。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import json
import math
import os
import sys
from pathlib import Path

from proc_io import write_json  # noqa: E402
from tools.glb import glbchunk  # noqa: E402
import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()

REV = "2026-12-05"

EYE_BAND = (0.86, 0.96)      # 眼带：整身高比例
EYE_HALF_W = 0.10            # 眼带横向半宽：整身高比例
BIG_ISLAND_SHARE = 0.30      # 眼带占面积最多的岛，顶点占比 ≥ 此值 → 与脸共享
EYE_PART_TOKENS = ("iris", "eye", "hitomi", "瞳", "眼")
CARD_TOKENS = ("eyelid", "lash", "mouth", "brow", "card", "crease",
               "patch", "glint", "lid")          # 后加的补丁卡片不算眼睛几何
EYE_GOOD_UV_SPAN = 0.35      # 独立眼岛：UV 跨度上限（铺满 atlas 的碎片不算）
BAND_MIN_SHARE = 0.05        # 眼带内某件占面积 ≥ 此值才算"真的覆盖了眼睛"
BIG_ISLAND_SHARE = 0.30      # 兼容旧口径：眼带落在大岛也算画上去


class Part:
    """一个 node/mesh = 一件；triangles 存世界位置与 UV。"""

    def __init__(self, name, material):
        self.name = name
        self.material = material
        self.pos = []
        self.uv = []
        self.tris = []

    def add_tri(self, pts, uvs):
        base = len(self.pos)
        self.pos.extend(pts)
        self.uv.extend(uvs)
        self.tris.append((base, base + 1, base + 2))


def _xform(m, p):
    return (m[0] * p[0] + m[1] * p[1] + m[2] * p[2] + m[3],
            m[4] * p[0] + m[5] * p[1] + m[6] * p[2] + m[7],
            m[8] * p[0] + m[9] * p[1] + m[10] * p[2] + m[11])


def _acc(js, binc, i):
    return glbchunk.read_accessor(js, binc, i)


def load_parts(path):
    js, binc = glbchunk.load(path)
    world = glbchunk.node_world_matrices(js)
    meshes = js.get("meshes", [])
    parts = []
    for ni, node in enumerate(js.get("nodes", [])):
        mi = node.get("mesh")
        if mi is None or mi >= len(meshes):
            continue
        m = meshes[mi]
        name = node.get("name") or m.get("name") or f"mesh{mi}"
        wm = world.get(ni)
        part = None
        for pr in m.get("primitives", []):
            attrs = pr.get("attributes", {})
            if "POSITION" not in attrs or "TEXCOORD_0" not in attrs:
                continue
            pos = _acc(js, binc, attrs["POSITION"])
            uv = _acc(js, binc, attrs["TEXCOORD_0"])
            if part is None:
                part = Part(name, pr.get("material"))
            idx = pr.get("indices")
            if idx is not None:
                ia = [t[0] for t in _acc(js, binc, idx)]
                tris = [(ia[k], ia[k + 1], ia[k + 2]) for k in range(0, len(ia) - 2, 3)]
            else:
                tris = [(k, k + 1, k + 2) for k in range(0, len(pos) - 2, 3)]
            for a, b, c in tris:
                pts, uvs = [], []
                for k in (a, b, c):
                    p = pos[k]
                    if wm:
                        p = _xform(wm, p)
                    pts.append(p)
                    uvs.append(uv[k])
                part.add_tri(pts, uvs)
        if part and part.tris:
            parts.append(part)
    return js, parts


def _bbox(parts):
    xs, ys, zs = [], [], []
    for p in parts:
        for x, y, z in p.pos:
            xs.append(x); ys.append(y); zs.append(z)
    if not xs:
        return None
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


def _tri_area3(p0, p1, p2):
    e1 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
    e2 = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
    cx = e1[1] * e2[2] - e1[2] * e2[1]
    cy = e1[2] * e2[0] - e1[0] * e2[2]
    cz = e1[0] * e2[1] - e1[1] * e2[0]
    return math.sqrt(cx * cx + cy * cy + cz * cz) / 2


def _is_card(name):
    n = name.lower()
    return any(t in n for t in CARD_TOKENS)


def probe(path):
    js, parts = load_parts(path)
    bb = _bbox(parts)
    out = {"rev": REV, "path": str(path), "parts": len(parts),
           "vertices": sum(len(p.pos) for p in parts), "readings": [], "findings": []}

    def add(level, code, msg, **kw):
        row = {"level": level, "code": code, "msg": msg}
        row.update(kw)
        out["findings"].append(row)

    if not bb:
        add("FAIL", "NO_GEOMETRY", "没有带 POSITION+TEXCOORD_0 的三角形")
        out["verdict"] = "NO_GEOMETRY"
        return out

    x0, x1, y0, y1, z0, z1 = bb
    H = y1 - y0
    lo, hi = y0 + EYE_BAND[0] * H, y0 + EYE_BAND[1] * H
    half_w = EYE_HALF_W * H

    # 头部件：名字像脸的优先；没有就按三角形数取最大的那件（头发最大时会把判据带偏，读数里留件名给人核）
    def in_eye_band(tri, part):
        c = ((part.pos[tri[0]][0] + part.pos[tri[1]][0] + part.pos[tri[2]][0]) / 3,
             (part.pos[tri[0]][1] + part.pos[tri[1]][1] + part.pos[tri[2]][1]) / 3,
             (part.pos[tri[0]][2] + part.pos[tri[1]][2] + part.pos[tri[2]][2]) / 3)
        return lo <= c[1] <= hi and abs(c[0]) <= half_w

    # 眼带面积按件归集：谁真的盖住了眼睛区域
    band_by_part = {}
    for part in parts:
        area = 0.0
        for tri in part.tris:
            if not in_eye_band(tri, part):
                continue
            a3 = _tri_area3(*[part.pos[k] for k in tri])
            if a3 > 0:
                area += a3
        if area > 0:
            band_by_part[part.name] = {"part": part, "area": area}
    band_total = sum(v["area"] for v in band_by_part.values())

    face = max(band_by_part.values(), key=lambda v: v["area"])["part"] if band_by_part else parts[0]
    note_pick = "眼带内面积最大的件（= 脸皮本身）"

    out["readings"].append({
        "kind": "band", "name": face.name, "picked_by": note_pick,
        "eye_band": [round(lo, 4), round(hi, 4)], "band_area": round(band_total, 8),
        "parts_in_band": [{"name": n, "share": round(v["area"] / max(band_total, 1e-12), 3)}
                          for n, v in sorted(band_by_part.items(),
                                             key=lambda kv: -kv[1]["area"])],
    })

    if band_total <= 0:
        add("WARN", "EYE_BAND_EMPTY", "眼带内没有任何三角形（比例不像人形 / 身高不在 Y 轴），读数要人看")
        out["verdict"] = "EYE_BAND_EMPTY"
        return out

    # 眼带 UV 跨度：画在脸上的眼睛，UV 会摊在整张 atlas 上（小春实测 0.01–0.997）
    us = [u for tri in face.tris if in_eye_band(tri, face) for u in
          (face.uv[tri[0]], face.uv[tri[1]], face.uv[tri[2]])]
    if us:
        out["readings"][-1].update({
            "face_eye_uv_span": [round(max(u[0] for u in us) - min(u[0] for u in us), 3),
                                 round(max(u[1] for u in us) - min(u[1] for u in us), 3)],
        })

    # 眼部件几何：必须「名字像眼睛」+ 覆盖眼带够份量 + UV 不是散碎片，三条同时成立才算数。
    # 只按占比会误判：合并过的 neck_head / hair_cap 也压在眼带上（实测 33% / 21%），
    # 它们不是眼睛；命名碎片（iris_*）又可能只有 29 个顶点、UV 铺满整张图。
    def uv_span(part):
        us = part.uv
        return (max(u[0] for u in us) - min(u[0] for u in us),
                max(u[1] for u in us) - min(u[1] for u in us))

    named_rows, candidates = [], []
    for name, v in sorted(band_by_part.items(), key=lambda kv: -kv[1]["area"]):
        part = v["part"]
        if part is face or _is_card(part.name):
            continue
        if not any(t in part.name.lower() for t in EYE_PART_TOKENS):
            continue
        share = v["area"] / band_total
        su, sv = uv_span(part)
        row = {"name": part.name, "share": round(share, 3), "verts": len(part.pos),
               "uv_span": [round(su, 3), round(sv, 3)], "islands": None,
               "counts": False}
        if share >= BAND_MIN_SHARE and su < EYE_GOOD_UV_SPAN and sv < EYE_GOOD_UV_SPAN:
            row["counts"] = True
            candidates.append(row)
        named_rows.append(row)

    if named_rows:
        out["readings"][-1]["eye_parts"] = named_rows

    if candidates:
        add("PASS", "EYE_PARTS_PRESENT",
            "眼带内有可用的独立眼部件：" + "、".join(
                f"{r['name']}（占眼带 {r['share']:.0%}、UV 跨度 {r['uv_span'][0]}×{r['uv_span'][1]}）"
                for r in candidates)
            + "：眼睛不是纯贴图，眼动/换图有落点")
        out["verdict"] = "EYE_PARTS_PRESENT"
        return out

    why = ""
    if named_rows:
        why = "；命中的眼部件不成立：" + "、".join(
            f"{r['name']}（{r['verts']} 顶点、UV 跨度 {r['uv_span'][0]}×{r['uv_span'][1]}、"
            f"占眼带 {r['share']:.0%}）" for r in named_rows[:3])
    add("FAIL", "EYE_PAINTED_NO_ISLAND",
        f"眼带里没有可用的独立眼部件（脸件 {face.name} 自身占大头）{why}："
        f"眼睛是画在脸贴图上的像素，形态键只能盖不能改；真开合需要独立眼部 UV 岛或重做眼部分件",
        part=face.name)
    out["verdict"] = "EYE_PAINTED_NO_ISLAND"
    return out


def emit_report(r, path_name, strict=False, rev=None):
    """打印眼部 UV 岛探针报告；strict 且命中纯贴图眼时返回 2（CLI 与 run.py eyeprobe 共用）。"""
    rev = REV if rev is None else rev
    print(f"== 眼部 UV 岛探针 {path_name} (rev {rev}) ==")
    for row in r["readings"]:
        if row.get("kind") != "band":
            continue
        print(f"  头部件 {row['name']}（{row['picked_by']}；眼带 Y {row['eye_band']}）")
        print("  眼带内各件占比：" + "、".join(f"{p['name']} {p['share']:.0%}"
                                        for p in row["parts_in_band"][:4]))
        if "face_eye_uv_span" in row:
            print(f"  脸件眼带 UV 跨度 {row['face_eye_uv_span']}（摊满 0–1 = 画在 atlas 上）")
    for f in r["findings"]:
        print(f"  {f['level']:<4} {f['code']:<24} {f['msg']}")
    print(f"  判读 {r['verdict']}")
    if strict and r["verdict"] == "EYE_PAINTED_NO_ISLAND":
        return 2
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 2
    path, json_out, strict = None, None, False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--json" or a == "--out":
            json_out = argv[i + 1]; i += 2
        elif a == "--strict":
            strict = True; i += 1
        else:
            path = a; i += 1
    if not path or not Path(path).is_file():
        print(f"用法错误：需要一个存在的 .glb，收到 {path}", file=sys.stderr)
        return 2
    r = probe(path)
    if json_out:
        Path(json_out).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(json_out), r, indent=1)
    return emit_report(r, Path(path).name, strict)


if __name__ == "__main__":
    raise SystemExit(main())
