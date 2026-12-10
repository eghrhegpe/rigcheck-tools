# -*- coding: utf-8 -*-
"""spike_saliency.py — 尖刺分类：这条坏边贴在真结构上，还是孤立三角噪声？

    blender -b asset.blend -P _rigcheck/spike_saliency.py -- \
        --part arm_L --pose-bone DEF-hand.L --x 60 --z 60 [--attach DEF-hand.L] \
        [--engine 1] [--json o.json]

为什么要有（2026-12-10，ADR §二十.65 十九补之后）：
  G6 给的是「p99.9 3.58×、尖刺 21 条」，但同一条 2.5mm 的坏边，落在腋窝折痕里就是要修的
  权重病，落在指尖/耳尖/褶脊上则是结构本身该有的陡度。之前只能靠人眼挨个出特写，这里
  用 `saliency.py` 的测地场把两者分开，让判红时先给一份「噪声 / 结构」的账。

做法：
  1. 清 pose → 记 rest 顶点；按 `--pose-bone` 摆 `--x/--z` → 记摆后顶点。
  2. 边比 > SPIKE_RATIO 且 伸长 > SPIKE_ABS_MM 的边 = 坏边（口径来自 measure_metrics）。
  3. 在**rest 网格**上以锚点（默认同 `--pose-bone` 的 head）落种做测地场，取结构点
     （局部极大 + 突出度 >4mm + 深度 >0.35×最远）。
  4. 坏边任一端点在结构点 2 环内 → structural；否则 noise。

口径边界：structural **不等于可以放过**——真结构被拉长 10mm 一样是缺陷，只是它的修法
（加骨/改拓扑）和噪声（补权重/焊边）不同。判词只报账，不替人做决定。
"""
import json
import os
import sys

import numpy as np

try:
    import bpy
except ModuleNotFoundError:                       # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import measure_metrics as mm                      # noqa: E402
import saliency as sl                             # noqa: E402


def _co(ob):
    """求值后的世界坐标（必须走 depsgraph：直接读 v.co 拿到的是 rest 数据，
    实测摆 60° 位移仍 0.0mm——这条坑在 §二十.72 的静音事故里踩过一次）。"""
    import pose_sweep as ps
    P = ps._co(ob).astype(float)
    M = np.array(ob.matrix_world)
    return P @ M[:3, :3].T + M[:3, 3]


