"""anim_defect_export.py — 把**动作**的逐帧超线边导出成 defect_viewer 能直接渲的 JSON。

    blender -b --python _rigcheck/anim_defect_export.py -- --glb x.glb --out animdefect_x.json
    可选：--step 2 --top-frames 40 --top-edges 200 --actions idle,walk_cycle

为什么要有这个（2026-11-29）：
  - `defect_export.py` 只做**单骨形变**（±45° 合成姿态），看不到「自带动作」撕在哪；
  - `anim_probe.py` 给的是数字（每段动作最坏 mm + 超线边数），不给「哪条边、哪根骨」；
  - 芳乃这一轮（docs/505）就是卡在这：数字有了（19.4/19.8/20.7mm），但**看不**。
    本脚本把「后颈发尾接缝」「腋下袖根」这类结论变成模型上能点、能高亮的线段。

口径与 anim_probe / anim_bone_attrib 完全一致：
  - 边长**绝对增量**（mm），gate = 身高 × 0.9%（不是比值）；
  - 在**导出的 GLB** 上量（`export_influence_nb=4` 裁过的权重才是交付权重）；
  - 双重形变中和（parent_type='ARMATURE' 会把顶点搬两次，读数凭空放大）；
  - 动作逐帧：NLA 静音 + 逐 action 绑定（riglib.bind_action 挑对 slot）。

输出与 defect_export.py **同 schema**（positions/triangles/edges/severity/components/poses），
所以 defect_viewer 一行都不用改就能渲染：
  poses[i] = 一个动作的一帧 = {pose, label, action, frame, max_mm, over, edges[], seam[], bones[]}
  edges[] = [顶点A, 顶点B, 增量mm, A端主导骨, B端主导骨]   ← 前端 tooltip 直接显示两端骨
  bones[] = 该帧超线边的**骨归因排行**（acc_mm / 边数 / bbox）——docs/505 的核心结论就靠这个
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from probe_deform import edge_lengths, evaluate_positions, mesh_children  # noqa: E402
from riglib import bind_action, clear_pose, neutralize_double_deform  # noqa: E402
import seam_slip as SS  # noqa: E402


def argv_after_ddash():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def fetch_tris(meshes, dg):
    """每网格的三角索引（evaluated，全局序）。viewer 用它画模型表面。"""
    out = {}
    for ob in meshes:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        me.calc_loop_triangles()
        n = len(me.loop_triangles)
        if n:
            t = np.empty(n * 3, dtype=np.int64)
            me.loop_triangles.foreach_get("vertices", t)
            out[ob.name] = t.reshape(-1, 3)
        eo.to_mesh_clear()
    return out


def components(nv, edges):
    """顶点连通块 id（并查集），与 defect_export 同口径。"""
    parent = list(range(nv))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e0, e1 in edges:
        ra, rb = find(int(e0)), find(int(e1))
        if ra != rb:
            parent[ra] = rb
    ids = {}
    out = np.empty(nv, dtype=np.int32)
    for i in range(nv):
        r = find(i)
        if r not in ids:
            ids[r] = len(ids)
        out[i] = ids[r]
    return out, len(ids)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", required=True, help="GLB 交付件（带动画）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--step", type=int, default=1, help="逐帧步长（1=每帧）")
    ap.add_argument("--top-frames", type=int, default=60, help="最多导出多少个「有超线边」的帧")
    ap.add_argument("--top-edges", type=int, default=200, help="每帧最多导出多少条超线边")
    ap.add_argument("--actions", default="", help="只导这些动作（逗号分隔）；默认全部")
    ap.add_argument("--posed-frames", type=int, default=3,
                    help="导出最坏前 N 帧的变形位置快照（viewer「变形形态」层用）")
    a = ap.parse_args(argv_after_ddash())

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.abspath(a.glb))
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and mesh_children(o)]
    if not arms:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    arm = arms[0]
    meshes = mesh_children(arm)
    fixed = neutralize_double_deform(meshes)
    if fixed:
        print("DOUBLE_DEFORM 已中和:", fixed)
    print(f"ARM {arm.name} MESH {[m.name for m in meshes]}")

    bpy.context.view_layer.update()
    # rest 必须是**真静息**：GLB 导入后动画在 frame 1 就可能驱动骨架，
    # 直接 evaluate_positions 会把「已摆好的第一帧」当成静息基线 →
    # 读数变成「帧间差」而不是「相对静息的形变」（实测 idle 读成 16.6mm，
    # 官方 anim_probe 是 1.4mm）。所以先静音全部 NLA + 清 pose 再取基线。
    if arm.animation_data:
        arm.animation_data.action = None
        for t in getattr(arm.animation_data, "nla_tracks", []) or []:
            t.mute = True
    clear_pose(arm, keep_mode=True)
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    rest = evaluate_positions(meshes, dg)
    rest_len = {k: edge_lengths(v[0], v[1]) for k, v in rest.items()}
    names = list(rest.keys())
    voff, eoff = {}, {}
    nv = ne = 0
    for n in names:
        voff[n] = nv
        nv += len(rest[n][0])
        eoff[n] = ne
        ne += len(rest[n][1])
    pos = np.empty((nv, 3))
    edges_g = np.empty((ne, 2), dtype=np.int64)
    lo = np.array([1e9] * 3)
    hi = np.array([-1e9] * 3)
    for n in names:
        w, ev, _m = rest[n]
        # blender Z-up world → glTF Y-up world：(x, y, z) → (x, z, -y)（与 defect_export 同）
        pos[voff[n]:voff[n] + len(w)] = w[:, [0, 2, 1]] * [1.0, 1.0, -1.0]
        edges_g[eoff[n]:eoff[n] + len(ev)] = ev + voff[n]
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    height = float(hi[2] - lo[2])
    gate = max(1.0, height * 1000 * 0.009)
    print(f"HEIGHT {height:.4f}m GATE {gate:.2f}mm verts={nv} edges={ne}")

    tris = fetch_tris(meshes, dg)
    tris_g = [t + voff[n] for n, t in ((n, tris.get(n)) for n in names) if t is not None]
    tris_flat = np.concatenate(tris_g) if tris_g else np.empty((0, 3), dtype=np.int64)

    dom = np.empty(nv, dtype=object)
    for ob in meshes:
        d = SS.dominant_bone(ob)
        dom[voff[ob.name]:voff[ob.name] + len(d)] = d

    # 动作清单：NLA 里的 action 名 → 轨名
    nla_map = {}
    for t in getattr(arm.animation_data, "nla_tracks", []) or []:
        for st in t.strips:
            if st.action is not None:
                nla_map[st.action.name] = t.name
    acts = list(bpy.data.actions)
    if a.actions:
        want = {x.strip() for x in a.actions.split(",") if x.strip()}
        acts = [x for x in acts if x.name in want]
    print(f"ACTIONS {[x.name for x in acts]} nla={list(nla_map)}")

    sev = np.zeros(nv)
    poses_out = []
    action_summary = {}

    for act in acts:
        clear_pose(arm, keep_mode=True)
        if act.name in nla_map:
            arm.animation_data.action = None
            for t in arm.animation_data.nla_tracks:
                t.mute = (t.name != nla_map[act.name])
        else:
            for t in arm.animation_data.nla_tracks:
                t.mute = True
            ad, slot = bind_action(arm, act)
            if slot is None and getattr(act, "slots", None):
                print(f"  SKIP {act.name}: 动作 slot 不属于该骨架")
                continue
        f0, f1 = (int(round(x)) for x in act.frame_range)
        acc = defaultdict(float)
        cnt = defaultdict(int)
        bbox = {}
        worst = (0.0, None)
        act_frames = []
        for f in range(f0, f1 + 1, a.step):
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            posed = evaluate_positions(meshes, dg)
            frame_rec = {"pose": f"{act.name} f{f}", "label": f"{act.name} · 帧{f}",
                         "action": act.name, "frame": f,
                         "max_mm": 0.0, "over": 0, "edges": [], "seam": [], "bones": []}
            frame_acc = defaultdict(float)
            frame_cnt = defaultdict(int)
            for n in names:
                w, ev, _m = posed[n]
                if ev.shape != rest[n][1].shape:
                    continue
                # 拉伸为正，与 anim_probe / glb_probe 同口径（超线边 = 边被拉长）
                d = (edge_lengths(w, ev) - rest_len[n]) * 1000.0
                gi = eoff[n] + np.arange(len(ev))
                np.maximum.at(sev, edges_g[gi][:, 0], d)
                np.maximum.at(sev, edges_g[gi][:, 1], d)
                frame_rec["max_mm"] = max(frame_rec["max_mm"], float(d.max()))
                over = np.nonzero(d > gate)[0]
                frame_rec["over"] += int(len(over))
                if not len(over):
                    continue
                base = voff[n]
                for oi in over[np.argsort(-d[over])][:a.top_edges]:
                    ea, eb = int(ev[oi, 0]) + base, int(ev[oi, 1]) + base
                    frame_rec["edges"].append([ea, eb, round(float(d[oi]), 1),
                                               str(dom[ea]), str(dom[eb])])
                for oi in over:
                    ea, eb = int(ev[oi, 0]) + base, int(ev[oi, 1]) + base
                    for bn in (dom[ea], dom[eb]):
                        frame_acc[bn] += float(d[oi]) * 0.5
                        frame_cnt[bn] += 1
                        st = bbox.setdefault(bn, [1e9, 1e9, 1e9, -1e9, -1e9, -1e9])
                        mid = (w[int(ev[oi, 0])] + w[int(ev[oi, 1])]) * 0.5
                        st[0] = min(st[0], mid[0]); st[1] = min(st[1], mid[1]); st[2] = min(st[2], mid[2])
                        st[3] = max(st[3], mid[0]); st[4] = max(st[4], mid[1]); st[5] = max(st[5], mid[2])
                        acc[bn] += float(d[oi]) * 0.5
                        cnt[bn] += 1
            if frame_rec["max_mm"] > worst[0]:
                worst = (frame_rec["max_mm"], f)
            for bn, v in frame_acc.items():
                st = bbox.get(bn)
                if st:
                    frame_rec["bones"].append(
                        {"bone": bn, "acc_mm": round(v, 1), "edges": frame_cnt[bn],
                         "bbox": [round(x, 3) for x in st]})
            frame_rec["bones"].sort(key=lambda r: -r["acc_mm"])
            frame_rec["bones"] = frame_rec["bones"][:5]
            if frame_rec["over"]:
                act_frames.append(frame_rec)

        act_frames.sort(key=lambda r: -r["max_mm"])
        # 只留最坏前 N 帧（体积控制）；骨骼归因保留全动作汇总
        keep = act_frames[:a.top_frames]
        poses_out.extend(keep)
        top = sorted(acc.items(), key=lambda kv: -kv[1])[:10]
        action_summary[act.name] = {
            "worst_mm": round(worst[0], 2), "worst_frame": worst[1],
            "frames": [f0, f1], "step": a.step,
            "over_frames": len(act_frames),
            "bones": [{"bone": k, "acc_mm": round(v, 1), "edges": cnt[k],
                       "bbox": [round(x, 3) for x in bbox.get(k, [0] * 6)]}
                      for k, v in top],
        }
        print(f"ACTION {act.name} worst={worst[0]:.2f}mm @f{worst[1]} "
              f"over_frames={len(act_frames)} kept={len(keep)}")
        for k, v in top[:5]:
            bb = bbox.get(k, [0] * 6)
            print(f"    {k:<26} acc={v:8.1f} edges={cnt[k]:5d} "
                  f"bbox x[{bb[0]:+.2f},{bb[3]:+.2f}] z[{bb[2]:+.2f},{bb[5]:+.2f}]")

    poses_out.sort(key=lambda r: -r["max_mm"])
    if a.posed_frames > 0:
        for r in poses_out[a.posed_frames:]:
            r.pop("posed_positions", None)

    comp_id, n_comp = components(nv, edges_g)
    report = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": os.path.abspath(a.glb),
        "glb": os.path.abspath(a.glb),
        "mode": "anim",
        "space": "gltf_yup_world",
        "armature": arm.name,
        "height_m": round(height, 4),
        "gate_mm": round(gate, 2),
        "n_verts": nv, "n_edges": ne,
        "meshes": [{"name": n, "offset": voff[n], "count": len(rest[n][0])} for n in names],
        "positions": pos.round(4).tolist(),
        "triangles": tris_flat.tolist(),
        "edges": edges_g.tolist(),
        "severity": sev.round(1).tolist(),
        "seam_pairs_total": 0,
        "component_count": int(n_comp),
        "components": comp_id.tolist(),
        "uvs": [],
        "textures": [],
        "poses": poses_out,
        "action_summary": action_summary,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, separators=(",", ":"))
    kb = os.path.getsize(a.out) // 1024
    print(f"ANIM_DEFECT_EXPORT poses={len(poses_out)} verts={nv} edges={ne} → {a.out} ({kb} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
