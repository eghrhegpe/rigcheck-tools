# -*- coding: utf-8 -*-
"""uv_swap.py — 把重出的 UV 装回原 .blend（权重/形态键不动），可选把旧贴图搬到新 UV

管线里的位置：`uv_regen` 出一套新 UV → 本工具把它装回去。
为什么不重建网格：重出 UV 的 OBJ 会把 bowtie 顶点拆开（body 多 4 个点），
拿它重建物体就得重挂顶点组、形态键、修改器。这里只在原物体上改 UV 层。

  python3 uv_swap.py --blend a.blend --object body \
      --old old_uv.obj --new new_uv.obj --out-blend out.blend \
      --baked out_basecolor.png --res 2048 --verify

--baked 只是演示/兜底：真的生产里旧贴图是 PBR 四张图，用同一套面映射逐张搬即可。
--verify 会在装完后导出该物体、用 uv_seam_metrics 复核岛数/缝长，并和 --new 对账。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402


import argparse
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import uv_seam_metrics

from core import blender_path
from core import uv_params as _uv_params
from proc_io import write_json  # noqa: E402
DEFAULT_BLENDER = blender_path.find()
BLENDER_SCRIPT = os.path.join(HERE, "uv_swap_blend.py")


_RUN_SWAP_DEFAULTS = {
    "out_blend": "", "checker": "", "baked": "", "res": 2048,
    "q": 1e-4, "blender": DEFAULT_BLENDER, "timeout": 1800, "tex": None,
}
_RUN_SWAP_LEGACY_KEYS = (
    "out_blend", "checker", "baked", "res", "q", "blender", "timeout", "tex",
)
normalize_run_swap_params = _uv_params.make_param_normalizer(
    _RUN_SWAP_DEFAULTS, "run_swap")


def run_swap(blend, obj, old, new, *legacy, **options):
    cfg = _uv_params.bind_legacy_options(
        normalize_run_swap_params, _RUN_SWAP_LEGACY_KEYS,
        legacy, options, "run_swap")
    out_blend, checker, baked = cfg["out_blend"], cfg["checker"], cfg["baked"]
    res, q, blender = cfg["res"], cfg["q"], cfg["blender"]
    timeout, tex = cfg["timeout"], cfg["tex"]
    cmd = blender_path.blender_argv(blender, BLENDER_SCRIPT, "--object", obj, "--old", old, "--new", new, "--q", str(q), "--res", str(res), blend=blend, exit_code="1", python_flag='--python')
    if out_blend:
        cmd += ["--out-blend", out_blend]
    if checker:
        cmd += ["--checker", checker]
    if baked:
        cmd += ["--baked", baked]
    for t in (tex or []):
        cmd += ["--tex", t]
    proc = run_capture(cmd, timeout=timeout)
    out = proc.stdout + proc.stderr
    if proc.returncode != 0:
        tail = [l for l in out.splitlines() if l.strip()][-4:]
        raise SystemExit("uv_swap 失败：%s" % " | ".join(tail))
    stats = {}
    for line in out.splitlines():
        if line.startswith("SWAP uv_written="):
            body = line.split("=", 1)[1]
            written, mism = body.split(" mismatched_faces=")
            stats["uv_written"] = int(written)
            stats["mismatched_faces"] = int(mism)
        if line.startswith("SWAPSTATS "):
            stats.update(json.loads(line[len("SWAPSTATS "):]))
    if "uv_written" not in stats:
        raise SystemExit("uv_swap 没有输出统计，输出片段：%s" % out[-400:])
    return stats


def export_object(blend, obj, dst, blender=DEFAULT_BLENDER):
    expr = ("import bpy;o=bpy.data.objects[%r];"
            "[x.select_set(x is o) for x in bpy.data.objects];"
            "bpy.context.view_layer.objects.active=o;"
            "bpy.ops.wm.obj_export(filepath=%r,export_selected_objects=True,"
            "export_uv=True,export_normals=False)" % (obj, dst))
    proc = run_capture(blender_path.blender_argv(blender, blend=blend, exit_code=None, python_expr=expr))
    if proc.returncode != 0 or not os.path.exists(dst):
        raise SystemExit("导出失败：%s" % (proc.stdout + proc.stderr)[-300:])
    return dst


def measure(path):
    V, F, UV, UVp = uv_seam_metrics.load_obj(path)
    scale = 1000.0 if abs(V).max() < 10 else 1.0
    res, _cid, _dist = uv_seam_metrics.measure(V * scale, F, UVp, UV)
    return dict(res)


def main(argv=None):
    ap = argparse.ArgumentParser(description="把新 UV 装回 .blend，并把旧贴图搬到新 UV")
    ap.add_argument("--blend", required=True)
    ap.add_argument("--object", required=True)
    ap.add_argument("--old", required=True, help="原件导出（旧 UV）")
    ap.add_argument("--new", required=True, help="重出 UV 的 obj")
    ap.add_argument("--out-blend", default="")
    ap.add_argument("--baked", default="", help="把旧 UV 贴图重采样到新 UV 并保存到该 png")
    ap.add_argument("--tex", action="append", default=None,
                    help="真实 PBR 贴图（可重复）：与 --baked 同用，按同一套面映射逐张搬过去")
    ap.add_argument("--checker", default="", help="顺带写一张 UV 棋盘（自测用）")
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--q", type=float, default=1e-4, help="面键坐标量化（米），默认 0.1mm")
    ap.add_argument("--verify", action="store_true", help="导出并复核岛数/缝长，与 --new 对账")
    ap.add_argument("--json", default="")
    ap.add_argument("--blender", default=DEFAULT_BLENDER)
    args = ap.parse_args(argv)

    rep = {"blend": args.blend, "object": args.object, "res": args.res}
    rep["swap"] = run_swap(args.blend, args.object, args.old, args.new,
                           out_blend=args.out_blend, checker=args.checker,
                           baked=args.baked, res=args.res, q=args.q, blender=args.blender,
                           tex=args.tex)
    if args.verify and args.out_blend:
        tmp = tempfile.mkdtemp(prefix="uvswap_")
        after = export_object(args.out_blend, args.object, os.path.join(tmp, "after.obj"), args.blender)
        rep["after"] = measure(after)
        rep["target"] = measure(args.new)
        ok = (rep["after"]["charts"] == rep["target"]["charts"]
              and abs(rep["after"]["seam_len_mm"] - rep["target"]["seam_len_mm"]) < 1.0)
        rep["verify_ok"] = bool(ok)
    print("UV 装回 %s｜写入角 %d｜对不上的面 %d%s"
          % (args.object, rep["swap"]["uv_written"], rep["swap"]["mismatched_faces"],
             "" if "after" not in rep else
             "｜装回后 %d 片 / %.0fmm（目标 %d 片 / %.0fmm）%s"
             % (rep["after"]["charts"], rep["after"]["seam_len_mm"],
                rep["target"]["charts"], rep["target"]["seam_len_mm"],
                " ✓" if rep["verify_ok"] else " ✗")))
    if args.json:
        write_json(args.json, rep, indent=1)
    return 0 if rep.get("verify_ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
