# -*- coding: utf-8 -*-
"""chain_gap.py — 骨链覆盖闸：网格件在空间上跨了几段骨，就必须有对应顶点组。

    blender -b x.blend -P _rigcheck/chain_gap.py -- --blend x.blend [--json out.json] [--rigid 名单]

为什么：按 zone/近邻自动赋权时，若件名被误判（如腿被命名 skirt_*），整段骨链会静默丢失，
静息看不出来，摆到极限姿态才撕裂（2026-12-09 制服 v2 事故）。
判据：只对「肢体皮肤/贴身长件」严格——静息 z 跨度 ≥0.30 m 且横向尺度 ≤0.16 m 的件，
按 y 侧选左/右腿链（thigh/thigh.001/shin/shin.001/foot/toe），骨段 z 区间与件 z 区间相交即算「应覆盖」；
该骨组权重占比 <1% 判缺。裙片/发件/硬质件默认豁免，可用 --rigid 白名单补充。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json
import bpy, sys, os, json
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def kv(k, d=None):
    return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d

blend = kv("blend") or bpy.data.filepath
if not bpy.data.filepath:
    bpy.ops.wm.open_mainfile(filepath=blend)

CHAIN = ["thigh", "thigh.001", "shin", "shin.001", "foot", "toe"]
RIGID = [s for s in (kv("rigid", "") or "").split(",") if s]
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]

def bones(side):
    out = []
    for c in CHAIN:
        base = "DEF-" + c
        n = base.replace(".001", ".%s.001" % side) if c.endswith(".001") else "%s.%s" % (base, side)
        b = arm.data.bones.get(n)
        if not b: continue
        zs = sorted([b.head_local[2], b.tail_local[2]])
        out.append((n, zs[0], zs[1], b))
    return out

rows, bad = [], []
for o in bpy.data.objects:
    if o.type != "MESH" or o.name.startswith("WGT-") or o.name in RIGID: continue
    V = o.data.vertices
    if not len(V): continue
    zmin = min(v.co.z for v in V); zmax = max(v.co.z for v in V)
    xs = [v.co.x for v in V]; ys = [v.co.y for v in V]
    span = zmax - zmin
    lat = max(max(xs) - min(xs), max(ys) - min(ys))
    limb = span >= 0.30 and lat <= 0.16
    if not limb: continue
    side = "L" if (sum(ys) / len(ys)) >= 0 else "R"
    P = [(v.co.x, v.co.y, v.co.z) for v in V]
    def far_from_bone(b):
        # 骨段到件顶点最近距离；>35mm 认为该件根本不落在这根骨上（如腿不踩脚趾骨）
        import math
        h = b[3].head_local[:]; t = b[3].tail_local[:]
        ax = [t[i] - h[i] for i in range(3)]
        ln = sum(c * c for c in ax) or 1.0
        best = 9.9
        for p in P:
            u = sum((p[i] - h[i]) * ax[i] for i in range(3)) / ln
            u = 0.0 if u < 0 else (1.0 if u > 1 else u)
            q = [h[i] + u * ax[i] for i in range(3)]
            d = math.sqrt(sum((p[i] - q[i]) ** 2 for i in range(3)))
            if d < best: best = d
            if best < 0.005: break
        return best > 0.035
    want = [b for b in bones(side)
            if not (b[2] < zmin - 0.02 or b[1] > zmax + 0.02) and not far_from_bone(b)]
    have = {}
    for g in o.vertex_groups:
        w = 0.0
        for v in V:
            for ge in v.groups:
                if ge.group == g.index: w += ge.weight
        have[g.name] = w / len(V)
    miss = [b[0] for b in want if have.get(b[0], 0.0) < 0.01]
    rows.append({"part": o.name, "side": side, "z": [round(zmin, 3), round(zmax, 3)],
                 "v": len(V), "want": [b[0] for b in want], "missing": miss,
                 "w": {b[0]: round(have.get(b[0], 0.0), 3) for b in want}})
    if miss: bad.append(rows[-1])

print("GATE CHAIN_GAP｜肢体长件 %d 个｜缺链 %d 个" % (len(rows), len(bad)))
for r in rows:
    print("  CHAIN %s（%s）w=%s" % (r["part"], r["side"], r["w"]))
for r in bad:
    print("  GATE CHAIN_GAP FAIL｜%s（%s 侧, v=%d, z %.2f~%.2f）应覆盖 %s，缺 %s"
          % (r["part"], r["side"], r["v"], r["z"][0], r["z"][1],
             "/".join(x.replace("DEF-", "") for x in r["want"]),
             ", ".join(x.replace("DEF-", "") for x in r["missing"])))
print("VERDICT " + ("FAIL" if bad else "OK"))
j = kv("json")
if j: write_json(j, {'rows': rows, 'missing': bad, 'verdict': 'FAIL' if bad else 'OK'}, indent=1)
