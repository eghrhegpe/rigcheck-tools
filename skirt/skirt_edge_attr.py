"""skirt_edge_attr.py — 异常边归因（哪层 / 哪骨 / 权重边界 / 是否连续 / 哪帧）

    blender -b <baked.blend> --factory-startup -P skirt/skirt_edge_attr.py -- <tag> [THR=1.5] \
        [--objs cloth_long,cloth_top] [--legs leg_L,leg_R] [--legbones DEF-thigh.L,...]

对每个对象、每条边、每一帧算 边长比 l1/l0（l0 取 bind 位置），
把 >THR 的边记录下来并归因：

  L0/L1/L2      两侧顶点主导裙骨的后缀（同一根骨记该层，不同记 boundary）
  骨骼归属       两侧顶点权重最大的裙骨
  权重梯度       两端顶点「裙骨权重向量」的 L1 距离（0 = 完全同分布）
  相邻边         该边两个顶点的其它边里也超阈的比例（判断是否成片）
  顶点位移       两端顶点相对 bind 的位移（mm）
  帧分布         超阈边出现在哪些帧

输出：ATTR_SUMMARY（汇总）+ <tag>_edges.csv（逐边逐帧）
"""
import csv
import math
import os
import sys
from collections import Counter, defaultdict

import addon_utils
import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from skirt_name_override import apply as apply_names, parse_argv, split_names  # noqa: E402

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OPTS, _tag, KV = parse_argv(ARGV)
TAG = _tag or "x"
THR = float(KV.get("THR", 1.5))

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
import skirt_pen_fix_lib as L  # noqa: E402

if OPTS["--objs"]:
    apply_names(L, bpy, *split_names(OPTS))

sc = bpy.context.scene
arm = L.arm
sc.frame_start, sc.frame_end = 1, 60

CHAIN_NAMES = {pb.name for pb in arm.pose.bones
               if pb.name.startswith("SKIRT-") and pb.name != "SKIRT-ROOT"}

# 每个对象：顶点 → {骨: 权重}
WOF = {}
for ob in L.SKIRT_OBJS:
    gi = {g.index: g.name for g in ob.vertex_groups}
    rows = []
    for v in ob.data.vertices:
        w = {}
        for g in v.groups:
            nm = gi[g.group]
            if g.weight > 1e-4:
                w[nm] = g.weight
        rows.append(w)
    WOF[ob.name] = rows


def dom(w):
    if not w:
        return None
    return max(w.items(), key=lambda kv: kv[1])[0]


def level(name):
    if not name:
        return "none"
    if name not in CHAIN_NAMES:
        return "body"
    parts = name.split("-")
    return {"0": "L0", "1": "L1", "2": "L2"}.get(parts[2] if len(parts) > 2 else "", "?")


def wdist(w1, w2):
    keys = set(w1) | set(w2)
    return sum(abs(w1.get(k, 0.0) - w2.get(k, 0.0)) for k in keys)


BIND = {}
EIDX = {}
for ob in L.SKIRT_OBJS:
    BIND[ob.name] = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
    EIDX[ob.name] = np.array([list(e.vertices) for e in ob.data.edges], dtype=np.int64)

# bind 状态每条边的二面角（判断是不是褶皱折痕）
DIH = {}
import bmesh
for ob in L.SKIRT_OBJS:
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.edges.ensure_lookup_table()
    arr = []
    for e in bm.edges:
        try:
            arr.append(math.degrees(e.calc_face_angle(0.0)))
        except Exception:
            arr.append(0.0)
    DIH[ob.name] = arr
    bm.free()

# 每条边两端点的其它边（判连续性）
NB = {}
for ob in L.SKIRT_OBJS:
    adj = defaultdict(set)
    for ei, (a, b) in enumerate(EIDX[ob.name]):
        adj[int(a)].add(ei)
        adj[int(b)].add(ei)
    NB[ob.name] = adj

rows = []
frames_hit = Counter()
seen_edges = set()

for f in range(1, 61):
    sc.frame_set(f)
    skirt, legs = L.snap()
    for k, ob in enumerate(L.SKIRT_OBJS):
        V = skirt[k]
        e = EIDX[ob.name]
        l0 = np.linalg.norm(BIND[ob.name][e[:, 0]] - BIND[ob.name][e[:, 1]], axis=1)
        l1 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
        ok = l0 > 1e-6
        r = np.where(ok, l1 / np.maximum(l0, 1e-6), 1.0)
        hit = np.where((r > THR) & ok)[0]
        if len(hit) == 0:
            continue
        # 本帧超阈边集合（判连续性用）
        hit_set = set(int(i) for i in hit)
        for ei in hit:
            ei = int(ei)
            a, b = int(e[ei, 0]), int(e[ei, 1])
            wa, wb = WOF[ob.name][a], WOF[ob.name][b]
            da, db = dom(wa), dom(wb)
            la, lb = level(da), level(db)
            # 相邻边里超阈比例
            sib = (NB[ob.name][a] | NB[ob.name][b]) - {ei}
            frac = (len(sib & hit_set) / len(sib)) if sib else 0.0
            disp = max(float(np.linalg.norm(V[a] - BIND[ob.name][a])),
                       float(np.linalg.norm(V[b] - BIND[ob.name][b]))) * 1000
            rows.append(dict(frame=f, obj=ob.name, edge=ei, ratio=round(float(r[ei]), 3),
                             l0_mm=round(float(l0[ei]) * 1000, 2), l1_mm=round(float(l1[ei]) * 1000, 2),
                             bone_a=da, bone_b=db, level=la if la == lb else "boundary",
                             wdist=round(wdist(wa, wb), 3),
                             wsum_a=round(sum(wa.values()), 3), wsum_b=round(sum(wb.values()), 3),
                             dabs_mm=round(float(l1[ei] - l0[ei]) * 1000, 2),
                             nskirt=round(sum(v for k2, v in wa.items() if k2 not in CHAIN_NAMES), 3),
                             sibling_hit=round(frac, 2), disp_mm=round(disp, 2),
                             dihedral=round(DIH[ob.name][ei], 1)))
            frames_hit[f] += 1
            seen_edges.add((ob.name, ei))

