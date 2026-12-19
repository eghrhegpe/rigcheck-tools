# AI生成
"""hair_weight_field.py — 发件权重场：按 z 连续过渡，消掉「邻壳张缝」

为什么存在（2026-12-11 用户一句话点出来的）：
  「全刚体的时候没缝，一接物理就很大缝」。实测印证：8974 组「bind 时相邻 ≤2.5mm」的异壳顶点对，
  开弹簧后 16.3% 张开 >3mm、p99 30mm、max 32.3mm —— 正好等于发链垂落量。
  根因不是几何（卡片本身贴合），是**0/1 硬权重**：一张卡整片挂发链（下垂 33mm），旁边那张整片挂 Head（不动），
  两张卡就撕开 30mm 的缝。之前 C7b 只查「壳内」混权，查不到「壳与壳之间」。

做法：权重改成位置的连续函数，相邻卡同 z 就同权，缝自然不张。
  · 沿链：u=(TOP-z)/(TOP-BOT)，三角权重分给 hairF/B_01..03；
  · 前后：按顶点 x 在两条链根之间的位置线性混合 hairF / hairB；
  · 发根留 HEAD_ANCHOR 比例的 Head 权重（防整片漂）。
实测（交付件）：邻壳缝 p99 30mm → 0.05mm、>3mm 从 16.3% → 0%；静息垂落 32.9 → 32.6mm（幅度没丢）。

用法：
  python3 _rigcheck/hair_weight_field.py <blend> --out <blend> [--top 0.95] [--bottom 0.67] [--anchor 0.25]
注意：会**覆盖**发件在这 7 根骨上的权重；原文件先备份。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))  # noqa: E402
from proc_io import run_capture  # noqa: E402


import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# Blender 可执行文件走唯一实现（blender_path，R9-F4）：硬编码安装位换机器就崩，
# 而这里是"外层普通 python 编排、内层 blender -P 本文件"的双模脚本，路径错了只在真跑时炸。
sys.path.insert(0, HERE)   # Blender 里 -P 不会自动加脚本目录，import 兄弟模块前必须显式加
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from infrastructure.registry.blender_path import require as _require, blender_argv  # noqa: E402


def _blender():
    return _require(2)   # 唯一实现：blender_path.require（2 = 拒判/缺前置）
BONES = ["hairF_01", "hairF_02", "hairF_03", "hairB_01", "hairB_02", "hairB_03", "Head"]


def run_inside(a):
    import addon_utils
    import bpy

    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=a.blend)
    arm = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"][0]
    hair = max((o for o in bpy.context.scene.objects if o.type == "MESH"
                and any(g.name.upper().startswith("HAIR") for g in o.vertex_groups)),
               key=lambda o: len(o.data.vertices))
    me = hair.data
    vg = {n: (hair.vertex_groups.get(n) or hair.vertex_groups.new(name=n)) for n in BONES}
    # 统一坐标：骨根与顶点都换到网格局部空间再做插值（审查 P0：混用世界/局部会随变换漂移）
    M_hair_from_arm = hair.matrix_world.inverted() @ arm.matrix_world
    xf = sum((M_hair_from_arm @ arm.data.bones[n].head_local).x for n in BONES[:3]) / 3.0
    xb = sum((M_hair_from_arm @ arm.data.bones[n].head_local).x for n in BONES[3:6]) / 3.0
    span = max(1e-6, a.top - a.bottom)
    bone_names = {vg.index: nm for nm, vg in ((n, hair.vertex_groups.get(n)) for n in BONES) if vg}
    for v in me.vertices:
        u = max(0.0, min(1.0, (a.top - v.co.z) / span))
        w = [0.0, 0.0, 0.0]
        s = u * 2.0
        i = min(1, int(s))
        f = s - i
        w[i] += 1 - f
        w[min(2, i + 1)] += f
        t = 0.0 if abs(xf - xb) < 1e-6 else max(0.0, min(1.0, (v.co.x - xb) / (xf - xb)))
        wF = [t * x for x in w]
        wB = [(1 - t) * x for x in w]
        head = a.anchor * (1 - u)
        tot = sum(wF) + sum(wB) + head
        # 完整重建该顶点权重：先清非目标骨旧权重，再写 7 根目标骨（审查 P0：旧权重残留）
        for g in list(v.groups):
            name = bone_names.get(g.group)
            if name is None:
                hair.vertex_groups[g.group].remove([v.index])
        for n, x in zip(BONES[:3], wF):
            vg[n].add([v.index], x / tot, "REPLACE")
        for n, x in zip(BONES[3:6], wB):
            vg[n].add([v.index], x / tot, "REPLACE")
        vg["Head"].add([v.index], head / tot, "REPLACE")
    print("WEGFIELD done verts=%d top=%.3f bottom=%.3f anchor=%.2f" % (len(me.vertices), a.top, a.bottom, a.anchor))
    bpy.ops.wm.save_as_mainfile(filepath=a.out)
    return 0


def main(argv):
    if "--" in sys.argv:
        argv = sys.argv[sys.argv.index("--") + 1:]
    inside = "--inside" in argv
    argv = [x for x in argv if x != "--inside"]
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--out", required=True)
    ap.add_argument("--top", type=float, default=0.95)
    ap.add_argument("--bottom", type=float, default=0.67)
    ap.add_argument("--anchor", type=float, default=0.25)
    a = ap.parse_args(argv)
    if inside:
        return run_inside(a)
    if not os.path.exists(a.blend):
        print("WEGFIELD 输入错：%s 不存在" % a.blend)
        return 2
    cmd = blender_argv(_blender(), os.path.abspath(__file__),
                       a.blend, "--inside", "--out", a.out, "--top", str(a.top),
                       "--bottom", str(a.bottom), "--anchor", str(a.anchor),
                       factory_startup=True, exit_code="1")
    r = run_capture(cmd)
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("WEGFIELD"):
            print(ln)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
