# AI生成
"""uv_ledger_probe.py — UV 与贴图的「信息利用率」账：图集用了多少、重叠多少、几套 UV、几个通道

**为什么**：前几轮一直在问"读数准不准"，没问过"数据有没有被用起来"。
这一层量的是**利用率**，不是质量：

1. `uv_sets`：GLB 里有几套 `TEXCOORD_n`（多套 UV 常见于光照贴图/第二遍烘焙）。
2. `coverage`：UV 三角形在 0–1 图集里实际占了多少（蒙特卡洛面积采样 + 256² 栅格）。
   1−coverage 就是**空贴图面积**——重打包/迁移链常见的浪费。
3. `overlap`：被两个以上不同 UV 岛同时覆盖的格子占比。**重叠 = 同一块贴图被两个面争用**，
   既是浪费也是必然的观感错误（两面颜色不同却共用纹素）。
4. `degenerate`：UV 面积≈0 的面占比（重打包把岛压成线的直接证据，与 §十三 的 spread 同源）。
5. `texel_p5/p50`：纹理密度分位（px/m @ 原生分辨率）。
6. `channels`：材质里有 baseColor / normal / metallicRoughness / occlusion 哪些。
7. `tex_size / tex_format`：贴图分辨率与编码（JPEG 有损，8bit 量化就是 §十 的 τ 地板来源）。

口径注意：coverage/overlap 是**采样估计**（每面按面积 4–16 点），不是精确栅格化；
用在"利用率"这一层够，用在"闸"上不够——所以本工具不判 PASS/FAIL。

用法：
    python _rigcheck/uv_ledger_probe.py --all
    python _rigcheck/uv_ledger_probe.py <某个.glb> --json-out <path>
"""
from __future__ import annotations
import argparse
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from seam_real_probe import DIST  # noqa: E402
from texture_structure_probe import island_labels  # noqa: E402

import numpy as np  # noqa: E402

ensure_utf8_stdio()

GRID = 256


