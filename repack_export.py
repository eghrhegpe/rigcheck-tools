"""把重打包结果落成文件：新 UV + 重烘焙贴图，导出到独立目录，绝不动原件。

- 只读原件：进出各算一次 sha256，不一致就报错退出（这是这套工具对"别动原件"的硬承诺）。
- 产物是**静态网格**（新 UV + 2048 烘焙贴图）：xatlas 重排顶点会丢掉 skin/动画的顶点权重绑定，
  所以这个件只能用于 UV/贴图核对，不能直接替换绑定件；要落地绑定件还需按 vmapping 重映射权重。
"""
import argparse
import hashlib
import json
import os
import sys

import numpy as np
import trimesh
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rebake_probe import bake, fidelity  # noqa: E402
import rebake_probe as rb  # noqa: E402
import viewing_conditions as vc  # noqa: E402
from uv.uv_ledger_probe import util  # noqa: E402
from xatlas_pack import atlas_generate  # noqa: E402


def sha256(p: str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="重打包落件（只读原件）")
    ap.add_argument("--glb", default=rb.DEFAULT)
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args(argv)

    before = sha256(a.glb)
    out_dir = a.out_dir or os.path.join(os.path.dirname(a.glb), f"_repack_{a.res}")
    os.makedirs(out_dir, exist_ok=True)

    g = trimesh.load(a.glb, process=False)
    geo = max(list(g.geometry.values()), key=lambda x: len(x.faces))
    V = np.asarray(geo.vertices, np.float64)
    F = np.asarray(geo.faces, np.int64)
    UV = np.asarray(geo.visual.uv, np.float64)
    src = np.asarray(geo.visual.material.baseColorTexture.convert("RGB"))[:, :, ::-1].copy()

    vm, idx, uvb, _ = atlas_generate(V.astype(np.float32), F.astype(np.uint32),
                                     resolution=a.res, padding=4, brute_force=False)
    vm = np.asarray(vm)
    idx = np.asarray(idx)
    V2 = V[vm]
    dst_uv = np.asarray(uvb, np.float64)[idx]
    src_uv = UV[vm][idx]

    baked, _ = bake(src, src_uv, dst_uv, a.res)
    st = fidelity(src, baked, src_uv, dst_uv, 40000)

    u = util(V2, idx, np.asarray(uvb, np.float64))
    need = vc.px_per_m("full_1440")
    dens = a.res * (u["coverage_geo"] / 1.251) ** 0.5
    p5 = None
    try:
        from texture_structure_probe import density_spread  # noqa: F401
        r, w = u.get("_isl_ratio"), u.get("_isl_w")
        d = a.res * np.sqrt(r)
        o = np.argsort(d)
        cum = np.cumsum(w[o]) / max(w.sum(), 1e-9)
        p5 = float(d[o][np.searchsorted(cum, 0.05)])
        starved = float(w[d < need].sum() / max(w.sum(), 1e-9))
    except Exception:
        starved = None

    stem = os.path.splitext(os.path.basename(a.glb))[0]
    img = Image.fromarray(baked[:, :, ::-1])
    mesh = trimesh.Trimesh(V2, idx, process=False)
    mesh.visual = trimesh.visual.TextureVisuals(uv=np.asarray(uvb, np.float64), image=img)
    glb_path = os.path.join(out_dir, f"{stem}_repack{a.res}.glb")
    png_path = os.path.join(out_dir, f"{stem}_repack{a.res}.png")
    img.save(png_path)
    mesh.export(glb_path)

    after = sha256(a.glb)
    if before != after:
        print("原件被改动！sha256 前后不一致，已中止")
        return 1

    manifest = {
        "source": os.path.abspath(a.glb),
        "source_sha256": before,
        "source_unchanged": True,
        "res": a.res,
        "coverage_geo": round(float(u["coverage_geo"]), 3),
        "density": round(float(dens)),
        "density_p5": round(p5) if p5 else None,
        "starved_frac_full_1440": round(starved, 3) if starved is not None else None,
        "bake_dn": st,
        "faces": int(len(idx)),
        "skinning": "not_carried（静态件，需按 vmapping 重映射权重才能做绑定件）",
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    print(f"产出 {out_dir}")
    print(f"  原件 sha256 未变（{before[:12]}…）")
    print(f"  覆盖 {manifest['coverage_geo']}  密度 {manifest['density']}  p5 {manifest['density_p5']}"
          f"  欠面积 {manifest['starved_frac_full_1440']}")
    print(f"  烘焙 DN {st}")
    print(f"  glb {os.path.getsize(glb_path)/1e6:.1f} MB  png {os.path.getsize(png_path)/1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
