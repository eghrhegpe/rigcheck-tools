# AI生成
"""seam_real_probe.py — 真资产缝颜色差实测：把合成件里的 τ 与零缝分布换成真数

**做什么**：读 GLB 的 UV 与 baseColorTexture，按 CGF 口径（沿缝两侧取边中点、双线性采样、
算 RGB 欧氏距离）给每条 UV 缝打分，再用**稳健零分布**（同资产全部缝分数的 median / 1.4826·MAD）
把分数换成 z。输出每件资产：缝数、median、MAD、p95、z>3 条数、纹理内容差 τ、UV↔贴图约定、一致率。

**为什么不用 Blender**：缝判定只依赖 UV + 贴图，不依赖骨骼；trimesh 读 GLB 足够，
把标定从"必须开 Blender 的 D2"里拆出来，先跑一轮真数。

**零缝分布怎么取**（§八 的第三号参数）：默认 **全资产稳健估计**——median/MAD，
假设绝大多数缝无缺陷（污染 <50%）。它比"挑几条看起来干净的缝"更稳，但若近半缝都有缺陷，
median 会被污染；此时改用人工复核或分批标定。

**UV↔贴图约定**：glTF 的 v 轴方向、UDIM 偏移都可能让整表抬高一档。脚本对 4 种约定各算一遍，
取 median 最小者（多数缝理应连续），并记录"一致率"（分数 <0.02 的占比）。一致率 <0.5 的资产，
读数不可信，先查贴图/UV 映射。

用法：
    python _rigcheck/seam_real_probe.py --all --max-seams 2000
    python _rigcheck/seam_real_probe.py <某个.glb>
"""
from __future__ import annotations
import argparse
import glob
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from paths_hash import dist_path  # noqa: E402  成品区根唯一事实源

import numpy as np  # noqa: E402
from seam_index import seam_pairs_fast  # noqa: E402

ensure_utf8_stdio()

HERE = Path(__file__).parent
DIST = dist_path("")


def _tex(g, max_side: int = 0) -> np.ndarray | None:
    """取 baseColorTexture 成 float 数组。max_side>0 时按 JPEG draft 直接低分辨率解码。

    规模事实：8K JPEG 全解码 3.8s、峰值 float32 805MB；draft 到 2048 只需 0.23s。
    **注意**：`draft()` 就地改 trimesh 共享的那张 PIL 图（不可逆），所以同一进程内
    同一 GLB 不要先按 2048 读、再按原生读——第二次拿到的是 2048。
    但降采样会改读数（8K 全 vs 2048：τ 1.31e-3→3.92e-3、一致率 .62→.55），
    所以默认保持原生分辨率，只在显式 --max-tex 时降。
    """
    from PIL import Image as _Im
    mat = getattr(g.visual, "material", None)
    for attr in ("image", "baseColorTexture"):
        img = getattr(mat, attr, None) if mat is not None else None
        if img is None:
            continue
        if max_side and isinstance(img, _Im.Image) and max(img.size) > max_side:
            try:
                img.draft("RGB", (max_side, max_side))
            except (ValueError, AttributeError, RuntimeError):
                pass  # draft 不支持时靠下一行的 resize 兜底
            if max(img.size) > max_side:
                img = img.resize((max_side, max_side), _Im.BILINEAR)
        return np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    return None


