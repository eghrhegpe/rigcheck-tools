# AI生成
"""hair_wind_test.py — 方向扰动响应测试：重力方向扫角 + 分束读数

为什么存在（2026-12-11）：
  之前只测过静态垂落（sag），从没跑过方向扰动。VRM 弹簧里**唯一的力入口就是 gravity_dir**
  —— 把重力方向在 N 帧内扫 40°，验证发链响应/收敛（审查 P1：这是方向扰动响应，
  不是真实侧风——真实风与速度相关、有空气动力模型，本测试不含）。
  没有这一步，"飘得好不好"就只能靠静图猜。

判据口径（都在同一进程里取，基准必须在 `enable_animation` 之前）：
  · sag：静息漂移，按**束**取 max —— 全局均值会把单片 50mm 的离群掩盖（实测颈后一片 51.5mm、均值 4.5mm）；
  · gust：风峰相对静息的位移，同样按束取；
  · 默认只读链上有权重的顶点，`--all` 连 Head 刚性一起看（用于证明"没骨的确实不动"）。

用法：
  python3 _rigcheck/hair_wind_test.py x_spring.blend [--settle 30] [--gust 40] [--hold 8] [--json]
退出码：0 跑通；2 输入错/无弹簧链。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))  # noqa: E402
from proc_io import run_capture  # noqa: E402


import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# Blender 可执行文件走唯一实现（blender_path，R9-F4）：硬编码安装位换机器就崩，
# 而这里是"外层普通 python 编排、内层 blender -P 本文件"的双模脚本，路径错了只在真跑时炸。
sys.path.insert(0, HERE)   # Blender 的 -P 不会把脚本目录加进 sys.path，import 兄弟模块前必须显式加
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from infrastructure.registry.blender_path import require as _require, blender_argv  # noqa: E402


def _blender():
    return _require(2)   # 唯一实现：blender_path.require（2 = 拒判/缺前置）


def run_inside(args):
    import addon_utils
    import bpy

    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=args.blend)
    arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    hair = max((o for o in bpy.data.objects if o.type == "MESH"
                and any(g.name.upper().startswith("HAIR") for g in o.vertex_groups)),
               key=lambda o: len(o.data.vertices))
    me = hair.data
    ids = {g.index for g in hair.vertex_groups if g.name.upper().startswith("HAIR")}
    on_chain = [v.index for v in me.vertices
                if sum(g.weight for g in v.groups if g.group in ids) > 0.01]
    sel = list(range(len(me.vertices))) if args.all else on_chain

    # 连通壳 → 用于「按束取 max」（单片离群不被均值吃掉）
    par = list(range(len(me.vertices)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for e in me.edges:
        a, b = find(e.vertices[0]), find(e.vertices[1])
        if a != b:
            par[a] = b
    shell_of = {v.index: find(v.index) for v in me.vertices}

    def ev():
        dg = bpy.context.evaluated_depsgraph_get()
        ob = hair.evaluated_get(dg)
        m = ob.to_mesh()
        out = [ob.matrix_world @ v.co for v in m.vertices]
        ob.to_mesh_clear()
        return out

    sc = bpy.context.scene
    sb = arm.data.vrm_addon_extension.spring_bone1
    if not len(sb.springs):
        print("HAIRWIND REFUSED 没有弹簧链（先跑 hair_spring.py SAVE_BLEND=1）")
        return 2

    sc.frame_set(1)
    rest = ev()
    sb.enable_animation = True
    for f in range(2, 2 + args.settle):
        sc.frame_set(f)
    settled = ev()

    def set_gust(deg):
        a = math.radians(deg)
        for sp in sb.springs:
            for j in sp.joints:
                j.gravity_dir = (math.sin(a), 0.0, -math.cos(a))

    for f in range(2 + args.settle, 2 + args.settle + args.gust_frames):
        t = (f - 2 - args.settle) / float(args.gust_frames)
        set_gust(args.gust * (0.5 - 0.5 * math.cos(math.pi * t)))
        sc.frame_set(f)
    for f in range(2 + args.settle + args.gust_frames,
                   2 + args.settle + args.gust_frames + args.hold):
        sc.frame_set(f)
    moved = ev()

    sag = [(settled[i] - rest[i]).length * 1000 for i in sel]
    gust = [(moved[i] - settled[i]).length * 1000 for i in sel]
    per_shell = {}
    for k, i in enumerate(sel):
        s = shell_of[i]
        per_shell.setdefault(s, [0.0, 0.0])
        per_shell[s][0] = max(per_shell[s][0], sag[k])
        per_shell[s][1] = max(per_shell[s][1], gust[k])
    worst = sorted(per_shell.items(), key=lambda kv: -kv[1][0])[:3]

    def q(v, p):
        v = sorted(v)
        return round(v[min(len(v) - 1, int(len(v) * p))], 1)

    r = {
        "file": os.path.basename(args.blend), "verts_on_chain": len(on_chain),
        "sag": {"mean": round(sum(sag) / len(sag), 1), "p99": q(sag, 0.99), "max": round(max(sag), 1)},
        "gust": {"mean": round(sum(gust) / len(gust), 1), "p99": q(gust, 0.99), "max": round(max(gust), 1)},
        "worst_shells": [{"n": len([1 for i in sel if shell_of[i] == s]),
                          "sag": round(v[0], 1), "gust": round(v[1], 1)} for s, v in worst],
        "springs": len(sb.springs), "gust_deg": args.gust,
    }
    print(json.dumps(r, ensure_ascii=False))
    return 0


def main(argv):
    if "--" in sys.argv:                      # blender -P 传参：只取 "--" 之后
        argv = sys.argv[sys.argv.index("--") + 1:]
    inside = "--inside" in argv
    argv = [x for x in argv if x != "--inside"]
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--settle", type=int, default=30)
    ap.add_argument("--gust", type=float, default=40.0, help="重力方向扫过的角度（方向扰动响应）")
    ap.add_argument("--gust-frames", type=int, default=24)
    ap.add_argument("--hold", type=int, default=8)
    ap.add_argument("--all", action="store_true", help="连 Head 刚性顶点一起统计")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.settle < 1 or a.gust_frames < 1 or a.hold < 0:
        ap.error("--settle/--gust-frames must be >= 1 and --hold >= 0")
    if inside:
        return run_inside(a)
    if not os.path.exists(a.blend):
        print("HAIRWIND 输入错：%s 不存在" % a.blend)
        return 2
    args = [a.blend, "--inside", "--settle", str(a.settle), "--gust", str(a.gust),
            "--gust-frames", str(a.gust_frames), "--hold", str(a.hold)]
    if a.all:
        args.append("--all")
    p = run_capture(blender_argv(_blender(), os.path.abspath(__file__), *args,
                                 factory_startup=True, exit_code="1"))
    for ln in (p.stdout or "").splitlines():
        if ln.startswith("{") or ln.startswith("HAIRWIND"):
            print(ln)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
