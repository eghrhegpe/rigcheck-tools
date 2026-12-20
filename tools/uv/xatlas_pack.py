"""xatlas 显式打包封装：避免 `xatlas.parametrize` 静默丢掉 PackOptions。

背景：mworchel xatlas 0.0.11 的快捷函数 `xatlas.parametrize(V, F)` 只接收
顶点/面，内部不会把 `rotate_charts_to_axis`、`bruteForce` 等 packing 参数
传下去；要控这些开关必须走 `Atlas.add_mesh()` + `Atlas.generate(pack_options=...)`。
本模块把这条路径固定下来，并给 bruteForce 一个面数上限。

用法：
    from tools.uv.xatlas_pack import atlas_generate
    vmapping, indices, uvs, used = atlas_generate(V, F)
    vmapping, indices, uvs, used = atlas_generate(V, F, brute_force=True,
                                                  rotate_charts_to_axis=False)

默认：三角数 <= 80,000 时 bruteForce=True；超过则回退 False，避免大资产
packing 时间线性膨胀。可用 brute_force 显式覆盖。
"""
from __future__ import annotations

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.mesh_io import load_obj_tri  # noqa: E402

import numpy as np
import xatlas

DEFAULT_BRUTE_MAX_TRIS = 80_000


def _mesh_arrays(verts, tris):
    V = np.asarray(verts, dtype=np.float32)
    F = np.asarray(tris, dtype=np.uint32).reshape(-1, 3)
    if V.ndim != 2 or V.shape[1] != 3:
        raise ValueError(f"verts 必须是 (N,3)，收到 {V.shape}")
    if F.ndim != 2 or F.shape[1] != 3:
        raise ValueError(f"tris 必须是 (M,3)，收到 {F.shape}")
    return V, F


def _apply_xatlas_options(target, options, prefix, used, label):
    for key, value in options.items():
        if not hasattr(target, key):
            raise AttributeError(f"xatlas.{label}Options 没有字段 {key!r}")
        setattr(target, key, value)
        used[prefix + key] = value


def _generate_atlas(V, F, opts, chart_opts, normals, verbose):
    atlas = xatlas.Atlas()
    atlas.add_mesh(V, F, normals=normals)
    atlas.generate(chart_options=chart_opts, pack_options=opts, verbose=bool(verbose))
    return atlas.get_mesh(0)


def atlas_generate(verts, tris, *, brute_force=None,
                   rotate_charts_to_axis=True, rotate_charts=True,
                   max_brute_tris=DEFAULT_BRUTE_MAX_TRIS, verbose=False,
                   chart_options=None, normals=None, **pack_options):
    """显式构造 PackOptions 后跑 xatlas，返回 (vmapping, indices, uvs, used)。

    verts: (N,3) float；tris: (M,3) uint32（必须是三角面）。
    brute_force=None 时按三角数自动选：<= max_brute_tris 开，否则关。
    其余 pack_options 按 xatlas.PackOptions 字段名透传，未知字段直接报错，
    不再静默忽略。
    """
    V, F = _mesh_arrays(verts, tris)
    opts = xatlas.PackOptions()
    if brute_force is None:
        brute_force = len(F) <= int(max_brute_tris)
    used = {
        "bruteForce": bool(brute_force),
        "rotate_charts_to_axis": bool(rotate_charts_to_axis),
        "rotate_charts": bool(rotate_charts),
        "max_brute_tris": int(max_brute_tris),
    }
    co = xatlas.ChartOptions()
    if chart_options:
        _apply_xatlas_options(co, chart_options, "chart.", used, "Chart")
    _apply_xatlas_options(opts, pack_options, "", used, "Pack")
    opts.bruteForce = bool(brute_force)
    opts.rotate_charts_to_axis = bool(rotate_charts_to_axis)
    opts.rotate_charts = bool(rotate_charts)
    vmapping, indices, uvs = _generate_atlas(V, F, opts, co, normals, verbose)
    return vmapping, indices, uvs, used


def main(argv=None):
    import argparse
    import json

    ap = argparse.ArgumentParser(description="xatlas 显式打包（默认 brute <=80k 三角）")
    ap.add_argument("obj")
    ap.add_argument("--no-axis-rotate", action="store_true")
    ap.add_argument("--no-rotate", action="store_true")
    ap.add_argument("--brute", choices=["auto", "on", "off"], default="auto")
    ap.add_argument("--max-brute-tris", type=int, default=DEFAULT_BRUTE_MAX_TRIS)
    args = ap.parse_args(argv)

    V, F = load_obj_tri(args.obj)
    brute = {"auto": None, "on": True, "off": False}[args.brute]
    vm, idx, uv, used = atlas_generate(
        V, F,
        brute_force=brute,
        rotate_charts_to_axis=not args.no_axis_rotate,
        rotate_charts=not args.no_rotate,
        max_brute_tris=args.max_brute_tris,
    )
    print(json.dumps({"verts": len(V), "tris": len(F),
                      "out_verts": len(uv), "used": used}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys as _sys
    from rigcheck_util import exit_cli
    _sys.exit(exit_cli(main, _sys.argv[1:]))
