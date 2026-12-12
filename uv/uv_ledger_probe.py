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

口径注意（两条，都是本轮真数据逼出来的）：
- **拆件（`*_split.glb`）的 coverage 无意义**：拆件共用整张图集，coverage 反映的是"这一块占整图的比例"，
  不是浪费。所以 `--waste` 排除拆件（按 `split_parts` 目录名与 `_split` 尾名）。
- coverage/overlap 是**采样估计**（每面按面积 4–16 点），不是精确栅格化；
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

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from seam.seam_real_probe import DIST  # noqa: E402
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
    # 岛级密度（px/m）：a2/a3 是"每 m² 占多少 UV 单位²"，乘边长才是 px/m。
    # 全局密度会掩盖局部——8K 件全身平均 6255 px/m，脸上那块岛可能只有 1500。
    isl_a2 = np.bincount(lab, weights=a2, minlength=n_isl)
    isl_a3 = np.bincount(lab, weights=a3, minlength=n_isl)
    ok = isl_a3 > 0
    isl_ratio = np.where(ok, isl_a2 / np.maximum(isl_a3, 1e-12), 0.0)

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
        # 两个口径必须分开：几何 UV 面积（真实占用）vs 栅格占用（含岛边界膨胀）。
        # 岛越多，周长越大，256² 栅格会把每个岛的边界各算一格 → 最多虚高 0.27（莲重打包件实测）。
        "coverage": float(occ.sum() / (GRID * GRID)),
        "coverage_geo": float(min(a2.sum(), 1.0)),
        "grid_inflation": float(occ.sum() / (GRID * GRID) - min(a2.sum(), 1.0)),
        "overlap": float(len(over) / (GRID * GRID)),
        "degenerate": float((a2 < 1e-9).mean()),
        "_isl_ratio": isl_ratio[ok],
        "_isl_w": isl_a3[ok],
        "uv_bbox": [round(float(x), 3) for x in (*UV.min(0), *UV.max(0))],
    }