# 汇总
c_level = Counter(r["level"] for r in rows)
c_bone = Counter()
for r in rows:
    c_bone[r["bone_a"]] += 1
    if r["bone_b"] != r["bone_a"]:
        c_bone[r["bone_b"]] += 1
peaks = {}
for r in rows:
    k = (r["obj"], r["edge"])
    if k not in peaks or r["ratio"] > peaks[k]["ratio"]:
        peaks[k] = r

def bucket(x):
    return ("<0.1" if x < 0.1 else "0.1-0.3" if x < 0.3 else "0.3-0.6" if x < 0.6 else ">0.6")

c_w = Counter(bucket(r["wdist"]) for r in rows)
cont = sum(1 for r in rows if r["sibling_hit"] >= 0.5)
wsum_bad = sum(1 for r in rows if abs(r["wsum_a"] - 1) > 0.01 or abs(r["wsum_b"] - 1) > 0.01)

print("ATTR_SUMMARY tag=%s thr=%.2f" % (TAG, THR), flush=True)
print("  rows(边×帧)=%d  去重边=%d  涉及帧=%d" % (len(rows), len(seen_edges), len(frames_hit)), flush=True)
print("  按层: " + "  ".join("%s=%d" % (k, v) for k, v in c_level.most_common()), flush=True)
print("  按骨: " + "  ".join("%s=%d" % (k, v) for k, v in c_bone.most_common(8)), flush=True)
print("  权重梯度: " + "  ".join("%s=%d" % (k, v) for k, v in sorted(c_w.items())), flush=True)
print("  成片(相邻边>=50%%也超阈)=%d/%d (%.0f%%)" % (cont, len(rows), 100.0 * cont / max(1, len(rows))), flush=True)
print("  权重和异常=%d" % wsum_bad, flush=True)
absl = sorted(r["dabs_mm"] for r in rows)
l0s = sorted(r["l0_mm"] for r in rows)
if absl:   # 空集不是"零拉伸"，是"没有一条边超阈"——2026-12-14 实踩：miko 静止段直接 IndexError
    print("  绝对拉伸(mm): p50=%.2f p90=%.2f max=%.2f" % (absl[len(absl)//2], absl[int(len(absl)*0.9)], absl[-1]), flush=True)
    print("  原边长(mm): p50=%.2f p10=%.2f min=%.2f" % (l0s[len(l0s)//2], l0s[int(len(l0s)*0.1)], l0s[0]), flush=True)
else:
    print("  绝对拉伸/原边长: 无超阈边（THR=%.2f），跳过分位读数" % THR, flush=True)
ns = [r["nskirt"] for r in rows]
print("  端点非裙骨权重: 均值=%.2f  >0.2 的行=%d/%d" % (sum(ns)/max(1,len(ns)), sum(1 for x in ns if x > 0.2), len(ns)), flush=True)
di = [r["dihedral"] for r in rows]
if di:
    print("  二面角(deg): p50=%.0f  >45°的行=%d/%d (>60°=%d)" % (sorted(di)[len(di)//2], sum(1 for x in di if x > 45), len(di), sum(1 for x in di if x > 60)), flush=True)
print("  帧分布 top: " + "  ".join("f%d=%d" % (k, v) for k, v in frames_hit.most_common(6)), flush=True)
print("  峰值边 top5:", flush=True)
for k, r in sorted(peaks.items(), key=lambda kv: -kv[1]["ratio"])[:5]:
    print("    %-14s e%-5d ratio=%.2f  l0=%.2f→l1=%.2fmm  %s|%s  level=%s wdist=%.2f disp=%.1fmm f%d"
          % (r["obj"], r["edge"], r["ratio"], r["l0_mm"], r["l1_mm"], r["bone_a"], r["bone_b"],
             r["level"], r["wdist"], r["disp_mm"], r["frame"]), flush=True)

out = os.path.join(os.path.dirname(bpy.data.filepath), "%s_edges.csv" % TAG)
if rows:
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("ATTR_CSV", out, flush=True)
else:
    print("ATTR_CSV 跳过：无超阈边（THR=%.2f），不产空表（空表会被下游当「零异常」读）" % THR, flush=True)

# 顶点级：整段动画里该顶点涉及的最大拉伸率（给热图用）
vmax = defaultdict(float)
for r in rows:
    pass
print("ATTR_DONE", flush=True)
