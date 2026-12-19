# -*- coding: utf-8 -*-
"""uv_regen.py — 一条命令重出 UV：清点 → 选引擎 → 打包 → 当场量读数

为什么要有它：§二十.108 里那套 OptCuts 跑法是一串命令拼的（解包、装 wheel、
cd 进 src、-c 引导），跑六件就要重打六次。这里收成一条：

  python3 uv_regen.py part.obj --engine optcuts --u 2.5 --pack --json out.json

四件事按顺序做，任一步失败都会说清是哪一步：
  1. tidy：丢孤立顶点、丢退化面。**必须做**——libigl 的 is_vertex_manifold
     把没被任何面引用的顶点判成非流形，OptCuts 于是直接拒收，报错却写「非流形顶点」。
  2. engine：
     optcuts —— 用 UVgami 里那份 Python 版 OptCuts（numba），CPU，需 --uvgami
     xatlas  —— 直接调 xatlas 0.0.11
     smart   —— Blender Smart UV Project（角度 66°、margin 0.02）
  3. pack：Blender 的 pack_islands（OptCuts 不负责排版，不打包只占图集 3%～15%）
  4. measure：调 uv_seam_metrics.measure 出同一把尺子的读数
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import exit_cli, run_capture  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402  仓库根唯一事实源
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

import uv_seam_metrics

import blender_path
from proc_io import write_json  # noqa: E402
# 懒解析：纯几何单测/读 OBJ 等不依赖 Blender 的路径不应因为机器上没装
# Blender 就在 import 阶段直接 SystemExit（CI 的 regression job 只装 bpy）。
DEFAULT_BLENDER = blender_path.try_find()
DEFAULT_UVGAMI = str(REPO_ROOT.parent / "_tools" / "uvgami")
BLENDER_PY = blender_path.bundled_python(DEFAULT_BLENDER) if DEFAULT_BLENDER else None


# ---------------------------------------------------------------- obj 读写
def read_obj(path):
    """读 OBJ（顶点 / 主 UV / 面）。

    **多边形必须扇形三角化**（2026-12-18 修）：旧版只收 `len(vs)==3` 的面，
    四边面被静默丢弃。Tripo 白模是四边面主导（雪菜-休闲裙 v2-腰身带重试：
    28,638 面 = 三角 5,009 + 四边 23,629），旧版只读到 5,009 面 ——
    后面整条 UV 链都在给 18% 的几何做图，且读数不报错，是最坏的那种失败。
    现在按扇形 (v0, vk, vk+1) 展开：拓扑不变、面积不变，vt 一一对应。
    """
    V, VT, F = [], [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("v "):
            V.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("vt "):
            VT.append([float(x) for x in line.split()[1:3]])
        elif line.startswith("f "):
            vs, ts = [], []
            for token in line.split()[1:]:
                q = token.split("/")
                v = int(q[0])
                vs.append(v if v > 0 else len(V) + v + 1)
                if len(q) > 1 and q[1]:
                    t = int(q[1])
                    ts.append(t if t > 0 else len(VT) + t + 1)
                else:
                    ts.append(0)
            if len(vs) == 3:
                F.append((vs, ts))
            elif len(vs) > 3:
                for k in range(1, len(vs) - 1):     # 扇形三角化
                    F.append(([vs[0], vs[k], vs[k + 1]], [ts[0], ts[k], ts[k + 1]]))
    return np.array(V, float), np.array(VT, float), F


def write_obj(path, V, VT, F):
    with open(path, "w", encoding="utf-8") as fh:
        for c in V:
            fh.write("v %.6f %.6f %.6f\n" % (c[0], c[1], c[2]))
        for c in VT:
            fh.write("vt %.6f %.6f\n" % (c[0], c[1]))
        for vs, ts in F:
            # 没有 vt 的面写纯 "f v v v"：写 "v/0" 是非法 vt 索引（vt 从 1 起），
            # Blender 导入会报错并可能只导进一部分面。
            if any(t == 0 for t in ts):
                fh.write("f %s\n" % " ".join(str(a) for a in vs))
            else:
                fh.write("f %s\n" % " ".join("%d/%d" % (a, b) for a, b in zip(vs, ts)))


def tidy(V, VT, F):
    """丢孤立顶点 + 退化面；返回 (V, VT, F, 报告)。索引保持 1-based。"""
    faces = [(vs, ts) for vs, ts in F if len(set(vs)) == 3]
    dropped_degenerate = len(F) - len(faces)
    used = sorted({i for vs, _ in faces for i in vs})
    vmap = {old: new + 1 for new, old in enumerate(used)}
    # vt 只保留还被引用的，并按角重排，避免一个 vt 被多个角共用导致写回错位
    used_vt = {i for _, ts in faces for i in ts}
    vtmap = {}
    new_vt = []
    new_faces = []
    for vs, ts in faces:
        nvs, nts = [], []
        for a, b in zip(vs, ts):
            nvs.append(vmap[a])
            key = (vmap[a], b)
            if key not in vtmap:
                vtmap[key] = len(new_vt) + 1
                new_vt.append(VT[b - 1] if 0 < b <= len(VT) else np.zeros(2))
            nts.append(vtmap[key])
        new_faces.append((nvs, nts))
    report = {
        "verts_in": len(V),
        "verts_out": len(used),
        "loose_dropped": len(V) - len(used),
        "faces_in": len(F),
        "faces_out": len(new_faces),
        "degenerate_dropped": dropped_degenerate,
        "vt_in": len(VT),
        "vt_out": len(new_vt),
    }
    return V[[i - 1 for i in used]], np.array(new_vt, float) if new_vt else np.zeros((0, 2)), new_faces, report


# ---------------------------------------------------------------- 引擎
def protect_mask(P, spec):
    """把 `--protect` 说明解析成逐顶点布尔带（纯函数，尺子可单测）。

    两种写法（坐标单位与 P 一致，毫米）：
      ① 高度带 ``"y0:y1"`` / ``"y0:y1:front"``——front = 只取本带内 z 大于带中位的半边；
      ② 三向盒 ``"x0:x1,y0:y1,z0:z1"``——任一维可写 ``*`` 表示不限，也可写成
         ``"x=-95:-50,y=1025:1140,z=10:95"``（带轴名）；逗号分隔顺序按 x,y,z。
      ③ 上面任一写法前加 ``!`` = **取反**——保护带之外全保护，只留这条带给引擎切。
         四肢是「两个开口的环带」，唯一的切必须连两个口；用它把切限制在内侧窄条。
    """
    spec = str(spec)
    negate = spec.startswith("!")
    if negate:
        spec = spec[1:]
    if "," in spec:
        rng = {}
        clauses = spec.split(",")
        bare = all("=" not in c for c in clauses)
        for i, clause in enumerate(clauses):
            if bare:                      # 不带轴名 → 按 x,y,z 顺序
                axis, vals = ("x", "y", "z")[i], clause
            else:                          # "y=1025:1140" 写法
                axis, _, vals = clause.partition("=")
            lo, _, hi = vals.partition(":")
            lo, hi = lo.strip(), hi.strip()
            rng[axis.strip()] = (float("-inf") if lo in ("*", "") else float(lo),
                                 float("inf") if hi in ("*", "") else float(hi))
        band = np.ones(len(P), bool)
        for axis, (lo, hi) in rng.items():
            idx = {"x": 0, "y": 1, "z": 2}[axis]
            band &= (P[:, idx] >= lo) & (P[:, idx] <= hi)
        return ~band if negate else band
    parts = spec.split(":")
    y0, y1 = float(parts[0]), float(parts[1])
    band = (P[:, 1] >= y0) & (P[:, 1] <= y1)
    if len(parts) > 2 and parts[2].lower() == "front" and band.any():
        band &= P[:, 2] > float(np.median(P[band, 2]))
    return ~band if negate else band


def write_seam_weights(src, protect, seam_weight=8, workdir=None):
    """按 `--protect` 说明写 OptCuts 的 `_weights` sidecar，返回 (临时网格路径, -s 值)。

    protect 形如 "748:870"、"748:870:front" 或三向盒 "x0:x1,y0:y1,z0:z1"（见 protect_mask）。
    引擎侧：field = 1 + w×(s−1)，再做一环邻域平滑；s 由 CLI `-s` 传入。
    """
    V, F, UV, UVp = uv_seam_metrics.load_obj(src)
    s = 1000.0 if abs(V).max() < 10 else 1.0
    P = V * s
    band = protect_mask(P, protect)
    w = np.zeros(len(P))
    w[band] = 1.0
    tmpdir = workdir or tempfile.mkdtemp(prefix="optprot_")
    os.makedirs(tmpdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src))[0]
    tmp = os.path.join(tmpdir, stem + ".obj")
    shutil.copyfile(src, tmp)
    with open(os.path.join(tmpdir, stem + "_weights"), "w", encoding="utf-8") as fh:
        fh.write(" ".join("%d %.3f" % (i, w[i]) for i in np.flatnonzero(w)) + "\n")
    return tmp, int(seam_weight)


def run_optcuts(src, dst, upper_bound, uvgami, log=None, protect=None, seam_weight=8):
    """OptCuts 的 -o 是「前缀」不是「路径」：真文件名 = 前缀 + 输入 stem + .obj。"""
    src_dir = os.path.join(uvgami, "ext", "src")
    site = os.path.join(uvgami, "site")
    if not os.path.isdir(src_dir):
        raise SystemExit("跑 optcuts 需要 --uvgami 指向解包好的 UVgami 扩展（缺 %s）" % src_dir)
    boot = "import sys;from programs.optcuts.cli import main;sys.exit(exit_cli(main))"
    prefix = dst[:-len(".obj")] if dst.endswith(".obj") else dst
    stem = os.path.splitext(os.path.basename(src))[0]
    # 前缀后缀要拼成一个自洽路径：先去掉输入 stem，再由它自己拼回来
    if prefix.endswith(stem):
        prefix = prefix[:-len(stem)]
    if protect:
        src, sw = write_seam_weights(src, protect, seam_weight)
        stem = os.path.splitext(os.path.basename(src))[0]
        cmd = [BLENDER_PY, "-c", boot, "-i", os.path.abspath(src),
               "-o", prefix, "-u", str(upper_bound), "-g", "-s", str(sw)]
    else:
        cmd = [BLENDER_PY, "-c", boot, "-i", os.path.abspath(src),
               "-o", prefix, "-u", str(upper_bound), "-g"]
    env = dict(os.environ, PYTHONPATH=site, OPENBLAS_NUM_THREADS="1")
    proc = run_capture(cmd, cwd=src_dir, env=env)
    if log:
        with open(log, "w", encoding="utf-8") as _wf_out:
            _wf_out.write(proc.stdout + proc.stderr)
    produced = prefix + stem + ".obj"
    if proc.returncode != 0 or not os.path.exists(produced):
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
        raise SystemExit("optcuts 失败 rc=%d：%s" % (proc.returncode, " | ".join(tail)))
    if produced != dst:
        shutil.move(produced, dst)
    return proc


def run_xatlas(src, dst):
    """直接复用 uv_seam_metrics.xatlas_uv，保证「丢退化面」等口径与 --xatlas 完全一致。"""
    V, F, UV, UVp = uv_seam_metrics.load_obj(src)
    # xatlas 的默认 maxChartArea/maxBoundaryLength 是绝对量，先按 CLI 的米→毫米规则换一次，
    # 否则同一件东西在 CLI 里读 6.27、在这里读 40.03
    scale = 1000.0 if np.abs(V).max() < 10 else 1.0
    P2, F2, UVp2, UV2, _dropped = uv_seam_metrics.xatlas_uv(V * scale, F)
    P2 = P2 / scale
    with open(dst, "w", encoding="utf-8") as fh:
        for c in P2:
            fh.write("v %.6f %.6f %.6f\n" % (c[0], c[1], c[2]))
        for c in UVp2:
            fh.write("vt %.6f %.6f\n" % (c[0], c[1]))
        for tri, uvt in zip(F2, UV2):
            fh.write("f %s\n" % " ".join("%d/%d" % (a + 1, b + 1) for a, b in zip(tri, uvt)))


BLENDER_SMART = r'''
import bpy, sys
src, dst = sys.argv[-2], sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=src)
ob=[o for o in bpy.context.scene.objects if o.type=='MESH'][0]
for o in bpy.context.scene.objects: o.select_set(o is ob)
bpy.context.view_layer.objects.active=ob
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.uv.smart_project(angle_limit=1.1519, island_margin=0.02, area_weight=0.0,
                         correct_aspect=True, scale_to_bounds=False)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.wm.obj_export(filepath=dst, export_selected_objects=True, export_uv=True, export_normals=False)
'''

BLENDER_PACK = r'''
import bpy, sys
src, dst, margin = sys.argv[-3], sys.argv[-2], float(sys.argv[-1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=src)
ob=[o for o in bpy.context.scene.objects if o.type=='MESH'][0]
for o in bpy.context.scene.objects: o.select_set(o is ob)
bpy.context.view_layer.objects.active=ob
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.uv.select_all(action='SELECT')
bpy.ops.uv.pack_islands(rotate=True, margin=margin)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.wm.obj_export(filepath=dst, export_selected_objects=True, export_uv=True, export_normals=False)
'''


def blender_script(script, args, blender):
    if not blender:
        blender = blender_path.find()
    fd, path = tempfile.mkstemp(suffix=".py", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(script)
    try:
        # factory-startup：脚本里的 read_factory_settings 只清场景，不卸用户插件。
        # 本机装了 Auto-Rig Pro 的插件注册后会在读场景时访问 scene.arp_debug_mode，
        # 该属性在纯净场景里不存在 → 脚本崩（2026-12-18 实测，uv_regen --engine smart 全挂）。
        proc = run_capture(blender_path.blender_argv(blender, path, *args, exit_code="1",
                                                     python_flag='--python', factory_startup=True))
    finally:
        os.unlink(path)
    if proc.returncode != 0 or "Error:" in proc.stderr:
        tail = [l for l in (proc.stdout + proc.stderr).splitlines() if l.strip()][-3:]
        raise SystemExit("Blender 步骤失败：%s" % " | ".join(tail))
    return proc


# ---------------------------------------------------------------- 主流程
def regen(src, dst, engine="optcuts", upper_bound=2.5, pack=True, pack_margin=0.002,
          protect=None, seam_weight=8,
          uvgami=DEFAULT_UVGAMI, blender=DEFAULT_BLENDER, do_tidy=True, log=None):
    if blender is None:
        blender = DEFAULT_BLENDER
    steps = []
    tmpdir = tempfile.mkdtemp(prefix="uvregen_")
    try:
        cur = src
        stem = os.path.splitext(os.path.basename(src))[0]
        if do_tidy:
            V, VT, F = read_obj(src)
            V2, VT2, F2, rep = tidy(V, VT, F)
            cur = os.path.join(tmpdir, stem + ".obj")   # 保留 stem：OptCuts 用 stem 拼输出名
            write_obj(cur, V2, VT2, F2)
            steps.append({"step": "tidy", **rep})
        out = os.path.join(tmpdir, "engine.obj")
        if engine == "optcuts":
            if not BLENDER_PY:
                blender_path.find()
            run_optcuts(cur, out, upper_bound, uvgami, log=log,
                        protect=protect, seam_weight=seam_weight)
        elif engine == "xatlas":
            run_xatlas(cur, out)
        elif engine == "smart":
            blender_script(BLENDER_SMART, [cur, out], blender)
        elif engine == "none":
            shutil.copy(cur, out)
        else:
            raise SystemExit("未知 engine %s" % engine)
        steps.append({"step": "engine", "engine": engine, "upper_bound": upper_bound if engine == "optcuts" else None})
        final = out
        if pack:
            packed = os.path.join(tmpdir, "packed.obj")
            blender_script(BLENDER_PACK, [out, packed, str(pack_margin)], blender)
            final = packed
            steps.append({"step": "pack", "margin": pack_margin})
        shutil.copy(final, dst)
        Vm, Fm, UVm, UVpm = uv_seam_metrics.load_obj(dst)
        scale = 1000.0 if np.abs(Vm).max() < 10 else 1.0      # 米制资产换到 mm，和 CLI 同口径
        res, _cid, _dist = uv_seam_metrics.measure(Vm * scale, Fm, UVpm, UVm, label="regen")
        res = dict(res)
        return {"src": os.path.basename(src), "dst": dst, "steps": steps, "metrics": res}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="一条命令重出 UV（optcuts/xatlas/smart）+ 打包 + 读数")
    ap.add_argument("obj")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--engine", default="optcuts", choices=["optcuts", "xatlas", "smart", "none"])
    ap.add_argument("--u", dest="upper_bound", type=float, default=2.5, help="OptCuts 畸变上界，默认 2.5")
    ap.add_argument("--protect", default=None,
                    help="缝规避带（只对 optcuts）：\"y0:y1[:front]\" 或三向盒 \"x0:x1,y0:y1,z0:z1\"（mm）")
    ap.add_argument("--seam-weight", dest="seam_weight", type=int, default=8,
                    help="--protect 的权重上限（引擎 -s），默认 8")
    ap.add_argument("--no-pack", action="store_true")
    ap.add_argument("--pack-margin", type=float, default=0.002)
    ap.add_argument("--no-tidy", action="store_true")
    ap.add_argument("--uvgami", default=os.environ.get("UVGAMI_DIR", DEFAULT_UVGAMI))
    ap.add_argument("--blender", default=DEFAULT_BLENDER)
    ap.add_argument("--log", default=None)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    dst = args.out or (os.path.splitext(args.obj)[0] + "_%s.obj" % args.engine)
    rep = regen(args.obj, dst, engine=args.engine, upper_bound=args.upper_bound,
                protect=args.protect, seam_weight=args.seam_weight,
                pack=not args.no_pack, pack_margin=args.pack_margin, uvgami=args.uvgami,
                blender=args.blender, do_tidy=not args.no_tidy, log=args.log)
    m = rep["metrics"]
    print("UVREGEN %-18s → %s｜%s｜岛 %d｜缝密度 %.2f｜p95 %.2f max %.2f｜折边 %.1f%%"
          % (rep["src"], os.path.basename(dst), args.engine, m["charts"],
             m["seam_per_sqrt_area"], m["dist_p95"], m["dist_max"],
             m["seam_on_crease_frac"] * 100))
    if args.json:
        write_json(args.json, rep, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(exit_cli(main))