def _clear(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    bpy.context.view_layer.update()


def _base(arm):
    """G6/pose_sweep 的起始姿势（交叉手 BASE）：不先摆它，DEF 骨读数不是同一口径。"""
    import pose_sweep as ps
    ps._clear(arm)
    for b, q in ps.BASE.items():
        pb = arm.pose.bones.get(b)
        if pb is not None:
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = q
    ps._flush()


def _pose(arm, bone, ax, az):
    """摆姿口径与 G6 同源：走 pose_sweep._pose2_xyz，避免两套欧拉顺序。"""
    import pose_sweep as ps
    ok = ps._pose2_xyz(arm, bone, ax, 0.0, az)
    ps._flush()
    return bool(ok)


def run(part, bone, ax, az, attach=None, engine=False):
    # blend 里的 DEF 骨被 COPY_TRANSFORMS 钉住（实测摆 60° 位移 0.0mm），所以默认先把
    # 件导出 glb 再复导，在无约束骨链上摆姿——与 bind_gate `--engine 1` 同口径。
    if engine:
        bpy.ops.export_scene.gltf(filepath="/tmp/spike_sal.glb", export_format="GLB",
                                  export_skins=True, export_materials="NONE", use_selection=False)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath="/tmp/spike_sal.glb")
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE" and bone in o.data.bones), None)
    if arm is None:
        raise SystemExit("缺骨 %s" % bone)
    m = bpy.data.objects[part]
    _base(arm)
    rest = _co(m)
    if not _pose(arm, bone, ax, az):
        raise SystemExit("缺骨 %s" % bone)
    cur = _co(m)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges]) if len(m.data.edges) else np.zeros((0, 2), int)
    l0 = mm.edge_lengths(rest, E)
    l1 = mm.edge_lengths(cur, E)
    k = mm.keep_mask(l0)
    E2, l0k, l1k = E[k], l0[k], l1[k]
    r = l1k / l0k
    dmm = (l1k - l0k) * 1000.0
    bad = (r > mm.SPIKE_RATIO) & (dmm > mm.SPIKE_ABS_MM)
    anchor = np.array((arm.matrix_world @ arm.data.bones[attach or bone].head_local)[:])
    weld = 1e-4 if engine else 0.0
    seeds, comp = sl.seeds_by_component(rest, E, anchor, weld=weld)
    d, par = sl.field(rest, E, seeds, weld=weld)
    adj = sl.build_adj(E2, l0k, V=rest, weld=weld)
    med_edge = float(np.median(l0k)) if len(l0k) else 0.0
    mx = sl.local_maxima(d, adj, edge_scale=med_edge)
    if mx:      # 先按 18mm 去重，再扩环：不去重的话 1172 个原生极大扩出去几乎覆盖整条臂，
                # 每条坏边都会被判「贴结构」，分类就失去意义（本轮实测踩到）
        kp = sl.dedupe_points([rest[i] for i, _a, _b in mx], [dd for _i, dd, _b in mx])
        mx = [mx[i] for i, _ in kp]
    # 结构点掩码要做在**全件**图上扩环，再拿坏边去对
    mask = np.zeros(len(rest), bool)
    if mx:
        mask[[i for i, _dd, _p in mx]] = True
        adj_all = sl.build_adj(E, l0, V=rest, weld=weld)
        mask = sl.ring_mask(adj_all, np.where(mask)[0], sl.RINGS)
    res = sl.classify_edges(E2[bad], mask, adj=None, rings=sl.RINGS)
    out = {"part": part, "bone": bone, "x": ax, "z": az,
           "n_edges": int(len(r)), "n_spikes": int(bad.sum()),
           "n_structural": res["n_structural"], "n_noise": res["n_noise"],
           "struct_share": round(res["struct_share"], 4),
           "sal_points": int(len(mx)),
           "sal_max_dist_mm": round(float(d[d < 1e8].max()) * 1000.0, 1) if (d < 1e8).any() else 0.0,
           "structural_at": [[round(float(v), 3) for v in 0.5 * (rest[a] + rest[b])]
                             for a, b in res["structural"][:5]],
           "noise_at": [[round(float(v), 3) for v in 0.5 * (rest[a] + rest[b])]
                        for a, b in res["noise"][:5]]}
    _dmm = round(float(d[d < 1e8].max()) * 1000.0, 1) if (d < 1e8).any() else 0.0
    print("SPIKE DBG move_max=%.2fmm dmax=%.1fmm sal=%d"
          % (float(np.linalg.norm(cur - rest, axis=1).max()) * 1000.0,
             _dmm, int(len(mx))))
    print("SPIKE %s/%s x%+d z%+d｜边 %d｜尖刺 %d = 结构 %d + 噪声 %d（结构占比 %.0f%%）｜结构点 %d"
          % (part, bone, ax, az, len(r), out["n_spikes"], out["n_structural"],
             out["n_noise"], out["struct_share"] * 100.0, out["sal_points"]))
    _clear(arm)
    return out


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    part = str(o.get("part", "arm_L"))
    bone = str(o.get("pose-bone", o.get("bone", "DEF-hand.L")))
    ax = float(o.get("x", 60))
    az = float(o.get("z", 60))
    eng = str(o.get("engine", "1")).lower() not in ("0", "false", "no")
    res = run(part, bone, ax, az, o.get("attach"), engine=eng)
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("SPIKE json -> %s" % jp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