def detail_ladder(img, steps: int = 3) -> list[dict]:
    """贴图细节阶梯：逐档减半再放回，量"这一档里到底还有多少信息"（8bit DN 的 RMS）。

    读法：RMS ≤ JPEG 自身噪声（q≈90 时 1–2 DN）→ 这一档的信息在编码噪声底下，砍掉看不见。
    这是"降档是否有损"唯一能不靠推理的实测口径——但它只说明"看不见"，不说明"更好看"。
    """
    from PIL import Image
    a = np.asarray(img.convert("RGB"), dtype=np.float32)
    out = []
    for i in range(1, steps + 1):
        w = max(1, a.shape[1] // (2 ** i))
        small = img.convert("RGB").resize((w, w), Image.BOX)
        back = np.asarray(small.resize((a.shape[1], a.shape[0]), Image.BILINEAR), dtype=np.float32)
        rms = float(np.sqrt(np.mean((a - back) ** 2)))
        out.append({"factor": 2 ** i, "size": w, "rms_dn": round(rms, 2),
                    "p99_dn": round(float(np.percentile(np.abs(a - back), 99)), 1)})
    return out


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
    isl_ratio = big.pop("_isl_ratio")
    isl_w = big.pop("_isl_w")
    img = max(tex, key=lambda i: i.size[0] * i.size[1]) if tex else None
    w_h = list(img.size) if img is not None else None
    # 有效分辨率：把"只有 45% 被用到"折回边长，得到这张贴图**实际承载**的像素尺度
    eff_px = round(w_h[0] * big["coverage_geo"] ** 0.5) if w_h else None
    area_m2 = float(sum(g.area for g in geoms))
    starved = {}
    if w_h and len(isl_ratio) > 10:
        dens_isl = w_h[0] * np.sqrt(isl_ratio)
        # 按 3D 面积加权：不加权的话 p5 会被一堆 0.0001 m² 的碎岛（袖口、扣子）主导
        wts = isl_w
        order = np.argsort(dens_isl)
        cum = np.cumsum(wts[order]) / wts.sum()
        d_p5, d_p50, d_p95 = (round(float(dens_isl[order][np.searchsorted(cum, q / 100)]))
                              for q in (5, 50, 95))
        # 欠密度"体表面积"占比：比 p5 直观——"有 X% 的身体低于该预置要求"
        import viewing_conditions as vc
        for pr in ("full_1440", "close_1440", "hud_1080"):
            need = vc.px_per_m(pr)
            starved[pr] = round(float(wts[dens_isl < need].sum() / wts.sum()), 3)
    else:
        d_p5 = d_p50 = d_p95 = None
    dens = round(w_h[0] * (big["coverage_geo"] / area_m2) ** 0.5) if (w_h and area_m2 > 0) else None
    waste_m = round(w_h[0] * w_h[1] * (1 - big["coverage_geo"]) / 1e6, 1) if w_h else None
    return {
        "path": str(path),
        **{k: big[k] for k in ("islands", "uv_area", "coverage", "coverage_geo", "grid_inflation",
                               "overlap", "degenerate", "uv_bbox")},
        **mf,
        "tex_size": w_h,
        "tex_format": type(img).__name__ if img is not None else None,
        "effective_px": eff_px,
        "waste_mtexel": waste_m,
        "surface_area_m2": round(area_m2, 3),
        "texel_density": dens,
        "density_p5": d_p5,
        "density_p50": d_p50,
        "density_p95": d_p95,
        "starved_frac": starved,
    }


def quadrant(verdict: str, dn_per_cm: float, flat_area: float) -> str:
    """密度 × 内容 四象限：别动 / 可降档 / 值得升档 / 先重画。"""
    ok = verdict != "LOW"
    empty = flat_area >= 0.25 or dn_per_cm < 8
    if ok and empty:
        return "别动"
    if ok:
        return "可降档"
    if dn_per_cm >= 15 and flat_area < 0.2:
        return "值得升档"
    return "先重画"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json-out")
    ap.add_argument("--waste", action="store_true", help="按空贴图像素排出降档候选")
    ap.add_argument("--content", action="store_true",
                    help="给 --plan 表加内容能量轴（DN/cm、平涂面积）与四象限判词")
    ap.add_argument("--plan", nargs="?", const="full_1440", help="按观看条件给出「降到哪一档为止」")
    ap.add_argument("--ladder", action="store_true", help="贴图细节阶梯：逐档减半的 RMS（单文件）")
    ap.add_argument("--usage", nargs="?", const="full_1440",
                    help="按使用方式登记给降档建议（未登记一律不降，fail-closed）")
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
    if a.ladder:
        import trimesh
        sc = trimesh.load(paths[0], process=False)
        imgs = [getattr(getattr(g.visual, "material", None), "baseColorTexture", None)
                for g in sc.geometry.values()]
        img = max([i for i in imgs if i is not None], key=lambda i: i.size[0] * i.size[1])
        print(f"\n细节阶梯 {Path(paths[0]).name}  原生 {img.size[0]}²")
        for row in detail_ladder(img):
            print(f"  降到 {row['size']}²（÷{row['factor']}）  RMS {row['rms_dn']:>5.2f} DN   p99 {row['p99_dn']:>5.1f}")
        print("  参考：JPEG q90 自身噪声约 1–2 DN；RMS 在这条线以下 = 该档信息在编码噪声底下。")
    if a.usage:
        import viewing_conditions as vc
        uc = vc.load_usage()
        print(f"\n使用方式登记（默认 {uc['_default']['usage']}）：{a.usage} 预置要求 {vc.px_per_m(a.usage):.0f} px/m")
        print(f"  {'资产':<30}{'使用方式':>12}{'现档':>7}{'建议档':>8}{'可省texelM':>11}{'可省MB':>9}")
        tot_m = tot_tex = 0.0
        for r in sorted([x for x in rows if "error" not in x and x.get("texel_density")
                         and "_split" not in Path(x["path"]).stem],
                        key=lambda x: -x["waste_mtexel"]):
            rel = "/".join(Path(r["path"]).relative_to(DIST).parts[:2])[:30]
            u = vc.usage_for(r["path"], uc)
            sug = vc.plan(r["tex_size"][0], r["coverage_geo"], r["surface_area_m2"], a.usage,
                          usage="minify_only")["can_drop_to"]
            sug = sug or r["tex_size"][0]
            saved_tex = (r["tex_size"][0] ** 2 - sug ** 2) / 1e6
            note = "" if vc.can_downgrade(u) else "  ←未登记/需1:1"
            if sug < r["tex_size"][0]:
                tot_m += saved_tex * 4
                tot_tex += saved_tex
            print(f"  {rel:<30}{u:>12}{r['tex_size'][0]:>7}{sug:>8}{saved_tex:>11.1f}"
                  f"{saved_tex*4:>9.1f}{note}")
        reg = sum(1 for _ in (uc.get("assets") or {}))
        print(f"\n若全部登记为 minify_only：可省 {tot_tex:.1f} M texel / ≈{tot_m:.0f} MB；"
              f"当前已登记 {reg} 件 → 实际可省 0（fail-closed）。")
        print("  注：未登记的代价是显存，误登记的代价是删掉的信息——后者删了就回不来，所以默认不降。")
    if a.plan:
        import viewing_conditions as vc
        ce = None
        if a.content:
            import content_energy_probe as ce
        print(f"\n观看条件 {a.plan}：要求 {vc.px_per_m(a.plan):.0f} px/m\n"
              f"{'资产':<30}{'面积':>7}{'密度px/m':>10}{'需边长':>8}{'判词':>6}{'p5岛密度':>8}{'判':>4}{'可降到':>8}"
              + (f"{'DN/cm':>7}{'象限':>8}" if ce else ""))
        for r in sorted([x for x in rows if "error" not in x and x.get("texel_density")
                         and "_split" not in Path(x["path"]).stem], key=lambda x: x["texel_density"]):
            rel = "/".join(Path(r["path"]).relative_to(DIST).parts[:2])[:30]
            st = (r.get("starved_frac") or {}).get(a.plan)
            pl = vc.plan(r["tex_size"][0], r["coverage_geo"], r["surface_area_m2"], a.plan,
                         usage=vc.usage_for(r["path"]), starved_frac=st)
            st = (r.get("starved_frac") or {}).get(a.plan)
            p5 = r.get("density_p5")
            p5v = "—"
            if p5:
                need = vc.px_per_m(a.plan)
                p5v = "OK" if p5 >= need else "LOW"
            if pl["can_drop_to"]:
                tail = str(pl["can_drop_to"])
            elif pl.get("blocked_by_usage"):
                tail = "不可降*"
            else:
                tail = f"升{pl['upgrade_to']}"
            mark = " ←低" if pl["verdict"] == "LOW" else ""
            extra = ""
            if ce is not None:
                cm = ce.measure(r["path"])
                if cm:
                    dn, flat = cm["dn_per_cm_p50"], cm["flat_area"]
                    q = quadrant(pl["verdict"], dn, flat)
                    extra = f"{dn:>7.1f}{q:>8}"
            print(f"  {rel:<30}{r['surface_area_m2']:>7.2f}{r['texel_density']:>10}"
                  f"{pl['required_tex']:>8}{pl['verdict']:>6}{p5 or 0:>7}{p5v:>5}"
                  f"{(str(round(st*100))+'%') if st is not None else '—':>7}{tail:>9}{mark}{extra}")
        print("\n读法：判词 LOW=该预置下密度不足（有效边长够不够由密度算，不看 coverage）；")
        print("      可降到=保住该预置密度的最大档位（不是「无损」，是「够看」）；升N=现档不够，该预置需升到 N。")
        if ce:
            print("      象限=密度判词 × 内容能量（DN/cm、平涂面积）：别动=密度够且内容空；可降档=密度够且内容密；"
                  "值得升档=密度不够但内容密；先重画=又不够又空。")
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.waste:
        # 拆件共用整图集：coverage 反映的是"这一块占整张图的比例"，不是浪费，排除
        good = [r for r in rows if "error" not in r and r.get("waste_mtexel") is not None
                and "split_parts" not in r["path"] and "_split" not in Path(r["path"]).stem]
        print(f"\n{'资产':<30}{'贴图':>10}{'覆盖':>7}{'有效边长':>10}{'空像素 M':>10}")
        for r in sorted(good, key=lambda r: -r["waste_mtexel"]):
            rel = "/".join(Path(r["path"]).relative_to(DIST).parts[:2])[:30]
            flag = " ←降档" if (r["coverage_geo"] < 0.60 and r["tex_size"][0] >= 2048) else ""
            print(f"  {rel:<30}{str(r['tex_size'][0])+'²':>10}{r['coverage']:>7.2f}"
                  f"{r['effective_px']:>10}{r['waste_mtexel']:>10.1f}{flag}")
        print(f"\n空像素合计 {sum(r['waste_mtexel'] for r in good):.1f} M texel（RGBA8 ≈ "
              f"{sum(r['waste_mtexel'] for r in good)*4:.0f} MB 显存空转）")
    print("\n读法：覆盖=0–1 图集被用到的格子比例（1−覆盖=空贴图）；重叠=被两个以上岛争用的格子比例；")
    print("      退化=UV 面积≈0 的面占比（重打包压线的证据）。采样估计，不作闸。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
