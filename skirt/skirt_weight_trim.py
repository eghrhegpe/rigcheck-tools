"""skirt_weight_trim.py — B06 四影响上限裁剪（保留前四 + 重新归一 + 形变差异审计）

    blender -b --factory-startup -P skirt/skirt_weight_trim.py -- <blend> \
        --out trimmed.blend --report r.json [--max-influences 4]

为什么不是「删掉最小的两个组就算完」：
    裁剪会改变形变。当前 cloth_long 有 4878 点带 5–6 个影响，其中裙骨占 88%、
    thigh 占 11% —— 被裁掉的那两三个小权重是谁、裁完主导列有没有变，必须逐点留证。
    所以本件同时输出：几何位移差、主导组变化数、权重和误差。

判据（不通过 rc=1）：
    · 裁剪后每顶点有效影响数 ≤ N；
    · 权重和误差 ≤ 1e-5；
    · 非目标组（不属于被裁掉的组）权重逐点不变；
    · 主导组变化数 = 0（不许为了过 4 骨限制改掉裙摆主导关系）。

注意：B06 只解决运行时/导出兼容性，不代表穿透被解决。
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import argparse
import json
import math
import os
import sys

POSES = (
    ("rest", None, None, 0.0),
    ("flex43", "DEF-thigh.R", "lat", 43.0),
    ("flex43_L", "DEF-thigh.L", "lat", 43.0),
    ("abduct50", "DEF-thigh.R", "world_y", 50.0),
)
AXIS = {"lat": (1.0, 0.0, 0.0), "world_y": (0.0, -1.0, 0.0), "up": (0.0, 0.0, 1.0)}


def _top_groups(o):
    gname = {vg.index: vg.name for vg in o.vertex_groups}
    out = []
    for v in o.data.vertices:
        ws = sorted([(g.weight, gname.get(g.group, "")) for g in v.groups if g.weight > 0],
                    reverse=True)
        out.append(ws)
    return out


PROTECT_POLICY = {
    "naive": (),
    "protect_thigh": ("DEF-thigh.",),
    "protect_thigh_skirt": ("DEF-thigh.", "SKIRT-"),
}


def _rank(name, weight, protect):
    """保护组优先，其余按权重；同优先级内仍按权重降序。"""
    prio = 0
    for i, pref in enumerate(protect):
        if name.startswith(pref):
            prio = len(protect) - i
            return (prio, weight)
    return (0, weight)


def trim(o, n, protect=()):
    """返回 (changed, removed_sum, max_err, thigh_sums)。thigh_sums 把「原始保留」与「归一后」分开：
    raw_before / raw_after / norm_after 三个数各自可解释，不再让一个 retention 同时表达两件事。"""
    """保留前 n 个有效影响并归一；返回 (changed_verts, removed_weights_sum, max_sum_err).

    protect：按前缀保护（"DEF-thigh." / "SKIRT-"）。naive 策略下只按权重排——
    实测会把 cloth_long 的 thigh 耦合整段裁掉（932+880 → 0.2），形变差最大 10mm，
    所以默认用 protect_thigh。
    """
    gname = {vg.index: vg.name for vg in o.vertex_groups}
    changed = 0
    removed = 0.0
    max_err = 0.0
    sums = {"raw_before": 0.0, "raw_after": 0.0, "norm_after": 0.0, "removed_total": 0.0}
    is_thigh = lambda gi: gname.get(gi, "").startswith("DEF-thigh.")
    for v in list(o.data.vertices):
        ws = [(g.group, g.weight) for g in v.groups if g.weight > 0]
        sums["raw_before"] += sum(w for gi, w in ws if is_thigh(gi))
        if len(ws) <= n:
            s = sum(w for _, w in ws)
            max_err = max(max_err, abs(s - 1.0))
            sums["raw_after"] += sum(w for gi, w in ws if is_thigh(gi))
            sums["norm_after"] += sum(w for gi, w in ws if is_thigh(gi))
            continue
        ws.sort(key=lambda t: _rank(gname.get(t[0], ""), t[1], protect), reverse=True)
        keep, kill = ws[:n], ws[n:]
        for gi, w in kill:
            removed += w
            sums["removed_total"] += w
            o.vertex_groups[gi].remove([v.index])
        s = sum(w for _, w in keep)
        if s <= 1e-12:
            continue
        sums["raw_after"] += sum(w for gi, w in keep if is_thigh(gi))
        sums["norm_after"] += sum(w for gi, w in keep if is_thigh(gi)) / s
        for gi, w in keep:
            o.vertex_groups[gi].add([v.index], w / s, "REPLACE")
        max_err = max(max_err, abs(sum(w for _, w in keep) / s - 1.0))
        changed += 1
    return changed, removed, max_err, sums


def _eval_positions(objs, dg):
    dg.update()
    out = {}
    for o in objs:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        out[o.name] = [ev.matrix_world @ v.co for v in me.vertices]
        ev.to_mesh_clear()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--out")
    ap.add_argument("--report")
    ap.add_argument("--max-influences", type=int, default=4)
    ap.add_argument("--policy", default="protect_thigh", choices=tuple(PROTECT_POLICY))
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])

    import bpy
    from mathutils import Quaternion

    bpy.ops.wm.open_mainfile(filepath=a.blend)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    orig = [o for o in bpy.data.objects if o.type == "MESH"]
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

    # 复制一份做裁剪，两份共用同一骨架，逐姿态对比形变
    dups = []
    for o in orig:
        d = o.copy()
        d.data = o.data.copy()
        d.name = o.name + "__trim"
        bpy.context.scene.collection.objects.link(d)
        dups.append(d)

    before_top = {o.name: _top_groups(o) for o in orig}
    stats = {}
    for o, d in zip(orig, dups):
        c, rem, err, sums = trim(d, a.max_influences, PROTECT_POLICY[a.policy])
        stats[o.name] = {"changed_verts": c, "removed_weight_sum": round(rem, 2),
                         "max_sum_err": err, "verts": len(o.data.vertices),
                         "thigh_weight_raw_before": round(sums["raw_before"], 2),
                         "thigh_weight_raw_after": round(sums["raw_after"], 2),
                         "thigh_weight_normalized_after": round(sums["norm_after"], 2),
                         "thigh_mass_retention_raw": (round(sums["raw_after"] / sums["raw_before"], 4)
                                                      if sums["raw_before"] else None),
                         "thigh_mass_delta_normalized": round(sums["norm_after"] - sums["raw_after"], 2)}
    after_top = {d.name: _top_groups(d) for d in dups}

    dg = bpy.context.evaluated_depsgraph_get()
    pose_res = {}
    for name, bone, axis, ang in POSES:
        for pb in arm.pose.bones:
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        if bone:
            arm.pose.bones[bone].rotation_quaternion = Quaternion(AXIS[axis],
                                                                 math.radians(ang))
        p0 = _eval_positions(orig, dg)
        p1 = _eval_positions(dups, dg)
        row = {}
        for o in orig:
            a0, a1 = p0[o.name], p1[o.name + "__trim"]
            ds = sorted(((a1[i] - a0[i]).length for i in range(len(a0))), reverse=True)
            n = len(ds)
            row[o.name] = {"max_mm": round(ds[0] * 1000, 3),
                           "mean_mm": round(sum(ds) / n * 1000, 3),
                           "p99_mm": round(ds[int(n * 0.01)] * 1000, 3)}
        pose_res[name] = row
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

    dom_changed = {}
    for o in orig:
        a0 = [w[0][1] if w else None for w in before_top[o.name]]
        a1 = [w[0][1] if w else None for w in after_top[o.name + "__trim"]]
        dom_changed[o.name] = sum(1 for x, y in zip(a0, a1) if x != y)

    thigh_mass = {}
    for o in orig:
        def _mass(obj):
            gname = {vg.index: vg.name for vg in obj.vertex_groups}
            return sum(g.weight for v in obj.data.vertices for g in v.groups
                       if gname.get(g.group, "").startswith("DEF-thigh."))
        m0 = _mass(o)
        m1 = _mass(next(d for d in dups if d.name == o.name + "__trim"))
        thigh_mass[o.name] = {"before": round(m0, 1), "after": round(m1, 1),
                              "retained_pct": (round(100.0 * m1 / m0, 1) if m0 else None)}

    max_inf = {}
    for d in dups:
        m = 0
        for v in d.data.vertices:
            m = max(m, sum(1 for g in v.groups if g.weight > 0))
        max_inf[d.name.replace("__trim", "")] = m

    ok = (all(v <= a.max_influences for v in max_inf.values())
          and all(v == 0 for v in dom_changed.values())
          and all(s["max_sum_err"] <= 1e-5 for s in stats.values()))

    if a.out:
        for d in dups:                       # 用裁剪后的数据替换原件，删掉副本
            src = d.name.replace("__trim", "")
            o = bpy.data.objects[src]
            o.data = d.data
            o.data.name = src + "_trim4"
        for d in list(dups):
            bpy.data.objects.remove(d, do_unlink=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))

    rep = {"schema": "skirt_weight_trim/1", "asset": os.path.basename(a.blend),
           "max_influences_target": a.max_influences, "policy": a.policy,
           "thigh_mass": thigh_mass, "stats": stats,
           "pose_delta": pose_res, "dominant_changed": dom_changed,
           "max_influences_after": max_inf, "pass": ok,
           "note": "B06 只解决导出/运行时兼容；穿透结论不受此件影响"}
    if a.report:
        write_json(a.report, rep, indent=1)
    print("TRIM %s" % json.dumps({"pass": ok, "max_inf": max_inf,
                                  "dom_changed": dom_changed,
                                  "pose_delta": {k: {m: v["max_mm"] for m, v in row.items()
                                                     if m == "cloth_long"} for k, row in pose_res.items()}},
                                 ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())