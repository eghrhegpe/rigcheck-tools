"""把旧 UV 的贴图重烘焙到 xatlas 新 UV，量重采样损耗并出 1:1 对照图。

用途：重打包（repack_scale_probe）换 UV 之后，贴图必须重采样一次。这个工具回答两件事：
1. 重烘焙本身丢了多少（逐点颜色差，DN）——与"降档"的损失分开记；
2. 肉眼看差多少（3D 对齐的 9cm 窗口，旧/新并排，同一物理尺寸）。

结论口径：重烘焙忠实度看 p50（内容主体）；p95 以上差异集中在旧图集的超薄碎岛与缝上，
那里原始采样不足 1 texel，搬不动——不是新流程的错。
"""
import tempfile
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.sample import bilinear as _bil  # noqa: E402
from core.mesh_io import load_glb_largest_geometry  # noqa: E402
import argparse
import os
import sys

import numpy as np
import trimesh

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tools.uv.xatlas_pack import atlas_generate  # noqa: E402

# 2026-12-11：原图集版（lian_tri_atlas_animated.glb）已随绑定工作室清空删除（§二十.151），
# 默认改指 v21（单材质 + 2Kpbr 四分图）；忠实度探针照样吃 baseColor。
DEFAULT = "rigcheck-dist/永不枯萎的世界与终焉之花-莲/常服/绑定工作区（tripo3d-p2）/莲-常服-绑定基线v21.glb"  # name-ok: 探针默认件，改名随 ADR §二十.227 一并改
RES = 2048
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
def bake(src, src_uv, dst_uv, res):
    """逐三角仿射把 src 图集搬到 dst_uv 布局；最后用最近有效像素补缝。"""
    import cv2
    H = res

    def px(uv):
        return np.stack([uv[:, :, 0] * H - 0.5, (1 - uv[:, :, 1]) * H - 0.5], -1)

    d, s = px(dst_uv), px(src_uv)
    dst = np.zeros((H, H, 3), np.uint8)
    for i in range(len(d)):
        A, B, C = d[i]
        a, b, c = s[i]
        M = cv2.getAffineTransform(np.float32([A, B, C]), np.float32([a, b, c]))
        lo = np.floor(np.min([A, B, C], 0)).astype(int) - 1
        hi = np.ceil(np.max([A, B, C], 0)).astype(int) + 1
        w, h = (hi - lo).astype(int)
        if w <= 0 or h <= 0 or w > 600 or h > 600:
            continue
        M[:, 2] += M[:, :2] @ lo.astype(np.float32)
        warp = cv2.warpAffine(src, M, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_REFLECT)
        mask = np.zeros((h, w, 3), np.uint8)
        cv2.fillConvexPoly(mask, np.round(np.float32([A, B, C]) - lo).astype(np.int32), (255, 255, 255))
        x0, y0 = max(lo[0], 0), max(lo[1], 0)
        x1, y1 = min(x0 + w, H), min(y0 + h, H)
        hh, ww = y1 - y0, x1 - x0
        if hh <= 0 or ww <= 0:
            continue
        sub = mask[0:hh, 0:ww] > 0
        dst[y0:y1, x0:x1] = np.where(sub, warp[0:hh, 0:ww], dst[y0:y1, x0:x1])
    from scipy import ndimage
    valid = dst.sum(2) > 0
    ind = ndimage.distance_transform_edt(~valid, return_distances=False, return_indices=True)
    return dst[tuple(ind)], float(valid.mean())


def fidelity(src, baked, src_uv, dst_uv, n=60000, seed=0):
    rng = np.random.default_rng(seed)
    fi = rng.integers(0, len(src_uv), n)
    w = rng.random((n, 3))
    w /= w.sum(1, keepdims=True)

    def at(uv):
        return (uv[fi] * w[:, :, None]).sum(1)

    po, pn = at(src_uv), at(dst_uv)
    dn = np.abs(_bil(src, po[:, 0], po[:, 1]) - _bil(baked, pn[:, 0], pn[:, 1])).max(1)
    return {
        "dn_p50": round(float(np.percentile(dn, 50)), 2),
        "dn_p95": round(float(np.percentile(dn, 95)), 1),
        "dn_mean": round(float(dn.mean()), 2),
        "frac_gt4": round(float((dn > 4).mean()), 3),
        "frac_gt8": round(float((dn > 8).mean()), 3),
        "frac_gt16": round(float((dn > 16).mean()), 3),
    }


