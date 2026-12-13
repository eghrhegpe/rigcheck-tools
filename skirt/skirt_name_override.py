"""按显式对象/骨名重建候选集——把写死的 tripo_part_* / L_Thigh 换成调用方给的名字。

只重建 lib 的 SKIRT_OBJS / LEG_OBJS / LEGNAMES / GRP / CAND，不改 lib 内部实现。
这是「边界层名字归一化」的第一小步：先能按名字跑，再谈语义角色映射。

miko 那件（.work/tripo_h35_miko_2026-12-08/card1_chain_skirt.blend）实测：
  skirt=cloth_long, legs=leg_L,leg_R, legbones=DEF-thigh.L,DEF-shin.L,...
  换名后 REST 4.47mm/12 点、左大腿抬 45° 19.47mm/114 点；不换名则 n_skirts=0 → NO_MEASURE。

GRP/CAND 的建表口径只在 `skirt_pen_core` 一处（2026-12-14 收敛），这里不再抄一份。
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import skirt_pen_core as core


def apply(libmod, bpy, skirt_names, leg_names, legbones=None):
    """按名字重建 libmod 的候选集，返回 (chain_names, cand_counts)。"""
    libmod.SKIRT_OBJS = [bpy.data.objects[n] for n in skirt_names if n in bpy.data.objects]
    libmod.LEG_OBJS = [bpy.data.objects[n] for n in leg_names if n in bpy.data.objects]
    if legbones:
        libmod.LEGNAMES = [b for b in legbones if b]

    chain = libmod.CHAIN
    libmod.GRP = core.bone_vertex_table(libmod.SKIRT_OBJS, [pb.name for pb in chain])
    libmod.CAND = core.candidate_table(libmod.SKIRT_OBJS, libmod.GRP)
    return [pb.name for pb in chain], [len(c) for _, c in libmod.CAND]


def parse_argv(argv, flags=("--objs", "--legs", "--legbones")):
    """解析 `<tag> [KEY=value] [--flag value]`。

    返回 `(opts, tag, kv)`：`opts` 只含声明的 flag（缺省 None），`kv` 是等号键原样字符串，
    由调用方按自己的类型转（THRESH 是 float、BONE 是 str，混在一个解析器里更难读）。
    """
    opts = {f: None for f in flags}
    tag, kv, i = None, {}, 0
    while i < len(argv):
        a = argv[i]
        if a in opts and i + 1 < len(argv):
            opts[a] = argv[i + 1]
            i += 2
            continue
        if not a.startswith("--") and "=" in a:
            k, v = a.split("=", 1)
            kv[k] = v
        elif not a.startswith("--"):
            tag = a
        i += 1
    return opts, tag, kv


def split_names(opts):
    """`--objs / --legs / --legbones` 三串逗号名 → 三个 list（空项丢掉）。"""
    def _sp(x):
        return [s for s in (x or "").split(",") if s]

    return _sp(opts.get("--objs")), _sp(opts.get("--legs")), _sp(opts.get("--legbones"))


def pop_flags(argv, flags=("--objs", "--legs", "--legbones")):
    """把 `--flag value` 从位置参数里摘出来，返回 `(剩余位置参数, opts)`。

    求解器（`skirt_pen_fix`）的入参是「out.blend DEG ITERS ...」的顺序表，
    不能套 `parse_argv` 的 `<tag>` 语义，所以单独给一个非破坏性摘取。
    """
    keep, opts, i = [], {f: None for f in flags}, 0
    while i < len(argv):
        a = argv[i]
        if a in opts and i + 1 < len(argv):
            opts[a] = argv[i + 1]
            i += 2
            continue
        keep.append(a)
        i += 1
    return keep, opts
