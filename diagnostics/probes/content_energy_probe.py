"""内容能量账：每件资产在 1cm 尺度上到底有多少颜色变化（跟分辨率无关）。

读法：
- 中位 DN/cm：把边长 4–15mm 的边两端的贴图色差按长度归一化，中位数。越高 = 细节越密。
- top5% 能量：按 3D 面积排序，前 5% 面积承担了多少总能量。越高 = 细节越集中。
- 平涂面积：DN/cm <2 的体表面积占比。越高 = 内容本身越空，再提密度也救不回来。

用途：决定"该加像素还是该重画"。密度判据（viewing_conditions）回答"够不够清晰"，
这张表回答"有没有东西可看"——两者不能互相替代。
"""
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
import glob
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from paths_hash import dist_path  # noqa: E402  成品区根唯一事实源
from proc_io import write_json  # noqa: E402
def measure(path: str) -> dict | None:
    try:
        geo = load_glb_largest_geometry(path)
        if getattr(geo.visual, "uv", None) is None:
            return None
        V = np.asarray(geo.vertices, np.float64)
        F = np.asarray(geo.faces, np.int64)
        UV = np.asarray(geo.visual.uv, np.float64)
        tex = np.asarray(geo.visual.material.baseColorTexture.convert("RGB"), np.float32)
    except Exception:
        return None
    t3 = V[F]
    a3 = 0.5 * np.linalg.norm(np.cross(t3[:, 1] - t3[:, 0], t3[:, 2] - t3[:, 0]), axis=1)
    col = _bil(tex, UV[F].reshape(-1, 2)[:, 0], UV[F].reshape(-1, 2)[:, 1]).reshape(-1, 3, 3)
    sp = np.maximum.reduce([np.abs(col[:, 0] - col[:, 1]).max(1),
                            np.abs(col[:, 1] - col[:, 2]).max(1),
                            np.abs(col[:, 2] - col[:, 0]).max(1)])
    edge = np.maximum.reduce([np.linalg.norm(t3[:, 1] - t3[:, 0], axis=1),
                              np.linalg.norm(t3[:, 2] - t3[:, 1], axis=1),
                              np.linalg.norm(t3[:, 0] - t3[:, 2], axis=1)])
    e = sp / (edge * 100 + 1e-9)              # DN per cm
    E = a3 * e
    o = np.argsort(-E)
    cum_a = np.cumsum(a3[o]) / max(a3.sum(), 1e-9)
    cum_e = np.cumsum(E[o]) / max(E.sum(), 1e-9)
    return {
        "name": os.path.basename(path),
        "tex": int(tex.shape[0]),
        "dn_per_cm_p50": round(float(np.median(e)), 1),
        "top5_energy": round(float(cum_e[np.searchsorted(cum_a, 0.05)]), 3),
        "flat_area": round(float(a3[e < 2].sum() / max(a3.sum(), 1e-9)), 3),
        "faces": int(len(F)),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="内容能量账（1cm 尺度颜色变化）")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--root", default=str(dist_path("")))
    ap.add_argument("--json-out")
    a = ap.parse_args(argv)
    if a.all:
        paths = [p for p in glob.glob(os.path.join(a.root, "**/*.glb"), recursive=True)
                 if "_split" not in os.path.basename(p)]
    else:
        print("给 --all 或单个 glb（本工具只做批量）")
        return 2
    rows = [r for r in (measure(p) for p in sorted(paths)) if r]
    print(f"{'资产':42s}{'tex':>6}{'中位DN/cm':>11}{'top5%能量':>11}{'平涂面积':>10}")
    for r in sorted(rows, key=lambda x: -x["top5_energy"]):
        print(f"{r['name'][:42]:42s}{r['tex']:6d}{r['dn_per_cm_p50']:11.1f}"
              f"{r['top5_energy']*100:10.1f}%{r['flat_area']*100:9.0f}%")
    if a.json_out:
        import json
        write_json(a.json_out, rows, indent=1)
        print("json:", a.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