def crops(mesh, V, F, UV, src, baked, dst_uv, out_dir, span=0.09, n=256, label=""):
    """3D 对齐的旧/新对照：同物理窗口、同显示尺寸，差别只在有效分辨率。"""
    import cv2
    from PIL import Image, ImageDraw, ImageFont
    yl = V[:, 1]
    anchors = {
        "头部": yl.min() + 0.90 * (yl.max() - yl.min()),
        "胸腹": yl.min() + 0.62 * (yl.max() - yl.min()),
    }
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for name, hgt in anchors.items():
        band = np.abs(V[F].mean(1)[:, 1] - hgt) < 0.02
        if band.sum() < 20:
            continue
        P0 = V[F][band].reshape(-1, 3).mean(0)
        nrm = mesh.face_normals[band].mean(0)
        nrm /= np.linalg.norm(nrm)
        t = np.cross(nrm, [0, 1, 0])
        t /= np.linalg.norm(t)
        b = np.cross(nrm, t)
        uu = np.linspace(-span / 2, span / 2, n)
        pts = np.array([P0 + p * t + q * b for p in uu for q in uu])
        near, _, tri = trimesh.proximity.closest_point(mesh, pts)
        tri = np.asarray(tri)
        A, B, C = V[F[tri, 0]], V[F[tri, 1]], V[F[tri, 2]]
        v0, v1, v2 = B - A, C - A, near - A
        d00 = (v0 * v0).sum(1)
        d01 = (v0 * v1).sum(1)
        d11 = (v1 * v1).sum(1)
        d20 = (v2 * v0).sum(1)
        d21 = (v2 * v1).sum(1)
        den = d00 * d11 - d01 * d01
        wb = (d11 * d20 - d01 * d21) / den
        wc = (d00 * d21 - d01 * d20) / den
        wa = 1 - wb - wc
        bw = np.stack([wa, wb, wc], 1)[:, :, None]
        uv_old = (UV[F[tri]] * bw).sum(1)
        uv_new = (dst_uv[tri] * bw).sum(1)
        c_old = _bil(src, uv_old[:, 0], uv_old[:, 1]).reshape(n, n, 3)
        c_new = _bil(baked, uv_new[:, 0], uv_new[:, 1]).reshape(n, n, 3)

        def up(c):
            return cv2.resize(c.astype(np.float32), (512, 512), interpolation=cv2.INTER_NEAREST)

        gap = np.full((512, 14, 3), 20, np.float32)
        panel = np.hstack([up(c_old), gap, up(c_new)])
        panel = cv2.copyMakeBorder(panel.astype(np.uint8), 42, 10, 10, 10,
                                   cv2.BORDER_CONSTANT, value=(25, 25, 25))
        im = Image.fromarray(panel[:, :, ::-1])
        dr = ImageDraw.Draw(im)
        f = ImageFont.truetype(FONT, 21)
        dr.text((12, 8), f"{label}{name} {span*100:.0f}cm 窗 · 旧 UV", font=f, fill=(238, 238, 238))
        dr.text((538, 8), "重打包新 UV（同档位）", font=f, fill=(130, 240, 170))
        p = os.path.join(out_dir, f"{label}{name}_old_vs_new.png")
        im.save(p)
        paths.append(p)
    return paths


def main(argv=None) -> int:
    import cv2
    ap = argparse.ArgumentParser(description="重烘焙忠实度与 1:1 对照")
    ap.add_argument("--glb", default=DEFAULT)
    ap.add_argument("--res", type=int, default=RES)
    ap.add_argument("--points", type=int, default=60000)
    ap.add_argument("--out-dir", default=tempfile.gettempdir())
    a = ap.parse_args(argv)

    geo = load_glb_largest_geometry(a.glb)
    V = np.asarray(geo.vertices, np.float64)
    F = np.asarray(geo.faces, np.int64)
    UV = np.asarray(geo.visual.uv, np.float64)
    src = np.asarray(geo.visual.material.baseColorTexture.convert("RGB"))[:, :, ::-1].copy()
    mesh = trimesh.Trimesh(V, F, process=False)

    vm, idx, uv2, _ = atlas_generate(V.astype(np.float32), F.astype(np.uint32),
                                     resolution=a.res, padding=4, brute_force=False)
    vm = np.asarray(vm)
    idx = np.asarray(idx)
    dst_uv = np.asarray(uv2, np.float64)[idx]
    src_uv = UV[vm][idx]
    baked, filled = bake(src, src_uv, dst_uv, a.res)
    st = fidelity(src, baked, src_uv, dst_uv, a.points)

    print(f"重打包 {a.res}：栅格化阶段有效像素 {filled*100:.0f}%（补洞后 100%）")
    print("重烘焙颜色差 DN：" + "  ".join(f"{k}={v}" for k, v in st.items()))
    for p in crops(mesh, V, F, UV, src, baked, dst_uv, a.out_dir):
        print("图:", p)
    cv2.imwrite(os.path.join(a.out_dir, "rebaked_atlas.png"), baked)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
