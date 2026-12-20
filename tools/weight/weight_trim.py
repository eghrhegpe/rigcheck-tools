"""weight_trim.py — 骨权重上限裁剪：每顶点最多 4 个影响，先砍 <eps 噪声再排序

    blender -b --factory-startup <in.blend> -P tools/weight/weight_trim.py -- <out.blend> \
        [STRATEGY=priority|top] [EPS=0] [RELAX=0] [GRAD=3.0] [REPORT=<json>]

为什么要有这把剪子
  v23 有 9,775 顶点（12.6%）带 >4 个影响。`glb_gate` 读的是导出后的 glb，
  而导出器会先截断前 4 再归一——所以结构闸门对源头脏权重**天然免疫**，
  「glb 全绿但形变不对」可以同时成立。这把剪子剪的是 blend 源头。

两种策略（ADR-009 §二十.242 实测）
  priority  非裙骨优先（默认）。非 SKIRT 组按权重降序先占满 4 位，不足由 SKIRT 组补，
            同类内仍按权重降序。v23 上 6 个压力姿势形变**逐字不变**（EPS=0 时：
            rest 0 / arms_up 0 / torso_twist 0.06 / deep_squat 0.01 / stride 0 / skirt_45 5.31，
            穿透 249 点 49.4mm、145 点 28.6mm 全部不动）。
  top       纯按权重降序取前 4（参考项目 cloth_rig_toolkit._normalize_vertex_weights 口径）。
            会把被挤到第 5 位的 DEF-spine 裁掉，裙骨摆角 45° 边长 max 5.31 → 7.59mm。

为什么 priority 零差异而 top 不
  v23 的 25 根裙骨全部 follow=0、彼此相对 hips 静止，姿态完全一致；
  SKIRT-4-0 与 SKIRT-7-1 的形变相同，权重在它们之间怎么分都不可观测。
  被裁掉的尾部权重（p99 30.9%）是**无效自由度**，不是精度。
  限制：follow>0 / 注入 spring / 让裙层跟腿之后，该自由度变有效，裁剪后果必须重测。

口径
  eps     先丢弃权重 <eps 的组；默认 0（不丢）。**不要照搬参考项目的 0.004**：
          v23 上 eps=0.004 会丢 8,459 个组，在裙-腿过渡区产生真实形变——
          skirt_45 边长 5.31→6.00mm、torso_twist 0.06→0.15mm。他们安全是因为
          传输后还有 Gauss-Seidel 松弛，我们没有。若一个顶点全被丢光则退回 >1e-6 原始集合
  归一    裁剪后按保留权重之和重新归一到 1.0
  幂等    已是 ≤4 影响且无 <eps 噪声的顶点不改写
"""
from __future__ import annotations

import json
import os
import sys

import bpy
import bmesh

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if not argv:
    sys.stderr.write("usage: weights_trim.py -- <out.blend> [STRATEGY=..] [EPS=..] [RELAX=..] [REPORT=..]\n")
    raise SystemExit(2)

out_path = argv[0]
opts = {}
for a in argv[1:]:
    if "=" in a:
        k, v = a.split("=", 1)
        opts[k.upper()] = v
STRATEGY = opts.get("STRATEGY", "priority").lower()
EPS = float(opts.get("EPS", "0"))
RELAX = int(opts.get("RELAX", "0"))
GRAD = float(opts.get("GRAD", "3.0"))
REPORT = opts.get("REPORT", "")
if STRATEGY not in ("priority", "top", "column"):
    sys.stderr.write(f"unknown STRATEGY={STRATEGY} (priority|top|column)\n")
    raise SystemExit(2)

obj = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
me = obj.data
gname = {vg.index: vg.name for vg in obj.vertex_groups}
skirt_idx = {vg.index for vg in obj.vertex_groups if vg.name.startswith("SKIRT-")}


def hist_of(verts_groups):
    h = [0] * 9
    for groups in verts_groups:
        k = sum(1 for w in groups if w > 1e-6)
        h[min(k, 8)] += 1
    return h


before_groups = [[g.weight for g in v.groups] for v in me.vertices]
hist_before = hist_of(before_groups)

bm = bmesh.new()
bm.from_mesh(me)
dl = bm.verts.layers.deform.verify()

trimmed = 0
eps_dropped = 0
lost_ratios = []
lost_by_group = {}
keep_by_group = {}