def sample_bilinear(tex: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """向量化双线性采样；glTF 约定 v=0 在图像底部。"""
    h, w = tex.shape[:2]
    x = np.clip(u * (w - 1), 0, w - 1)
    y = np.clip((1.0 - v) * (h - 1), 0, h - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    return (tex[y0, x0] * (1 - fx) * (1 - fy) + tex[y0, x1] * fx * (1 - fy)
            + tex[y1, x0] * (1 - fx) * fy + tex[y1, x1] * fx * fy)


def texture_tau(tex: np.ndarray, n: int = 4000) -> float:
    """内容差 τ：纹理内部相邻像素差的中位数（0-1 强度）。"""
    rng = np.random.default_rng(7)
    h, w = tex.shape[:2]
    ys = rng.integers(0, h, n)
    xs = rng.integers(0, w - 1, n)
    d = np.abs(tex[ys, xs] - tex[ys, xs + 1]).mean(axis=1)
    return float(np.median(d))


def seam_pairs(verts, faces, uv, max_seams: int, rng) -> np.ndarray:
    """同一条 3D 边、两侧 UV 不同的边，两侧各取 UV 中点 → (n,4) = (ua, va, ub, vb)。"""
    pid: dict[tuple, int] = {}
    pkeys = np.empty(len(verts), dtype=np.int64)
    for i, p in enumerate(np.round(verts, 5)):
        k = tuple(p)
        if k not in pid:
            pid[k] = len(pid)
        pkeys[i] = pid[k]

    edges: dict[tuple[int, int], list[tuple[float, float, float, float]]] = {}
    for f in faces:
        for i0, i1 in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            a, b = int(pkeys[i0]), int(pkeys[i1])
            if a == b:
                continue
            u0, v0 = float(uv[i0][0]), float(uv[i0][1])
            u1, v1 = float(uv[i1][0]), float(uv[i1][1])
            if a <= b:
                edges.setdefault((a, b), []).append((u0, v0, u1, v1))
            else:
                edges.setdefault((b, a), []).append((u1, v1, u0, v0))

    pairs = [v for v in edges.values() if len(v) == 2]
    # 真缝：同一 3D 边两侧的 UV 段必须不同；相同段（含方向相反）是普通内部边，不是缝
    def _same_seg(a, b):
        s1 = sorted([(a[0], a[1]), (a[2], a[3])])
        s2 = sorted([(b[0], b[1]), (b[2], b[3])])
        return all(abs(x - y) < 1e-6 for x, y in zip(sum(s1, ()), sum(s2, ())))
    pairs = [p for p in pairs if not _same_seg(p[0], p[1])]
    if len(pairs) > max_seams:
        pairs = [pairs[i] for i in rng.choice(len(pairs), max_seams, replace=False)]
    if not pairs:
        return np.zeros((0, 4), dtype=np.float32)
    out = np.empty((len(pairs), 4), dtype=np.float32)
    for i, (a, b) in enumerate(pairs):
        out[i] = ((a[0] + a[2]) / 2, (a[1] + a[3]) / 2, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    return out


def score_pairs(pairs: np.ndarray, tex: np.ndarray, flip=(False, False)) -> np.ndarray:
    """两侧中点采样，RGB 欧氏距离；flip 可把 u/v 镜像后再采（试 UV 约定）。"""
    if pairs.size == 0:
        return np.zeros(0, dtype=np.float32)
    P = pairs.copy()
    if flip[0]:
        P[:, 0], P[:, 2] = 1.0 - pairs[:, 0], 1.0 - pairs[:, 2]
    if flip[1]:
        P[:, 1], P[:, 3] = 1.0 - pairs[:, 1], 1.0 - pairs[:, 3]
    c1 = sample_bilinear(tex, P[:, 0], P[:, 1])
    c2 = sample_bilinear(tex, P[:, 2], P[:, 3])
    return np.linalg.norm(c1 - c2, axis=1).astype(np.float32)


def probe(path: str, max_seams: int = 2000, max_tex: int = 0, timing: dict | None = None) -> dict:
    import time as _t
    import trimesh
    t0 = _t.time()
    sc = trimesh.load(path, process=False)
    geoms = list(sc.geometry.values()) if hasattr(sc, "geometry") else [sc]
    rng = np.random.default_rng(11)
    alls, taus, flips, faces_n = [], [], [], 0
    for g in geoms:
        if getattr(g.visual, "uv", None) is None or len(g.faces) == 0:
            continue
        t_tex = _t.time()
        tex = _tex(g, max_tex)
        if tex is None:
            continue
        faces_n += len(g.faces)
        taus.append(texture_tau(tex))
        tex_bytes = int(tex.nbytes)
        t_enum = _t.time()
        pairs = seam_pairs_fast(g.vertices, g.faces, np.asarray(g.visual.uv), max_seams, rng)
        best = None
        for flip in ((False, False), (True, False), (False, True), (True, True)):
            sc_ = score_pairs(pairs, tex, flip)
            if sc_.size and (best is None or np.median(sc_) < np.median(best[0])):
                best = (sc_, flip)
        if best:
            alls.append(best[0])
            flips.append(best[1])
        if timing is not None:
            timing["decode_ms"] = timing.get("decode_ms", 0) + (_t.time() - t_tex) * 1000
            timing["enum_ms"] = timing.get("enum_ms", 0) + (_t.time() - t_enum) * 1000
            timing["tex_mb"] = max(timing.get("tex_mb", 0), tex_bytes / 1e6)
    if timing is not None:
        timing["total_ms"] = (_t.time() - t0) * 1000
    s = np.concatenate(alls) if alls else np.zeros(0, dtype=np.float32)
    if s.size == 0:
        return {"path": path, "seams": 0}
    med = float(np.median(s))
    mad = float(np.median(np.abs(s - med)) * 1.4826)
    z = (s - med) / mad if mad > 0 else np.zeros_like(s)
    return {
        "path": str(path), "faces": faces_n, "seams": int(s.size),
        "median": med, "mad": mad, "p95": float(np.percentile(s, 95)),
        "max": float(s.max()), "z3": int((z > 3).sum()),
        "tau": float(np.median(taus)),
        "agree": float((s < 0.02).mean()),
        "flip": sorted({("u" if f[0] else "") + ("v" if f[1] else "") or "-" for f in flips}),
    }


def _work(args: tuple) -> dict:
    path, max_seams, max_tex, want_timing = args
    tm = {} if want_timing else None
    try:
        r = probe(path, max_seams, max_tex, tm)
        if tm:
            r["timing"] = tm
        return r
    except Exception as e:               # 单件失败不拖垮全表
        return {"path": path, "error": f"{type(e).__name__}: {e}"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-seams", type=int, default=2000)
    ap.add_argument("--max-tex", type=int, default=0,
                    help="贴图工作分辨率上限（0=原生）。8K 全解码 3.8s/805MB，draft 到 2048 为 0.23s，但读数会漂")
    ap.add_argument("--jobs", type=int, default=1, help="并行进程数；每进程峰值≈贴图 float 字节数，8K 原生约 0.8GB")
    ap.add_argument("--timing", action="store_true")
    ap.add_argument("--json-out")
    a = ap.parse_args()

    if a.all:
        paths = sorted(glob.glob(str(DIST / "**" / "*.glb"), recursive=True))
    elif a.glb:
        paths = [a.glb]
    else:
        ap.error("给一个 .glb 或 --all")

    tasks = [(p, a.max_seams, a.max_tex, a.timing) for p in paths]
    if a.jobs > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=a.jobs) as ex:
            rows = list(ex.map(_work, tasks))
    else:
        rows = [_work(t) for t in tasks]
    if a.json_out:
        Path(a.json_out).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(a.json_out), rows, indent=1)

    print("资产（相对路径）                                    面数    缝数  median   MAD    p95  z>3  τ(1e-3) 一致率 约定")
    for r in rows:
        name = str(r["path"]).replace(str(DIST.parent) + "/", "")
        if "error" in r:
            print(f"  {name[:50]:<50} ERR {r['error'][:36]}")
            continue
        print(f"  {name[:50]:<50} {r.get('faces',0):>7} {r.get('seams',0):>6}  "
              f"{r.get('median',0):.3f}  {r.get('mad',0):.4f} {r.get('p95',0):.3f} {r.get('z3',0):>4}  "
              f"{r.get('tau',0)*1000:7.2f}  {r.get('agree',0):5.2f}  {'/'.join(r.get('flip',['-']))}")
    if a.timing:
        tot = [r for r in rows if "timing" in r]
        if tot:
            print("\n耗时(ms)："
                  + "；".join(f"{Path(r['path']).stem[:14]} 总{r['timing']['total_ms']:.0f}"
                              f"(解{r['timing'].get('decode_ms',0):.0f}/缝{r['timing'].get('enum_ms',0):.0f}"
                              f"/贴图{r['timing'].get('tex_mb',0):.0f}MB)" for r in tot))
    print("\n读法：median 是「多数缝两侧的颜色差」；z>3 是被稳健零分布判为异常尖峰的缝数。")
    print("      一致率<0.5 的资产，UV↔贴图映射可疑（先查贴图/UV，别拿它的 z 当结论）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
