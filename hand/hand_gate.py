"""手区五条门禁（§二十.129 冻结 + §二十.129.2 实施口径）。
G3 分母 = MASK-v1（DOMAIN-v1 只管 crosstalk，两者不可互换）。
G5 按几何存在性三拆：A 有几何必须有权重(assert) / B 无几何只 log / C 手链总质量 ≥ 基线(assert)。
mask.json 只作交叉校验：门禁按冻结参数独立重算，不一致直接 INCOMPARABLE。
用法: blender -b -P _rigcheck/hand_gate.py -- <候选.blend> [<基线.blend>]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, os, json, hashlib
from rigcheck_util import read_json, run_capture, git_argv  # noqa: E402
import hand_region as HR
from core.geom import bone_available
from core.geom import seg_dist as core_seg_dist
from mathutils import Vector

A = sys.argv[sys.argv.index("--") + 1:]
CAND = A[0]
BASE = A[1] if len(A) > 1 else None
FING_PRE = ("DEF-f_index.", "DEF-f_middle.", "DEF-f_ring.", "DEF-f_pinky.", "DEF-thumb.")
ALLOW_SKEW = os.environ.get("RIGCHECK_ALLOW_SKEW", "0") == "1"
EXIST_RAD = 0.6


def load(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    o = bpy.data.objects["Body"]
    rig = o.find_armature()
    gi = {g.index: g.name for g in o.vertex_groups}
    W = [{gi.get(ge.group, ""): ge.weight for ge in v.groups if ge.weight > 0} for v in o.data.vertices]
    co = [o.matrix_world @ v.co for v in o.data.vertices]
    return o, rig, W, co


def head():
    try:
        return run_capture(git_argv(None, "rev-parse", "HEAD"),
                           cwd=os.path.dirname(os.path.abspath(__file__)), check=True).stdout.strip()
    except Exception:
        return "unknown"


def chain_static(rig, side):
    out = {"DEF-hand." + side, "DEF-palm." + side}
    for b in rig.data.bones:
        if b.name.startswith(FING_PRE) and b.name.endswith("." + side):
            out.add(b.name)
    return out


def seg_dist(p, h, t):
    """兼容包装：距离计算走 core.geom 唯一实现，额外返回骨长（本文件历史签名）。"""
    return core_seg_dist(p, h, t), ((t - h).length or 1e-9)


o, rig, W, co = load(CAND)
H = head()
MJ = None
mp = CAND + ".mask.json"
if os.path.exists(mp):
    MJ = read_json(mp)
    meta = MJ.get("meta", {})
    if meta.get("generator_commit") and meta["generator_commit"] != H and not ALLOW_SKEW:
        print("GATE INCOMPARABLE commit 不一致：mask=%s HEAD=%s" % (meta["generator_commit"][:8], H[:8]))
        sys.exit(0)

# —— A0 前置门（§二十.132）：远端手链骨段是否真的贴着网格 ——
_A0LIST = [b for b in rig.data.bones.keys()
            if b in ("DEF-hand.L", "DEF-hand.R") or b.startswith(FING_PRE)]
_bad = []
for _bn in _A0LIST:
    _b = rig.data.bones[_bn]
    _r = bone_available(co, rig.matrix_world @ _b.head_local, rig.matrix_world @ _b.tail_local)
    if not _r["ok"]:
        _bad.append((_bn, _r["a0"], round(_r["ratio"], 2)))
if len(_bad) >= 8:
    print("GATE HAND_RIG_UNUSABLE A0 判红 %d/%d 远端手链骨（例：%s）" % (
        len(_bad), len(_A0LIST), ", ".join("%s(a0=%d,r=%.2f)" % b for b in _bad[:3])))
    sys.exit(3)
print("GATE A0 ok 判红=%d/%d" % (len(_bad), len(_A0LIST)))

res = {}
for side in "LR":
    b = rig.data.bones["DEF-hand." + side]
    fr = HR.palm_frame(co, rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local)
    idx = HR.mask_indices(co, fr)
    dg = HR.digest(idx)
    if MJ is not None:
        ref = MJ.get(side, [])
        if HR.digest(ref) != dg and not ALLOW_SKEW:
            print("GATE INCOMPARABLE %s mask skew: json=%d(%s) 重算=%d(%s)" % (
                side, len(ref), HR.digest(ref), len(idx), dg))
            sys.exit(0)
    hk = "DEF-hand." + side
    ch = chain_static(rig, side)
    hv, t1 = [], 0
    for i in idx:
        hv.append(W[i].get(hk, 0.0))
        top = max(W[i], key=W[i].get) if W[i] else ""
        if top in ch:
            t1 += 1
    hv.sort()
    res[side] = dict(n=len(idx), p50=hv[len(hv) // 2] if hv else 0.0,
                     p10=hv[int(len(hv) * 0.1)] if hv else 0.0,
                     mx=max(hv) if hv else 0.0, t1=t1 / max(1, len(idx)), h=hv)
    print("G  %-22s %s MASK-v1 n=%d p50=%.2f p10=%.2f max=%.2f top1_chain=%.3f sha=%s" % (
        CAND.split("/")[-1][:22], side, len(idx), res[side]["p50"], res[side]["p10"],
        res[side]["mx"], res[side]["t1"], dg))

# G1 / G2（G2 承载量用 p10，避开天花板）
g1 = all(res[s]["p50"] >= 0.3 for s in "LR")
g2 = abs(res["L"]["p10"] - res["R"]["p10"]) <= 0.1
# G3：MASK-v1 内 top1 属手链
g3 = all(res[s]["mx"] >= 0.6 and res[s]["t1"] >= 0.95 for s in "LR")

# G5：三子条件
mass = sum(sum(v for k, v in W[i].items() if k in chain_static(rig, "L") | chain_static(rig, "R"))
           for i in range(len(W)))
geom, empty, missing = 0, [], []
chain_all = sorted(chain_static(rig, "L") | chain_static(rig, "R"))
SEG = {}
for bn in list(chain_all):
    if bn not in rig.data.bones:
        chain_all.remove(bn); continue
    bb = rig.data.bones[bn]
    SEG[bn] = (rig.matrix_world @ bb.head_local, rig.matrix_world @ bb.tail_local)
own = {bn: 0 for bn in chain_all}          # 最近骨归属计数（几何存在性）
for c in co:
    best, bn0 = 1e9, None
    for bn, (h0, t0) in SEG.items():
        d, _L = seg_dist(c, h0, t0)
        if d < best:
            best, bn0 = d, bn
    if bn0:
        own[bn0] += 1
for bn in chain_all:
    if bn.startswith("DEF-palm."):
        continue
    have = own[bn] > 0
    gi = o.vertex_groups.get(bn)
    wsum = 0.0
    if gi:
        for v in o.data.vertices:
            for ge in v.groups:
                if ge.group == gi.index:
                    wsum += ge.weight
                    break
    if have:
        geom += 1
        if wsum <= 0:
            missing.append(bn)
    else:
        empty.append(bn)
print("G5 有几何=%d 无几何=%d 有几何但无权重=%d 手链总质量=%.1f" % (geom, len(empty), len(missing), mass))
if empty:
    print("G5 no_geometry: %s" % ",".join(empty))
if missing:
    print("G5 missing_weight: %s" % ",".join(missing))

base_mass = None
if BASE:
    o2, rig2, W2, co2 = load(BASE)
    base_mass = sum(sum(v for k, v in W2[i].items() if k in chain_static(rig2, "L") | chain_static(rig2, "R"))
                    for i in range(len(W2)))
    print("G5 基线手链总质量=%.1f" % base_mass)
g5a = len(missing) == 0
g5c = base_mass is None or mass >= base_mass * 0.999

print("GATE %-22s G1=%s G2=%s G3=%s G5a=%s G5c=%s" % (
    CAND.split("/")[-1][:22], g1, g2, g3, g5a, g5c))
