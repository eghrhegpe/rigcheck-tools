# -*- coding: utf-8 -*-
"""实验入口：多关节耦合姿态扫描（肩×肘 / 髋×膝 / 躯干×骨盆）。

    blender -b 02_reheat.blend -P bind/pose_coupling_probe.py -- \
        --pairs DEF-upper_arm.L:DEF-forearm.L --grid=-60,-30,0,30,60 \
        --single-refine 12 --out /tmp/coupling.json

对照：
  1. 单关节扫描：两条骨各自独立做 5×5 二轴扫描（+risk 补点）；
  2. 耦合扫描：两骨同时做二轴运动，4D 网格上穷举/抽样；
  报告耦合是否发现单关节漏掉的失败类别或更高的最坏 p99.9，并输出最坏耦合姿态。
不修改原始资产，不接入正式 G6 判词。
"""
import argparse
import itertools
import json
import math
import os
import sys
import time

import bpy
import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core import pose_sweep as ps  # noqa: E402
from core import rig_profile as rp  # noqa: E402
from rigcheck_util import write_json  # noqa: E402


def _argv():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", required=True, help="逗号分隔的 boneA:boneB 对")
    ap.add_argument("--grid", default="-60,-30,0,30,60")
    ap.add_argument("--single-refine", type=int, default=12)
    ap.add_argument("--out", required=True)
    ap.add_argument("--shotdir", default="", help="可选：为发现新失败类别的耦合最坏姿态输出热边截图")
    return ap.parse_args(_argv())


def _pose_multi(arm, specs):
    """同一帧内同时设置多条骨的 (x,z) 欧拉角（其余骨回静息/底姿）。"""
    ps._clear(arm)
    if ps.BASE:
        ps._cp.apply_base(arm, ps.BASE, mute_fn=ps.pose_util.mute)
    for bone, ax, az in specs:
        pb = arm.pose.bones.get(bone)
        if pb is None:
            return False
        ps.pose_util.mute(pb)
        q_base = (ps.BASE or {}).get(bone)
        if q_base is None:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = (math.radians(ax), 0.0, math.radians(az))
        else:
            from mathutils import Euler
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = q_base @ Euler(
                (math.radians(ax), 0.0, math.radians(az)), "XYZ").to_quaternion()
    ps._flush()
    return True


def _prepare(arm, meshes):
    ps._clear(arm)
    if ps.BASE:
        ps._cp.apply_base(arm, ps.BASE, mute_fn=ps.pose_util.mute)
        ps._flush()
    rest = {o.name: ps._co(o) for o in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}
    keep = {n: ps.mm.keep_mask(b) for n, b in base.items()}
    items = []
    for n, e in edges.items():
        k = keep[n]
        if k.any():
            items.append((n, e[k], base[n][k]))
    return rest, items


def _measure(arm, meshes, items, specs):
    if not _pose_multi(arm, specs):
        return None
    cur = {o.name: ps._co(o) for o in meshes}
    worst = {c: None for c in ("skin", "hair", "cloth")}
    for n, e2, b0 in items:
        L = np.linalg.norm(cur[n][e2[:, 0]] - cur[n][e2[:, 1]], axis=1)
        r = L / b0
        p999 = round(float(ps.mm.quantile(r, ps.mm.P999_Q)), 3)
        c = ps.klass(n)
        if worst[c] is None or p999 > worst[c]["p999"]:
            sp = int(((r > ps.mm.SPIKE_RATIO) &
                      (L - b0 > ps.mm.SPIKE_ABS_MM * 1e-3)).sum())
            worst[c] = {"part": n, "p999": p999,
                        "ratio": round(float(r.max()), 3),
                        "spike_rate": round(float(sp) / max(len(r), 1), 5)}
    return {"spec": "|".join("%s:%g:%g" % (b, x, z) for b, x, z in specs),
            "worst": worst}


