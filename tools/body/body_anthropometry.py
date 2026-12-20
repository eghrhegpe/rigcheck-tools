# -*- coding: utf-8 -*-
"""anthropometry.py — 未绑定源网格的人体测量（只吃几何，不碰绑定）

新阶段口径（§58）：**网格侧**可以做人体测量，**骨架侧**仍按 §二十.141 禁止外部公式。
两者分开量、分开报，不得互相套用 —— 这正是 §54–§57 连翻四次的根因。

可测量（全部按件自身 H 归一）：
  head_h    头顶到颈部最窄处
  shoulder  0.74–0.80H 处的最大横向宽度
  crotch    裆高（0.18–0.34H 内仍分腿的最高层）
  knee      0.22–0.34H 内腿柱宽度局部最大（膝）
  ankle     0.02–0.10H 内宽度局部最小（踝）
  hip_girth / waist_girth  复用 body_metrics.girth

参考带（成人女性近似，教科书级，**只做 sanity，不入任何门禁**）：
  head_h  0.125–0.135 | shoulder 0.220–0.245 | crotch 0.450–0.480
  knee    0.275–0.295 | ankle    0.035–0.045

用法：
  blender -b -P anthropometry.py -- a.obj [b.obj ...] [--json out.json]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
import bpy
import sys
import os
import json

from core.cli import payload as _argv  # noqa: E402
from tools.body import body_metrics as BM

BAND = dict(head_h=(0.125, 0.135), shoulder=(0.220, 0.245), crotch=(0.450, 0.480),
            knee=(0.275, 0.295), ankle=(0.035, 0.045))


def layer_extent(co, z0, H, pct, band=0.006):
    seg = [abs(c.x) / H for c in co if z0 + (pct - band) * H <= c.z < z0 + (pct + band) * H]
    if len(seg) < 12:
        return None
    return max(seg) * 2.0


def argmin_pct(co, z0, H, lo, hi, n=40):
    best = None
    for i in range(n + 1):
        p = lo + (hi - lo) * i / n
        w = layer_extent(co, z0, H, p)
        if w is None:
            continue
        if best is None or w < best[1]:
            best = (p, w)
    return best


def argmax_pct(co, z0, H, lo, hi, n=40):
    best = None
    for i in range(n + 1):
        p = lo + (hi - lo) * i / n
        w = layer_extent(co, z0, H, p)
        if w is None:
            continue
        if best is None or w > best[1]:
            best = (p, w)
    return best


def crotch_pct(co, z0, H):
    got = None
    for lo in [0.16 + 0.01 * i for i in range(20)]:
        seg = sorted(c.x for c in co if z0 + (lo - 0.006) * H <= c.z < z0 + (lo + 0.006) * H)
        if len(seg) < 20:
            continue
        gaps = [(seg[i + 1] - seg[i], i) for i in range(len(seg) - 1)]
        g, i = max(gaps)
        if 0.012 * H < g < 0.14 * H and abs((seg[i] + seg[i + 1]) / 2) < 0.10 * H:
            got = lo
        elif got is not None:
            break
    return got


def load_co(path):
    """obj 走 BM.load；.blend 直接开档取顶点最多的 mesh（BM.load 无 blend 分支）"""
    if path.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=path)
        ms = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.vertices)]
        o = max(ms, key=lambda x: len(x.data.vertices))
        return o, [o.matrix_world @ v.co for v in o.data.vertices]
    o = BM.load(path)
    return o, [o.matrix_world @ v.co for v in o.data.vertices]


def pose_probe(co, z0, H):
    """姿势指纹 + 横向污染判定。

    举手源件的 0.72–0.82H 切面会切到手臂，使「肩宽」量到 0.78H 这类不可能值。
    判据：该切面宽度 > 0.30H，或全局最宽处高于 0.68H，即判 POSE_POLLUTED，
    横向量（肩宽/膝宽）报 None，仅留档不作为测量。
    """
    best = (0.0, 0.0)
    curve = []
    for i in range(101):
        pct = i / 100.0
        w = layer_extent(co, z0, H, pct, band=0.008)
        curve.append(None if w is None else round(w, 4))
        if w and w > best[1]:
            best = (pct, w)
    sh = argmax_pct(co, z0, H, 0.72, 0.82)
    polluted = bool((sh and sh[1] > 0.30) or best[0] > 0.68)
    hint = "ARMS_UP" if best[0] > 0.65 else ("NATURAL" if 0.33 <= best[0] <= 0.60 else "OTHER")
    return dict(widest_z=round(best[0], 3), widest_w=round(best[1], 3),
                shoulder_w=round(sh[1], 3) if sh else None,
                pose_hint=hint, lateral_polluted=polluted, width_curve=curve)


def measure_bind(path):
    """绑定件侧：同口径裆高 + 骨链垂直腿长。只读，不存盘。"""
    bpy.ops.wm.open_mainfile(filepath=path)
    ms = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.vertices)]
    if not ms:
        return None
    ob = max(ms, key=lambda o: len(o.data.vertices))
    co = [ob.matrix_world @ v.co for v in ob.data.vertices]
    zs = [c.z for c in co]
    z0, H = min(zs), (max(zs) - min(zs)) or 1.0
    r = dict(file=os.path.basename(path), H=round(H, 4),
             crotch=crotch_pct(co, z0, H))
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    if arms:
        arm = arms[0]
        b = {x.name: x for x in arm.data.bones}
        root = None
        for n in ("DEF-thigh.L", "thigh.L"):
            if n in b:
                root = b[n]
                break
        if root:
            chain = [root]
            cur = root
            for _ in range(10):
                kids = [c for c in cur.children if c.name.endswith(".L") or ".L." in c.name]
                if not kids:
                    break
                cur = kids[0]
                chain.append(cur)
                if "toe" in cur.name:
                    break
            hip = (arm.matrix_world @ chain[0].head_local).z
            tip = (arm.matrix_world @ chain[-1].tail_local).z
            r["bone_leg_mm"] = round((hip - tip) * 1000.0, 1)
            r["bone_leg_pct"] = round((hip - tip) / H, 3)
            r["bone_chain"] = [c.name for c in chain]
    return r


def one(path, bind=None):
    o, co = load_co(path)
    zs = [c.z for c in co]
    z0, z1 = min(zs), max(zs)
    H = z1 - z0
    r = dict(file=os.path.basename(path), H=round(H, 4), n=len(co))
    neck = argmin_pct(co, z0, H, 0.72, 0.88)
    if neck:
        r["neck_pct"] = round(neck[0], 3)
        r["head_h"] = round(1.0 - neck[0], 3)
    pp = pose_probe(co, z0, H)
    r["pose"] = {k: pp[k] for k in ("widest_z", "widest_w", "shoulder_w", "pose_hint", "lateral_polluted")}
    r["width_curve"] = pp["width_curve"]
    if pp["lateral_polluted"]:
        r["shoulder"] = None
        r["shoulder_skipped"] = "POSE_POLLUTED(shoulder_w=%.3f)" % (pp["shoulder_w"] or 0)
    else:
        sh = argmax_pct(co, z0, H, 0.72, 0.82)
        if sh:
            r["shoulder_pct"] = round(sh[0], 3)
            r["shoulder"] = round(sh[1], 3)
    cp = crotch_pct(co, z0, H)
    if cp:
        r["crotch"] = round(cp, 3)
    if pp["lateral_polluted"]:
        # 举手/横展姿态下膝部切面同样会被手臂污染；与肩共用同一姿态判据，报 None
        r["knee_skipped"] = "POSE_POLLUTED(shoulder_w=%.3f)" % (pp["shoulder_w"] or 0)
    else:
        kn = argmax_pct(co, z0, H, 0.20, 0.36)
        if kn:
            r["knee_pct"] = round(kn[0], 3)
            r["knee_w"] = round(kn[1], 3)
    an = argmin_pct(co, z0, H, 0.02, 0.12)
    if an:
        r["ankle"] = round(an[0], 3)
    idx = list(range(len(co)))
    for nm, pct in (("hip", 0.52), ("waist", 0.60)):
        try:
            g = BM.girth(o, idx, z0 + pct * H, half=0.05 * H)
            if g:
                r[nm + "_girth"] = round(g / H, 3)
        except Exception as e:
            print("WARN girth " + str(nm) + ": " + str(e))
    if bind:
        mb = measure_bind(bind)
        if mb:
            r["bind"] = mb
            if r.get("crotch") and mb.get("crotch"):
                r["pull"] = dict(
                    crotch_src=r["crotch"], crotch_bind=mb["crotch"],
                    delta_pct=round(mb["crotch"] - r["crotch"], 3),
                    delta_mm=round((mb["crotch"] - r["crotch"]) * mb["H"] * 1000, 1),
                    ratio=round(mb["crotch"] / r["crotch"], 3))
            if mb.get("bone_leg_mm") and r.get("crotch") and r.get("pull"):
                mesh_leg_mm = r["crotch"] * mb["H"] * 1000
                r["pull"]["mesh_leg_mm"] = round(mesh_leg_mm, 1)
                r["pull"]["gap_to_bone_mm"] = round(mb["bone_leg_mm"] - mesh_leg_mm, 1)
    dev = {}
    for k, (lo, hi) in BAND.items():
        v = r.get(k)
        if v is None:
            continue
        dev[k] = "IN" if lo <= v <= hi else ("LOW" if v < lo else "HIGH")
    r["band"] = dev
    return r


def main():
    argv = _argv()
    out = argv[argv.index("--json") + 1] if "--json" in argv else None
    bind = argv[argv.index("--bind") + 1] if "--bind" in argv else None
    skip = {out, bind}
    files = [x for x in argv if not x.startswith("--") and x not in skip]
    res = []
    for p in files:
        try:
            r = one(p, bind=bind)
        except Exception as e:
            print("SKIP %s (%s)" % (os.path.basename(p), e))
            continue
        res.append(r)
        print("ANTH %-30s H=%6.1fmm 头%.3f 肩%.3f 裆%.3f 膝%.3f 踝%.3f  姿势=%s 最宽@%.2f 污染=%s" % (
            r["file"][:30], r["H"] * 1000, r.get("head_h") or 0, r.get("shoulder") or 0,
            r.get("crotch") or 0, r.get("knee_pct") or 0, r.get("ankle") or 0,
            r["pose"]["pose_hint"], r["pose"]["widest_z"], r["pose"]["lateral_polluted"]))
        print("     带:%s" % r["band"])
        if r.get("pull"):
            q = r["pull"]
            print("     源裆%.3f → 绑定%.3f (%+.3fH / %+.0fmm) 网格腿%.0fmm 骨腿%.0fmm 缺口%.0fmm 链%d段" % (
                q["crotch_src"], q["crotch_bind"], q["delta_pct"], q["delta_mm"],
                q.get("mesh_leg_mm", 0), r["bind"].get("bone_leg_mm", 0),
                q.get("gap_to_bone_mm", 0), len(r["bind"].get("bone_chain", []))))
    if out:
        write_json(out, res, indent=1)


if __name__ == "__main__":
    main()