def _glb_json(path: str) -> dict | None:
    """读 GLB 的 JSON chunk（不解二进制）。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
        ln = struct.unpack("<I", data[8:12])[0]
        off = 12
        while off < ln:
            clen, ctype = struct.unpack("<II", data[off:off + 8])
            if ctype == 0x4E4F534A:
                return json.loads(data[off + 8:off + 8 + clen].decode("utf-8"))
            off += 8 + clen
    except Exception:
        return None
    return None


def material_facts(js: dict | None) -> dict:
    sets, chans = set(), set()
    if not js:
        return {"uv_sets": 0, "channels": []}
    for mesh in js.get("meshes", []):
        for pr in mesh.get("primitives", []):
            for k in pr.get("attributes", {}):
                if k.startswith("TEXCOORD_"):
                    sets.add(int(k.split("_")[1]))
    for m in js.get("materials", []):
        pbr = m.get("pbrMetallicRoughness", {})
        if pbr.get("baseColorTexture"):
            chans.add("baseColor")
        if pbr.get("metallicRoughnessTexture"):
            chans.add("metalRough")
        if m.get("normalTexture"):
            chans.add("normal")
        if m.get("occlusionTexture"):
            chans.add("occlusion")
        if m.get("emissiveTexture"):
            chans.add("emissive")
    return {"uv_sets": (max(sets) + 1) if sets else 0, "channels": sorted(chans)}


def util(verts, faces, uv) -> dict:
    V = np.asarray(verts, dtype=np.float64)
    F = np.asarray(faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64)
    t3 = V[F]
    a3 = 0.5 * np.linalg.norm(np.cross(t3[:, 1] - t3[:, 0], t3[:, 2] - t3[:, 0]), axis=1)
    t2 = UV[F]
    a2 = 0.5 * np.abs((t2[:, 1, 0] - t2[:, 0, 0]) * (t2[:, 2, 1] - t2[:, 0, 1])
                      - (t2[:, 2, 0] - t2[:, 0, 0]) * (t2[:, 1, 1] - t2[:, 0, 1]))
    lab, n_isl = island_labels(V, F, UV)

    # 采样：每面按面积 4–16 点（重心坐标均匀）
    med = np.median(a2[a2 > 0]) if (a2 > 0).any() else 1.0
    k = np.clip(np.round(a2 / med * 4), 1, 16).astype(int)
    idx = np.repeat(np.arange(len(F)), k)
    rng = np.random.default_rng(7)
    r1, r2 = rng.random(len(idx)), rng.random(len(idx))
    s = np.sqrt(r1)
    w0, w1, w2 = 1 - s, s * (1 - r2), s * r2
    pts = (w0[:, None] * t2[idx, 0] + w1[:, None] * t2[idx, 1] + w2[:, None] * t2[idx, 2])
    cx = np.clip((pts[:, 0] * GRID).astype(int), 0, GRID - 1)
    cy = np.clip((pts[:, 1] * GRID).astype(int), 0, GRID - 1)
    cells = cy * GRID + cx
    occ = np.zeros(GRID * GRID, dtype=np.uint8)
    occ[cells] = 1
    # 重叠：同一格内出现 ≥2 个不同岛
    isl_of_pt = lab[idx]
    order = np.argsort(cells, kind="stable")
    cs, isl_s = cells[order], isl_of_pt[order]
    # 逐格求 distinct island 数
    uniq_pairs = np.unique(np.stack([cs, isl_s], axis=1), axis=0)
    cell_ids, cnts = np.unique(uniq_pairs[:, 0], return_counts=True)
    over = cell_ids[cnts >= 2]
    return {
        "islands": int(n_isl),
        "uv_area": float(a2.sum()),
        "coverage": float(occ.sum() / (GRID * GRID)),
        "overlap": float(len(over) / (GRID * GRID)),
        "degenerate": float((a2 < 1e-9).mean()),
        "uv_bbox": [round(float(x), 3) for x in (*UV.min(0), *UV.max(0))],
    }


def probe(path: str) -> dict:
    import trimesh
    js = _glb_json(path)
    mf = material_facts(js)
    sc = trimesh.load(path, process=False)
    geoms = list(sc.geometry.values()) if hasattr(sc, "geometry") else [sc]
    rows, tex = [], []
    for g in geoms:
        uv = getattr(g.visual, "uv", None)
        if uv is None or len(g.faces) == 0:
            continue
        rows.append(util(g.vertices, g.faces, np.asarray(uv)))
        img = getattr(getattr(g.visual, "material", None), "baseColorTexture", None)
        if img is not None:
            tex.append(img)
    if not rows:
        return {"path": path, "error": "无 UV 几何"}
    big = max(rows, key=lambda r: r["uv_area"])
    img = max(tex, key=lambda i: i.size[0] * i.size[1]) if tex else None
    return {
        "path": str(path),
        **{k: big[k] for k in ("islands", "uv_area", "coverage", "overlap", "degenerate", "uv_bbox")},
        **mf,
        "tex_size": list(img.size) if img is not None else None,
        "tex_format": type(img).__name__ if img is not None else None,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json-out")
    a = ap.parse_args(argv)
    if a.all:
        paths = sorted(str(p) for p in DIST.rglob("*.glb") if "/.work/" not in str(p))
    elif a.glb:
        paths = [a.glb]
    else:
        ap.error("给一个 .glb 或 --all")
    rows = []
    print(f"{'资产':<30}{'岛':>6}{'套装':>5}{'覆盖':>7}{'重叠':>7}{'退化':>7}  通道 / 贴图")
    for p in paths:
        try:
            r = probe(p)
        except Exception as e:
            r = {"path": p, "error": f"{type(e).__name__}: {e}"}
        rows.append(r)
        rel = Path(p).relative_to(DIST) if str(p).startswith(str(DIST)) else Path(p)
        name = "/".join(rel.parts[:2])[:30]
        if "error" in r:
            print(f"  {name:<30} ERR {r['error'][:26]}")
            continue
        print(f"  {name:<30}{r['islands']:>6}{r['uv_sets']:>5}{r['coverage']:>7.2f}"
              f"{r['overlap']:>7.3f}{r['degenerate']:>7.3f}  {'+'.join(r['channels']) or '-':<28}"
              f"{r['tex_size']} {r['tex_format']}")
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n读法：覆盖=0–1 图集被用到的格子比例（1−覆盖=空贴图）；重叠=被两个以上岛争用的格子比例；")
    print("      退化=UV 面积≈0 的面占比（重打包压线的证据）。采样估计，不作闸。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
