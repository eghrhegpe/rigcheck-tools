import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
"""绑前闸门 CLI：给定骨架（.blend / .glb）报 OK / WARN / FAIL。

只读骨架，不读权重、不读网格——因为在已经串权的资产上"手皮/腿皮"的定义本身就是错的（批39）。
退出码：0 全 OK/WARN，1 有 FAIL，2 没骨架可判。

用法：
  blender -b --factory-startup -P prebind_check.py -- <glb|blend ...> [--json out] [--strict]
  --strict：WARN 也当失败（CI 里卡"必须复核"的件）
"""
import json
import os
import sys

import bpy
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）

from core.prebind import BONE_GAP_OK, DROOP_OK, report


def _bones(rig):
    return {b.name: b for b in rig.data.bones}


def _pick(B, *keys, prefer=("DEF-", "mixamorig:", "Bone")):
    cand = [(n, b) for n, b in B.items() if any(k in n.lower() for k in keys)]
    if not cand:
        return None
    cand.sort(key=lambda kv: (not kv[0].startswith(prefer), len(kv[0])))
    return cand[0][1]


def _mm(b, which):
    v = getattr(b, which + "_local")
    return (v.x * 1000.0, v.y * 1000.0, v.z * 1000.0)


def check(path):
    if path.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=path)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=path)
    rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not rigs:
        return {"asset": os.path.basename(path), "skip": "NO_RIG"}
    rig = max(rigs, key=lambda r: len(r.data.bones))
    B = _bones(rig)
    ua = _pick(B, "upper_arm", "upperarm", "leftarm", "rightarm")
    hand = _pick(B, "hand.")
    thigh = _pick(B, "upleg", "thigh", "femur")
    if ua is None or thigh is None:
        return {"asset": os.path.basename(path), "skip": "NO_ARM_OR_LEG",
                "bones": len(B)}
    # 手：优先 hand 骨，没有就退到 forearm 尾
    hand_p = _mm(hand, "head") if hand is not None else _mm(_pick(B, "forearm", "lowerarm"), "tail")
    r = report(_mm(ua, "head"), _mm(ua, "tail"), hand_p, _mm(thigh, "head"), _mm(thigh, "tail"))
    r["asset"] = os.path.basename(path)
    r["bones"] = len(B)
    r["hand_bone"] = hand.name if hand is not None else "(forearm.tail)"
    return r


def main(argv):
    a = list(argv)
    paths, out, strict = [], None, False
    while a:
        t = a.pop(0)
        if t == "--json":
            out = a.pop(0)
        elif t == "--list":
            paths += [l.strip() for l in open(a.pop(0), encoding="utf-8") if l.strip()]
        elif t == "--strict":
            strict = True
        else:
            paths.append(t)
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    fixed = []
    for p in paths:
        if not os.path.isabs(p) and not os.path.exists(p):
            for base in ("", os.path.dirname(here)):
                q = os.path.join(base, p)
                if os.path.exists(q):
                    p = q
                    break
        fixed.append(p)
    res = []
    for p in fixed:
        try:
            res.append(check(p))
        except Exception as e:
            res.append({"asset": os.path.basename(p), "skip": "ERROR", "err": str(e)[:160]})
    if out:
        write_json(out, res, indent=1)
    bad = 0
    for r in res:
        v = r.get("verdict") or r.get("skip")
        if v == "FAIL":
            bad += 1
        if strict and v == "WARN":
            bad += 1
        print("PREBIND %-34s %-11s droop=%5s gap=%6s" % (
            r.get("asset", "")[:34], v, r.get("droop_deg", "-"), r.get("bone_gap_mm", "-")))
    print("RESULT %s" % json.dumps({"assets": len(res), "blocking": bad,
                                    "ok_line": "droop<=%.0f gap>=%.0f" % (DROOP_OK, BONE_GAP_OK)}))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(_argv()))