for v in bm.verts:
    d = v[dl]
    items = [(gi, float(w)) for gi, w in d.items() if w > 1e-6]
    if not items:
        continue
    sig = [(gi, w) for gi, w in items if w > EPS]
    dropped = [it for it in items if it[1] <= EPS]
    if dropped:
        eps_dropped += len(dropped)
    pool = sig if sig else items
    pool.sort(key=lambda kv: -kv[1])

    if STRATEGY == "priority":
        non = [it for it in pool if it[0] not in skirt_idx]
        sk = [it for it in pool if it[0] in skirt_idx]
        keep = (non[:4] + sk)[:4]
    elif STRATEGY == "column":
        non = [it for it in pool if it[0] not in skirt_idx][:4]
        slots = 4 - len(non)
        cols = {}
        for gi, w in pool:
            if gi in skirt_idx:
                col = gname.get(gi, "").split("-")
                col = col[1] if len(col) > 2 else "?"
                cols.setdefault(col, []).append((gi, w))
        for c in cols:
            cols[c].sort(key=lambda kv: -kv[1])
        order = sorted(cols, key=lambda c: -max(w for _, w in cols[c]))
        picked = []
        while slots > 0 and any(cols[c] for c in order):
            for c in order:
                if slots <= 0:
                    break
                if cols[c]:
                    picked.append(cols[c].pop(0))
                    slots -= 1
        keep = non + picked
    else:
        keep = pool[:4]

    changed = len(keep) != len(items) or (dropped and len(sig) != len(items))
    if not changed:
        continue

    total_pool = sum(w for _, w in items)
    tot = sum(w for _, w in keep)
    if tot <= 1e-9:
        continue
    d.clear()
    for gi, w in keep:
        d[gi] = w / tot
    trimmed += 1
    lost_ratios.append(max(0.0, 1.0 - tot / total_pool))
    kept_ids = {gi for gi, _ in keep}
    for gi, w in items:
        nm = gname.get(gi, str(gi))
        if gi not in kept_ids:
            lost_by_group[nm] = lost_by_group.get(nm, 0) + 1
    for gi, _ in keep:
        nm = gname.get(gi, str(gi))
        keep_by_group[nm] = keep_by_group.get(nm, 0) + 1

RELAXED = 0
if RELAX > 0:
    pairs = [(e.verts[0], e.verts[1]) for e in bm.edges]
    for _ in range(RELAX):
        touched = 0
        for v1, v2 in pairs:
            d1, d2 = v1[dl], v2[dl]
            keys = set(d1.keys()) | set(d2.keys())
            if not keys:
                continue
            grad = 0.0
            for k in keys:
                grad += abs((d1[k] if k in d1 else 0.0) - (d2[k] if k in d2 else 0.0))
            l0 = (v1.co - v2.co).length
            if l0 < 1e-9 or grad / l0 <= GRAD:
                continue
            for k in keys:
                a = d1[k] if k in d1 else 0.0
                b = d2[k] if k in d2 else 0.0
                mid = 0.5 * (a + b)
                d1[k] = 0.6 * a + 0.4 * mid
                d2[k] = 0.6 * b + 0.4 * mid
            touched += 1
        RELAXED += touched
        if not touched:
            break
    # 松弛后重新 top-4 归一（松弛会产生新的尾部）
    for v in bm.verts:
        d = v[dl]
        items = [(gi, float(w)) for gi, w in d.items() if w > 1e-6]
        if not items:
            continue
        items.sort(key=lambda kv: -kv[1])
        if STRATEGY == "priority":
            non = [it for it in items if it[0] not in skirt_idx]
            sk = [it for it in items if it[0] in skirt_idx]
            keep = (non[:4] + sk)[:4]
        else:
            keep = items[:4]
        tot = sum(w for _, w in keep)
        if tot <= 1e-9:
            continue
        d.clear()
        for gi, w in keep:
            d[gi] = w / tot

bm.to_mesh(me)
bm.free()
me.update()

after_groups = [[g.weight for g in v.groups] for v in me.vertices]
hist_after = hist_of(after_groups)

bad_sum = 0
for v in me.vertices:
    s = sum(g.weight for g in v.groups if g.weight > 1e-6)
    if abs(s - 1.0) > 0.02:
        bad_sum += 1

lost_ratios.sort()


def pct(p):
    if not lost_ratios:
        return 0.0
    k = min(len(lost_ratios) - 1, max(0, int(round(p / 100.0 * (len(lost_ratios) - 1)))))
    return round(lost_ratios[k], 4)


rep = {
    "strategy": STRATEGY,
    "eps": EPS,
    "mesh": obj.name,
    "n_verts": len(me.vertices),
    "n_groups": len(obj.vertex_groups),
    "over4_before": sum(hist_before[5:]),
    "over4_after": sum(hist_after[5:]),
    "hist_before": hist_before,
    "hist_after": hist_after,
    "trimmed": trimmed,
    "relax_passes": RELAX,
    "relax_grad": GRAD,
    "relax_touched": RELAXED,
    "eps_dropped": eps_dropped,
    "weightsum_bad": bad_sum,
    "lost_p50": pct(50),
    "lost_p99": pct(99),
    "lost_max": round(lost_ratios[-1], 4) if lost_ratios else 0.0,
    "lost_group_top": sorted(lost_by_group.items(), key=lambda kv: -kv[1])[:12],
    "keep_group_top": sorted(keep_by_group.items(), key=lambda kv: -kv[1])[:12],
}
print("WEIGHTS_TRIM", json.dumps(rep, ensure_ascii=False))

if REPORT:
    os.makedirs(os.path.dirname(REPORT) or ".", exist_ok=True)
    write_json(REPORT, rep, indent=2)

bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(out_path))
print("SAVED", os.path.abspath(out_path))