def _overlap(arm, meshes, b1, b2, thresh=0.05):
    def verts(bone):
        out = set()
        for o in meshes:
            vg = o.vertex_groups.get(bone)
            if vg is None:
                continue
            gi = vg.index
            for v in o.data.vertices:
                for g in v.groups:
                    if g.group == gi and g.weight >= thresh:
                        out.add((o.name, int(v.index)))
                        break
        return out
    a, b = verts(b1), verts(b2)
    if not a or not b:
        return 0.0, len(a), len(b)
    return round(len(a & b) / max(1, min(len(a), len(b))), 4), len(a), len(b)


def _render_multi(arm, meshes, specs, path, limit=3.0):
    """把双骨同时摆到最坏姿态，沿用 pose_sweep.render_tear 的灰模热边外观出图。"""
    from mathutils import Vector
    from core import render_common as rc
    if not _pose_multi(arm, specs):
        return []
    pts = []
    cap = 4000
    for o in meshes:
        me = o.data
        if not len(me.edges):
            continue
        e = np.array([x.vertices[:] for x in me.edges])
        n = len(me.vertices)
        a = np.empty(n * 3, dtype=np.float32)
        me.vertices.foreach_get("co", a)
        mw = np.array(o.matrix_world, dtype=np.float32)
        rest = a.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]
        base = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
        keep = base >= 0.002
        if not keep.any():
            continue
        e2 = e[keep]
        cur = ps._co(o)
        r = np.linalg.norm(cur[e2[:, 0]] - cur[e2[:, 1]], axis=1) / base[keep]
        bad = e2[r > limit]
        if len(bad):
            pts.append(0.5 * (rest[bad[:, 0]] + rest[bad[:, 1]]))
    if not pts:
        return []
    P = np.vstack(pts)[:cap]
    sm = 0.0018
    verts, faces = [], []
    for c in P:
        o0 = len(verts)
        for dx in (-sm, sm):
            for dy in (-sm, sm):
                for dz in (-sm, sm):
                    verts.append((float(c[0]) + dx, float(c[1]) + dy, float(c[2]) + dz))
        q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        faces.extend([tuple(o0 + i for i in f) for f in q])
    me = bpy.data.meshes.new("coupling_tear")
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new("coupling_tear", me)
    bpy.context.scene.collection.objects.link(ob)
    ob.color = (1.0, 0.15, 0.1, 1.0)
    scene = bpy.context.scene
    rc.setup_gray_workbench(scene, 700, 900)
    sh = scene.display.shading
    sh.color_type = "OBJECT"
    sh.show_xray = True
    sh.xray_alpha = 0.28
    for o in meshes:
        o.color = (0.82, 0.82, 0.84, 1)
    cam, _cd = rc.create_ortho_cam(scene, "coupling")
    _cd.ortho_scale = 0.55
    cam.location = (0.0, 3.0, 0.72)
    cam.rotation_euler = (math.pi / 2, 0, math.pi)
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("COUPLE-TEAR %d 条超线边 → %s" % (len(P), path))
    return [path]


def _parse_spec(spec):
    out = []
    for tok in spec.split("|"):
        b, x, z = tok.rsplit(":", 2)
        out.append((b, float(x), float(z)))
    return out


def _worst_class(rows, limits, spike_limits):
    # rows 是 {"spec","worst":{class: {...}}} 的列表
    plain = []
    for i, r in enumerate(rows):
        for c, w in r["worst"].items():
            if not w:
                continue
            plain.append({"bone": "coupling", "x": float(i), "z": 0.0,
                          "part": w["part"], "class": c, "ratio": w["ratio"],
                          "p999": w["p999"], "spike_rate": w["spike_rate"]})
    return ps.verdict(plain, limits, spike_limits)


