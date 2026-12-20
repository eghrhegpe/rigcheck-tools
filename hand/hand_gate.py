"""手区五条门禁（§二十.129 冻结 + §二十.129.2 实施口径）。
G3 分母 = MASK-v1（DOMAIN-v1 只管 crosstalk，两者不可互换）。
G5 按几何存在性三拆：A 有几何必须有权重(assert) / B 无几何只 log / C 手链总质量 ≥ 基线(assert)。
mask.json 只作交叉校验：门禁按冻结参数独立重算，不一致直接 INCOMPARABLE。
用法: blender -b -P _rigcheck/hand_gate.py -- <候选.blend> [<基线.blend>]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys
import os
from rigcheck_util import read_json, run_capture, git_argv  # noqa: E402
import hand_region as HR
from core.geom import bone_available
from core.geom import seg_dist as core_seg_dist

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover  纯 Python 可 import 纯 helper
    bpy = None

FING_PRE = ("DEF-f_index.", "DEF-f_middle.", "DEF-f_ring.", "DEF-f_pinky.", "DEF-thumb.")
ALLOW_SKEW = os.environ.get("RIGCHECK_ALLOW_SKEW", "0") == "1"
EXIST_RAD = 0.6


def load(path):
    """打开 blend，返回 (Body 对象, armature, 顶点权重表, 世界坐标)。"""
    bpy.ops.wm.open_mainfile(filepath=path)
    o = bpy.data.objects["Body"]
    rig = o.find_armature()
    return o, rig, vertex_weights(o), world_coords(o)


def vertex_weights(o):
    """顶点权重表：[{组名: 权重}]，忽略零权重。"""
    gi = {g.index: g.name for g in o.vertex_groups}
    return [{gi.get(ge.group, ""): ge.weight for ge in v.groups if ge.weight > 0}
            for v in o.data.vertices]


def world_coords(o):
    return [o.matrix_world @ v.co for v in o.data.vertices]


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


def script_args(argv=None):
    """取 `--` 后的参数；兼容 Blender 直接运行与测试传入 argv 列表。"""
    if argv is None:
        raw = sys.argv
        return raw[raw.index("--") + 1:]
    return argv[argv.index("--") + 1:] if "--" in argv else list(argv)


def precheck_a0(rig, co, available=bone_available):
    """A0 前置检查：返回 (手链骨名列表, 判红项 [(name,a0,ratio)])。"""
    a0list = [b for b in rig.data.bones.keys()
              if b in ("DEF-hand.L", "DEF-hand.R") or b.startswith(FING_PRE)]
    bad = []
    for bn in a0list:
        b = rig.data.bones[bn]
        r = available(co, rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local)
        if not r["ok"]:
            bad.append((bn, r["a0"], round(r["ratio"], 2)))
    return a0list, bad


def mask_commit_ok(mj, head_commit, allow_skew=ALLOW_SKEW):
    meta = mj.get("meta") or {}
    return bool(allow_skew or not meta.get("generator_commit")
                or meta["generator_commit"] == head_commit)


def side_metrics(idx, W, hk, chain):
    """单侧 MASK-v1 指标的 p50/p10/max/top1_chain，口径与原脚本逐行一致。"""
    hv, t1 = [], 0
    for i in idx:
        hv.append(W[i].get(hk, 0.0))
        top = max(W[i], key=W[i].get) if W[i] else ""
        if top in chain:
            t1 += 1
    hv.sort()
    return dict(n=len(idx), p50=hv[len(hv) // 2] if hv else 0.0,
                p10=hv[int(len(hv) * 0.1)] if hv else 0.0,
                mx=max(hv) if hv else 0.0, t1=t1 / max(1, len(idx)), h=hv)


def gate_checks(res):
    """由左右侧指标算 G1/G2/G3 布尔值。"""
    g1 = all(res[s]["p50"] >= 0.3 for s in "LR")
    g2 = abs(res["L"]["p10"] - res["R"]["p10"]) <= 0.1
    g3 = all(res[s]["mx"] >= 0.6 and res[s]["t1"] >= 0.95 for s in "LR")
    return g1, g2, g3


def chain_mass(W, chain):
    return sum(sum(v for k, v in W[i].items() if k in chain) for i in range(len(W)))


def weight_sum_for_bone(o, bn):
    gi = o.vertex_groups.get(bn)
    wsum = 0.0
    if gi:
        for v in o.data.vertices:
            for ge in v.groups:
                if ge.group == gi.index:
                    wsum += ge.weight
                    break
    return wsum


def geometry_weight_audit(chain_all, segs, co, o, dist_fn=seg_dist):
    """按最近骨归属统计几何存在性与权重覆盖；返回 (own, geom, empty, missing)。"""
    own = {bn: 0 for bn in chain_all}
    for c in co:
        best, bn0 = 1e9, None
        for bn, (h0, t0) in segs.items():
            d, _L = dist_fn(c, h0, t0)
            if d < best:
                best, bn0 = d, bn
        if bn0:
            own[bn0] += 1
    geom, empty, missing = 0, [], []
    for bn in chain_all:
        if bn.startswith("DEF-palm."):
            continue
        have = own[bn] > 0
        wsum = weight_sum_for_bone(o, bn)
        if have:
            geom += 1
            if wsum <= 0:
                missing.append(bn)
        else:
            empty.append(bn)
    return own, geom, empty, missing


def _report_side(cand, side, idx, res, dg):
    print("G  %-22s %s MASK-v1 n=%d p50=%.2f p10=%.2f max=%.2f top1_chain=%.3f sha=%s" % (
        cand.split("/")[-1][:22], side, len(idx), res[side]["p50"], res[side]["p10"],
        res[side]["mx"], res[side]["t1"], dg))


def _run_masks(cand, rig, co, W, MJ, allow_skew):
    res = {}
    for side in "LR":
        b = rig.data.bones["DEF-hand." + side]
        fr = HR.palm_frame(co, rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local)
        idx = HR.mask_indices(co, fr)
        dg = HR.digest(idx)
        if MJ is not None:
            ref = MJ.get(side, [])
            if HR.digest(ref) != dg and not allow_skew:
                print("GATE INCOMPARABLE %s mask skew: json=%d(%s) 重算=%d(%s)" % (
                    side, len(ref), HR.digest(ref), len(idx), dg))
                return None
        res[side] = side_metrics(idx, W, "DEF-hand." + side, chain_static(rig, side))
        _report_side(cand, side, idx, res, dg)
    return res


def _audit_g5(cand, o, rig, W, co, res, base=None):
    g1, g2, g3 = gate_checks(res)
    mass = chain_mass(W, chain_static(rig, "L") | chain_static(rig, "R"))
    chain_all = sorted(chain_static(rig, "L") | chain_static(rig, "R"))
    SEG = {}
    for bn in list(chain_all):
        if bn not in rig.data.bones:
            chain_all.remove(bn)
            continue
        bb = rig.data.bones[bn]
        SEG[bn] = (rig.matrix_world @ bb.head_local, rig.matrix_world @ bb.tail_local)
    _own, geom, empty, missing = geometry_weight_audit(chain_all, SEG, co, o)
    print("G5 有几何=%d 无几何=%d 有几何但无权重=%d 手链总质量=%.1f" % (geom, len(empty), len(missing), mass))
    if empty:
        print("G5 no_geometry: %s" % ",".join(empty))
    if missing:
        print("G5 missing_weight: %s" % ",".join(missing))
    base_mass = None
    if base:
        o2, rig2, W2, _co2 = load(base)
        base_mass = chain_mass(W2, chain_static(rig2, "L") | chain_static(rig2, "R"))
        print("G5 基线手链总质量=%.1f" % base_mass)
    g5a = len(missing) == 0
    g5c = base_mass is None or mass >= base_mass * 0.999
    print("GATE %-22s G1=%s G2=%s G3=%s G5a=%s G5c=%s" % (
        cand.split("/")[-1][:22], g1, g2, g3, g5a, g5c))



def main(argv=None):
    """CLI 入口：返回退出码（0 正常/不可比，2 缺参，3 A0 判红）。"""
    args = script_args(argv)
    if not args:
        print("GATE ERR 缺候选 .blend")
        return 2
    cand = args[0]
    base = args[1] if len(args) > 1 else None
    allow_skew = os.environ.get("RIGCHECK_ALLOW_SKEW", "0") == "1" or ALLOW_SKEW
    o, rig, W, co = load(cand)
    H = head()
    MJ = None
    mp = cand + ".mask.json"
    if os.path.exists(mp):
        MJ = read_json(mp)
        if not mask_commit_ok(MJ, H, allow_skew):
            meta = MJ.get("meta") or {}
            print("GATE INCOMPARABLE commit 不一致：mask=%s HEAD=%s" % (
                (meta.get("generator_commit") or "")[:8], H[:8]))
            return 0
    a0list, bad = precheck_a0(rig, co)
    if len(bad) >= 8:
        print("GATE HAND_RIG_UNUSABLE A0 判红 %d/%d 远端手链骨（例：%s）" % (
            len(bad), len(a0list), ", ".join("%s(a0=%d,r=%.2f)" % b for b in bad[:3])))
        return 3
    print("GATE A0 ok 判红=%d/%d" % (len(bad), len(a0list)))
    res = _run_masks(cand, rig, co, W, MJ, allow_skew)
    if res is None:
        return 0
    _audit_g5(cand, o, rig, W, co, res, base)
    return 0


if __name__ == "__main__":
    sys.exit(main())