"""批37：这几件到底什么姿势——手离髋多近，自动绑定会不会重新串。

量四件事（全在 rest pose 下）：
1. 臂垂角：upper_arm 骨相对水平面的下倾角（90°=完全下垂贴体，0°=T 姿）
2. 手-髋 骨距：hand 骨头到 thigh 骨段的最近距离（mm）
3. 皮-皮 间隙：手骨主导顶点 与 腿骨主导顶点 之间的最小欧氏距离（mm）——<15mm 就是贴上了
4. 接触顶点数：皮-皮距离 <15 / <30mm 的手部顶点数

用法：blender -b --factory-startup -P probe_b37_restpose.py -- <glb...> [--json out]
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import os
import sys

import bpy
import numpy as np

from core.geom import seg_dist
from core.side import side_of_english, side_of_name


CAP = 4000


def ang_deg(v):
    h = np.hypot(v[0], v[1])
    return float(np.degrees(np.arctan2(-v[2], h)))   # 向下为负 → 取反成正值=下垂角


def analyse(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return {"asset": os.path.basename(path), "skip": "NO_RIG"}
    arm = max(arms, key=lambda o: len(o.data.bones))
    B = {b.name: b for b in arm.data.bones}
    eng = len({side_of_name(n) for n in B if side_of_name(n)}) < 2
    sf = (lambda n: side_of_english(n)) if eng else (lambda n: side_of_name(n))

    def pick(*keys, side=None):
        cand = [(n, b) for n, b in B.items()
                if any(k in n.lower() for k in keys) and (side is None or sf(n) == side)]
        if not cand:
            return None
        cand.sort(key=lambda kv: (not kv[0].startswith("DEF-"), len(kv[0])))
        return cand[0][1]

    rec = {"asset": os.path.basename(path)}
    ua = pick("upper_arm", "upperarm", "arm") or pick("upperarm", "arm")
    if ua is None:
        return dict(rec, skip="NO_ARM_BONE")
    h = ua.head_local
    t = ua.tail_local
    rec["arm_droop_deg"] = round(ang_deg(np.array([t.x - h.x, t.y - h.y, t.z - h.z]) * 1000), 1)

    hand = pick("hand.") or pick("hand")
    thigh = pick("upleg", "thigh", "femur")
    if hand is None or thigh is None:
        return dict(rec, skip="NO_HAND_THIGH")

    def p(v):
        return np.array([v.x, v.y, v.z]) * 1000.0

    d_hh = float(seg_dist(p(hand.head_local), p(thigh.head_local), p(thigh.tail_local)))
    rec["hand_to_thigh_mm"] = round(d_hh, 1)

    # 皮-皮：手链主导顶点 vs 腿链主导顶点
    hand_names = set()
    leg_names = set()
    for n in B:
        f = sf(n)
        low = n.lower()
        if any(k in low for k in ("hand", "finger", "thumb", "index", "middle", "ring", "pinky", "forearm")):
            hand_names.add(n)
        elif any(k in low for k in ("upleg", "thigh", "femur", "shin", "calf")):
            leg_names.add(n)
    hp, lp = [], []
    for ob in [o for o in bpy.data.objects if o.type == "MESH" and o.modifiers]:
        names = [g.name for g in ob.vertex_groups]
        idx_h = [i for i, n in enumerate(names) if n in hand_names]
        idx_l = [i for i, n in enumerate(names) if n in leg_names]
        if not idx_h or not idx_l:
            continue
        mw = ob.matrix_world
        for v in ob.data.vertices:
            if not v.groups:
                continue
            gs = {g.group: g.weight for g in v.groups}
            wh = max([gs.get(i, 0.0) for i in idx_h], default=0.0)
            wl = max([gs.get(i, 0.0) for i in idx_l], default=0.0)
            co = np.array([(mw @ v.co).x, (mw @ v.co).y, (mw @ v.co).z]) * 1000
            if wh >= 0.5:
                hp.append(co)
            elif wl >= 0.5:
                lp.append(co)
    if not hp or not lp:
        return dict(rec, skip="NO_HAND_OR_LEG_VERTS")
    H = np.array(hp)
    L = np.array(lp)
    if CAP and len(H) > CAP:
        H = H[np.linspace(0, len(H) - 1, CAP).astype(int)]
    if len(L) > 30000:
        L = L[np.linspace(0, len(L) - 1, 30000).astype(int)]
    # 分块算最小距离，避免 20k×20k 爆内存
    best, near15, near30 = np.inf, 0, 0
    step = 2000
    for i in range(0, len(H), step):
        blk = H[i:i + step]
        for j in range(0, len(L), step):
            d = np.sqrt(((blk[:, None, :] - L[None, j:j + step, :]) ** 2).sum(-1))
            best = min(best, float(d.min(initial=np.inf)))
    for i in range(0, len(H), step):
        blk = H[i:i + step]
        d = np.sqrt(((blk[:, None, :] - L[None, :, :]) ** 2).sum(-1)).min(axis=1)
        near15 += int((d < 15).sum())
        near30 += int((d < 30).sum())
    rec.update(skin_gap_mm=round(best, 1), hand_verts=len(H), leg_verts=len(L),
               touch15=near15, touch30=near30,
               touch30_pct=round(100.0 * near30 / len(H), 2))
    return rec


def main(argv):
    a = list(argv)
    paths, out = [], None
    while a:
        t = a.pop(0)
        if t == "--json":
            out = a.pop(0)
        elif t == "--list":
            paths += [l.strip() for l in open(a.pop(0)) if l.strip()]
        else:
            paths.append(t)
    here = os.path.dirname(os.path.abspath(__file__))
    fixed = []
    for pth in paths:
        if not os.path.isabs(pth) and not os.path.exists(pth):
            for base in ("", os.path.dirname(here)):
                q = os.path.join(base, pth)
                if os.path.exists(q):
                    pth = q
                    break
        fixed.append(pth)
    res = []
    for pth in fixed:
        try:
            res.append(analyse(pth))
        except Exception as e:
            res.append({"asset": os.path.basename(pth), "skip": "ERROR", "err": str(e)[:180]})
    if out:
        write_json(out, res, indent=1)
    for r in res:
        print("POSE %s arm=%s hand_thigh=%s gap=%s touch30=%s/%s %s" % (
            r.get("asset", "")[:34], r.get("arm_droop_deg", "-"), r.get("hand_to_thigh_mm", "-"),
            r.get("skin_gap_mm", "-"), r.get("touch30", "-"), r.get("hand_verts", "-"),
            r.get("skip", "")))


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