def main():
    o = _parse()
    arm = next(x for x in bpy.data.objects if x.type == "ARMATURE")
    meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
    limits = {"skin": rp.ACCEPT_STRETCH_SKIN, "hair": rp.ACCEPT_STRETCH_HAIR,
              "cloth": rp.ACCEPT_STRETCH_CLOTH}
    spikes = {"skin": 0.005, "hair": 0.005, "cloth": 0.005}
    vals = [float(x) for x in o.grid.split(",") if x.strip()]
    pairs = []
    for token in o.pairs.split(","):
        parts = token.split("@") if "@" in token else token.split(":")
        if len(parts) != 2 or not all(parts):
            raise ValueError("invalid pair (need boneA:boneB): %s" % token)
        pairs.append(tuple(parts))
    rest, items = _prepare(arm, meshes)
    results = []
    t0 = time.perf_counter()
    for pair in pairs:
        ov, n1, n2 = _overlap(arm, meshes, pair[0], pair[1])
        # 单关节对照：每条骨独立 5×5 粗扫 + risk 补点
        xs = [-60, -30, 0, 30, 60]
        single_rows = ps.sweep(arm, meshes, list(pair), xs, xs,
                               refine=o.single_refine, refine_mode="risk",
                               limits=limits, spike_limits=spikes)
        sworst, sverdict = ps.verdict(single_rows, limits, spikes)
        # 耦合 4D 网格（每条骨 x,z 各取 vals，原点组合跳过）
        specs_iter = itertools.product(vals, vals, vals, vals)
        coupled_rows = []
        scanned = 0
        for a1, a2, b1v, b2v in specs_iter:
            if a1 == 0 and a2 == 0 and b1v == 0 and b2v == 0:
                continue
            specs = [(pair[0], a1, a2), (pair[1], b1v, b2v)]
            m = _measure(arm, meshes, items, specs)
            if m is not None:
                coupled_rows.append(m)
                scanned += 1
        cworst, cverdict = _worst_class(coupled_rows, limits, spikes)
        cbest = {}
        for c in ("skin", "hair", "cloth"):
            best = None
            for r in coupled_rows:
                w = r["worst"].get(c)
                if w and (best is None or w["p999"] > best[1]["p999"]):
                    best = (r["spec"], w)
            cbest[c] = None if best is None else {"spec": best[0], **best[1]}
        new_fail = [c for c in ("skin", "hair", "cloth")
                    if cworst.get(c) and not (sworst.get(c) or {}).get("p999", 0) > limits[c]
                    and cworst[c]["p999"] > limits[c]]
        gains = {}
        for c in ("skin", "hair", "cloth"):
            cp = (cworst.get(c) or {}).get("p999", 0.0)
            sp = (sworst.get(c) or {}).get("p999", 0.0)
            gains[c] = {"single": sp, "coupled": cp, "delta": round(cp - sp, 3)}
        results.append({
            "pair": list(pair), "overlap": ov, "verts_a": n1, "verts_b": n2,
            "single": {"verdict": sverdict, "worst": sworst,
                       "poses": len(xs) * len(xs) * len(pair) - len(pair) + o.single_refine},
            "coupled": {"verdict": cverdict, "worst": cworst, "poses": scanned,
                        "worst_by_class": cbest},
            "new_fail_classes": new_fail, "p999_gain": gains,
        })
        if o.shotdir and new_fail:
            os.makedirs(o.shotdir, exist_ok=True)
            for c in new_fail:
                best = cbest.get(c)
                if not best:
                    continue
                tag = "%s__%s_%s" % (arm.name, pair[0], pair[1])
                tag = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in tag)
                results[-1].setdefault("shots", []).extend(_render_multi(
                    arm, meshes, _parse_spec(best["spec"]),
                    os.path.join(o.shotdir, "coupled_%s_%s.png" % (tag, c)), limit=limits[c]))
        print("COUPLE %s | %s overlap=%.3f poses=%d single=%s coupled=%s new_fail=%s gain=%s"
              % (pair[0], pair[1], ov, scanned, sverdict, cverdict,
                 ",".join(new_fail) or "-", gains))
        ps._clear(arm)
    write_json(o.out, {"tool": "pose_coupling_probe", "elapsed_s": round(time.perf_counter() - t0, 2),
                       "grid": vals, "limits": limits, "results": results})
    print("COUPLE json → %s elapsed=%.1fs" % (o.out, time.perf_counter() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
