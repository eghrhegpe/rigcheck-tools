# AI生成
"""tex_structure_probe.py — 贴图**结构**指标：不依赖"跨 UV 岛颜色连续"就能量的三样东西

**为什么**：缝判据（颜色不连续）在重采样贴图上恒红（§九/§十一）。要判这类件，得换证据类型——
不问"缝两边颜色像不像"，只问"这张图是什么形态"：

1. `coherence`：structure tensor 的全局各向异性 (λ1−λ2)/(λ1+λ2)。拖影/拉伸的烘焙图方向集中 → 高；
   手绘图方向弥散 → 低。这是"条带方向一致性"的可计算版本。
2. `islands`：UV 连通域数（同一 3D 边且 UV 段相同的两面视为连通）。碎片重打包 → 岛数千级；
   正常展开 → 数十到数百。
3. `density_spread`：每面 UV 面积 / 3D 面积 的 p95÷p5。同一件里"这面清晰、下一面糊"就是这个数大。

**不做的事**：不输出阈值、不判 PASS/FAIL。原因写在 §十一：这批"标签"只有 2 件（两件重采样），
n=2 的任何分离都不足以立闸——先量方向，再谈阈值。所以本工具只出表。

用法：
    python _rigcheck/tex/tex_structure_probe.py --all
    python _rigcheck/tex/tex_structure_probe.py <某个.glb>
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT = _SCRIPT_DIR.parent
for _p in (_ROOT, _SCRIPT_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from proc_io import write_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from core.glb_tex import texture_array as _tex  # noqa: E402  贴图读取唯一实现（2026-12-20 下沉 core）
from paths_hash import dist_path  # noqa: E402  成品区根唯一事实源（与 seam_real_probe.DIST 同源）

DIST = dist_path("")  # 成品区根：不依赖 seam 族

import numpy as np  # noqa: E402

ensure_utf8_stdio()


def coherence(tex: np.ndarray) -> float:
    """全局各向异性：结构张量特征值差 / 和。1=完全单向（拖影），0=各向同性。"""
    import numpy as _np
    g = tex.mean(axis=2)                                  # 灰度
    if g.shape[0] > 512:                                  # 降到 512 再算，梯度统计够用
        step = int(np.ceil(g.shape[0] / 512))
        g = g[::step, ::step]
    gy, gx = _np.gradient(g)
    jxx, jyy, jxy = (gx * gx).mean(), (gy * gy).mean(), (gx * gy).mean()
    tr, det = jxx + jyy, jxx * jyy - jxy * jxy
    d = _np.sqrt(max(tr * tr / 4 - det, 0.0))
    l1, l2 = tr / 2 + d, tr / 2 - d
    return float((l1 - l2) / (l1 + l2)) if (l1 + l2) > 0 else 0.0


def island_labels(verts, faces, uv) -> tuple[np.ndarray, int]:
    """每面所属 UV 连通域标签（跨"非缝边"连通，与 seam_index 同口径的补集）。"""
    F = np.asarray(faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64)
    V = np.asarray(verts, dtype=np.float64)
    if len(F) == 0:
        return 0
    _, inv = np.unique(np.round(V, 5), axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    i0, i1 = F[:, (0, 1, 2)], F[:, (1, 2, 0)]
    a, b = inv[i0], inv[i1]
    swapped = a > b
    lo, hi = np.where(swapped, b, a), np.where(swapped, a, b)
    uv0, uv1 = UV[i0], UV[i1]
    s_lo = np.where(swapped[:, :, None], uv1, uv0)
    s_hi = np.where(swapped[:, :, None], uv0, uv1)
    fid = np.repeat(np.arange(len(F)), 3)
    lo, hi = lo.reshape(-1), hi.reshape(-1)
    s_lo, s_hi = s_lo.reshape(-1, 2), s_hi.reshape(-1, 2)
    keep = lo != hi
    lo, hi, s_lo, s_hi, fid = lo[keep], hi[keep], s_lo[keep], s_hi[keep], fid[keep]
    order = np.lexsort((hi, lo))
    lo, hi, s_lo, s_hi, fid = lo[order], hi[order], s_lo[order], s_hi[order], fid[order]
    newg = np.r_[True, (lo[1:] != lo[:-1]) | (hi[1:] != hi[:-1])]
    gid = np.cumsum(newg) - 1
    cnt = np.bincount(gid)
    two = np.where(cnt == 2)[0]
    first = np.searchsorted(gid, two, side="left")
    A0, A1 = s_lo[first], s_hi[first]
    B0, B1 = s_lo[first + 1], s_hi[first + 1]
    same = ((np.abs(A0 - B0).max(1) < 1e-6) & (np.abs(A1 - B1).max(1) < 1e-6)) | \
           ((np.abs(A0 - B1).max(1) < 1e-6) & (np.abs(A1 - B0).max(1) < 1e-6))
    fa, fb = fid[first][same], fid[first + 1][same]
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    adj = sp.coo_matrix((np.ones(len(fa)), (fa, fb)), shape=(len(F), len(F)))
    n, lab = connected_components(adj, directed=False)
    return lab, int(n)


def uv_islands(verts, faces, uv) -> int:
    return island_labels(verts, faces, uv)[1]


def shrink_islands(verts, faces, uv, frac: float = 0.3, scale: float = 0.1, seed: int = 1) -> np.ndarray:
    """受控扰动：随机 `frac` 比例的 UV 岛，绕自身重心缩到 `scale` 倍（模拟重打包把岛压成细条）。

    这是 §十三 的标定手段：spread 对"岛被压多少"的响应是 1/s² 量级，用它给真资产的读数
    反推畸变幅度（不是给资产做闸）。
    """
    F = np.asarray(faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64).copy()
    lab, n = island_labels(verts, F, UV)
    rng = np.random.default_rng(seed)
    pick = rng.choice(n, max(1, int(frac * n)), replace=False)
    for i in pick:
        m = lab == i
        if not m.any():
            continue
        ids = np.unique(F[m])
        c = UV[ids].mean(0)
        UV[ids] = (UV[ids] - c) * scale + c
    return UV


def density_spread(verts, faces, uv) -> float:
    """每面 UV 面积 / 3D 面积 的 p95÷p5（p5 为 0 时返回 inf）。"""
    F = np.asarray(faces, dtype=np.int64)
    V = np.asarray(verts, dtype=np.float64)
    UV = np.asarray(uv, dtype=np.float64)
    t3 = V[F]
    a3 = 0.5 * np.linalg.norm(np.cross(t3[:, 1] - t3[:, 0], t3[:, 2] - t3[:, 0]), axis=1)
    t2 = UV[F]
    a2 = 0.5 * np.abs((t2[:, 1, 0] - t2[:, 0, 0]) * (t2[:, 2, 1] - t2[:, 0, 1])
                      - (t2[:, 2, 0] - t2[:, 0, 0]) * (t2[:, 1, 1] - t2[:, 0, 1]))
    ok = a3 > 0
    if ok.sum() < 10:
        return float("inf")
    r = a2[ok] / a3[ok]
    p5, p95 = np.percentile(r, 5), np.percentile(r, 95)
    return float(p95 / p5) if p5 > 0 else float("inf")


def chroma(tex: np.ndarray) -> float:
    """平均饱和度（HSV 的 S）：灰噪声/未着色烘焙 → 低；正常手绘 → 0.15–0.25。"""
    from PIL import Image
    a = (np.clip(tex, 0, 1) * 255).astype(np.uint8)
    return float(np.asarray(Image.fromarray(a).convert("HSV"), dtype=np.float32)[..., 1].mean() / 255.0)


def probe(path: str, max_tex: int = 2048) -> dict:
    import trimesh
    sc = trimesh.load(path, process=False)
    rows = []
    for g in sc.geometry.values():
        uv = getattr(g.visual, "uv", None)
        if uv is None or len(g.faces) == 0:
            continue
        tex = _tex(g, max_tex)
        if tex is None:
            continue
        rows.append({
            "faces": int(len(g.faces)),
            "coherence": coherence(tex),
            "islands": uv_islands(g.vertices, g.faces, np.asarray(uv)),
            "density_spread": density_spread(g.vertices, g.faces, np.asarray(uv)),
            "chroma": chroma(tex),
        })
        del tex
    if not rows:
        return {"path": path, "error": "无可用几何"}
    f = max(rows, key=lambda r: r["faces"])
    return {"path": path, **f}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-tex", type=int, default=2048)
    ap.add_argument("--json-out")
    a = ap.parse_args(argv)
    if a.all:
        paths = sorted(str(p) for p in DIST.rglob("*.glb") if "/.work/" not in str(p))
    elif a.glb:
        paths = [a.glb]
    else:
        ap.error("给一个 .glb 或 --all")
    rows = []
    print(f"{'资产':<34} {'面数':>6} {'coherence':>10} {'islands':>8} {'spread':>8} {'chroma':>7}")
    for p in paths:
        try:
            r = probe(p, a.max_tex)
        except Exception as e:
            r = {"path": p, "error": f"{type(e).__name__}: {e}"}
        rows.append(r)
        rel = Path(p).relative_to(DIST) if str(p).startswith(str(DIST)) else Path(p)
        name = "/".join(rel.parts[:2])[:34]
        if "error" in r:
            print(f"  {name:<34} ERR {r['error'][:30]}")
        else:
            print(f"  {name:<34} {r['faces']:>6} {r['coherence']:>10.3f} {r['islands']:>8} "
                  f"{r['density_spread']:>8.1f} {r['chroma']:>7.3f}")
    if a.json_out:
        write_json(Path(a.json_out), rows, indent=1)
    print("\n读法：coherence 高=方向集中（拖影/拉伸）；islands 大=碎片多；spread 大=同件密度不均；")
    print("      chroma 低=颜色贫乏（灰噪声式烘焙）。")
    print("      这三样都不看「缝两边像不像」，所以对重采样件仍然可量——但它们**不是闸**（n=2，见 §十一）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
