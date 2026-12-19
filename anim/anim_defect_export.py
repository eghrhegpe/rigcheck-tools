# AI生成
"""anim_defect_export.py — 把**动作**的逐帧超线边导出成 defect_viewer 能直接渲的 JSON。

    blender -b --python _rigcheck/anim_defect_export.py -- --glb x.glb --out _rigcheck/reports/defect/<资产>/animdefect_x.json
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
  poses[i] = 一个动作的一帧 = {pose, label, action, frame, max_mm, over, edges[],
                                seam[], seam_over, seam_p95_mm, bones[]}
  edges[] = [顶点A, 顶点B, 增量mm, A端主导骨, B端主导骨]   ← 前端 tooltip 直接显示两端骨
  seam[]  = 每帧 top-N 滑移样本（同 edges 列序）；seam_over = 该帧全量超线接缝对数（真值）
            ← R24-F2 收口（docs/703）：动作通道接缝池不再恒空，同壳错位在动画里有数
  bones[] = 该帧超线边的**骨归因排行**（acc_mm / 边数 / bbox）——docs/505 的核心结论就靠这个
  posed_positions = 最坏前 `--posed-frames` 帧的变形位置（与 rest 同顶点序 + 同 glTF Y-up，
            只位置不同 → viewer 换 position 属性即画；R38-F52 前此项从不写入）
截断规则随读数走（docs/166）：帧保留条件 = 有超线边 **或有超线接缝对**（旧版只认 over，
「边干净、缝错开」的帧会静默丢失）；保留后仍只导最坏前 top-frames 个。
"""
import argparse
import math
import os
import sys
from collections import defaultdict
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from datetime import datetime

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from riglib import clear_pose, edge_lengths, fetch_tris, import_model, mesh_children, neutralize_double_deform, sample_world  # noqa: E402  （edge_lengths/fetch_tris/sample_world：探针侧唯一实现；import_model 导入收口 2026-12-02）
from anim_action_eval import (action_evaluation_context, build_action_plan,  # noqa: E402
                              iter_plan_frames, measure_edge_deform, set_frame)
from rigcheck_util import argv_after_ddash, components, gate_mm, keep_posed_positions, repo_rel, sha256_of, stitch, to_gltf, write_json  # noqa: E402  （R9-F3/F6：连通块与闸门口径唯一实现）

# 判据版本（docs/720 freshness 口径）：与 defect_export.DEFECT_TOOL_REV 同型；缺 rev 的旧读数=unpinned
# 2 = R38-F15 改绝对增量 + R38-F52 真写 posed_positions（旧读数按 revision 重算）
DEFECT_TOOL_REV = 2
from seam import seam_slip as SS    # noqa: E402
from tools.uv import outfit_scope as OS  # noqa: E402  （2026-12-04：读数落盘写 outfit，与读取端同一把尺）


from core.strain_metrics import (batch_triangle_strain, cluster_strain_events,  # noqa: E402
                                  filter_triangle_indices)

_STRAIN_STRETCH = 2.0
_STRAIN_SHEAR = 0.8
_STRAIN_COMP = 1.0 / _STRAIN_STRETCH


def _strain_clusters_from_events(events, strain_tris, rest, dom, voff, ob_by_name, top=20):
    """GLB 逐帧 strain 事件 → 聚类 + 骨骼/权重梯度归因（只作证据，不改旧边长判据）。"""
    if not events:
        return {"total_events": 0, "total_clusters": 0, "clusters": []}
    by_mesh = {}
    for e in events:
        by_mesh.setdefault(e["mesh"], []).append(e)
    clusters = []
    for name, evs in sorted(by_mesh.items()):
        tris = strain_tris.get(name)
        if tris is None or not len(tris):
            continue
        cs = cluster_strain_events(evs, rest[name][0], tris, rings=1)
        ob = ob_by_name.get(name)
        base = voff.get(name, 0)
        gi = {g.index: g.name for g in ob.vertex_groups} if ob is not None else {}
        vw = {}

        def _w(v):
            if v not in vw:
                acc = {}
                if ob is not None and v < len(ob.data.vertices):
                    for g in ob.data.vertices[v].groups:
                        if g.weight > 1e-6:
                            acc[gi.get(g.group, "?")] = float(g.weight)
                vw[v] = acc
            return vw[v]
        for c in cs:
            bones = {}
            for v in c["vertex_ids"]:
                gv = base + v
                bn = str(dom[gv]) if 0 <= gv < len(dom) else "?"
                if bn and bn != "?":
                    bones[bn] = bones.get(bn, 0) + 1
            wg = 0.0
            for ti in c["triangle_ids"]:
                if not (0 <= ti < len(tris)):
                    continue
                a, b, d = (int(tris[ti][0]), int(tris[ti][1]), int(tris[ti][2]))
                for u, v in ((a, b), (b, d), (d, a)):
                    wu, wv = _w(u), _w(v)
                    keys = set(wu) | set(wv)
                    dist = math.sqrt(sum((wu.get(k, 0.0) - wv.get(k, 0.0)) ** 2 for k in keys))
                    rl = float(np.linalg.norm(rest[name][0][u] - rest[name][0][v]))
                    wg = max(wg, dist / max(rl, 1e-4))
            c.update({"mesh_id": name, "part": "body",
                      "dominant_bones": [k for k, _ in sorted(bones.items(), key=lambda kv: (-kv[1], kv[0]))[:4]],
                      "weight_gradient": round(wg, 2), "weight_gradient_unit": "1/m",
                      "affected_area_cm2": round(float(c.get("affected_area", 0.0)) * 1e4, 2)})
            clusters.append(c)
    clusters.sort(key=lambda c: (-c["max_stretch"], -c["affected_area"], c["mesh_id"], c["triangle_ids"][0]))
    return {"total_events": len(events), "total_clusters": len(clusters),
            "returned_clusters": min(len(clusters), top), "clusters": clusters[:top]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", required=True, help="GLB 交付件（带动画）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--step", type=int, default=1, help="逐帧步长（1=每帧）")
    ap.add_argument("--top-frames", type=int, default=60, help="最多导出多少个「有超线边」的帧")
    ap.add_argument("--top-edges", type=int, default=200, help="每帧最多导出多少条超线边")
    ap.add_argument("--top-seam", type=int, default=200, help="每帧最多导出多少对接缝点（R24：动作通道补接缝池）")
    ap.add_argument("--actions", default="", help="只导这些动作（逗号分隔）；默认全部")
    ap.add_argument("--posed-frames", type=int, default=3,
                    help="导出最坏前 N 帧的变形位置快照（viewer「变形形态」层用；与 rest 同顶点序 + 同 glTF Y-up）")
    ap.add_argument("--outfit", default="",
                    help="本读数归属服装（如 私服/校服）。不传则从源路径按 outfit_scope 判据推定并标 outfit_inferred")
    ap.add_argument("--strain", action="store_true",
                    help="额外输出逐帧三角形应变聚类证据 strain_actions（不改原有边长判据）")
    a = ap.parse_args(argv_after_ddash())

    _meshes, arms_all, _ = import_model(a.glb)
    arms = [o for o in arms_all if mesh_children(o)]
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
    # 直接 sample_world 会把「已摆好的第一帧」当成静息基线 →
    # 读数变成「帧间差」而不是「相对静息的形变」（实测 idle 读成 16.6mm，
    # 官方 anim_probe 是 1.4mm）。所以先静音全部 NLA + 清 pose 再取基线。
    if arm.animation_data:
        arm.animation_data.action = None
        for t in getattr(arm.animation_data, "nla_tracks", []) or []:
            t.mute = True
    clear_pose(arm, keep_mode=True)
    set_frame(1)
    dg = bpy.context.evaluated_depsgraph_get()
    rest = sample_world(meshes, dg)
    rest_len = {k: edge_lengths(v[0], v[1]) for k, v in rest.items()}
    # —— 全局顶点/边/三角索引空间（拼接与轴向转换 = rigcheck_util.stitch，与 defect_export 同一条实现）——
    tris_by_name = fetch_tris(meshes, dg)
    strain_tris = {}
    if a.strain:
        for _n, _t in tris_by_name.items():
            if _t is not None and len(_t) and _n in rest:
                strain_tris[_n] = _t[filter_triangle_indices(rest[_n][0], _t)]
    g = stitch(rest, tris=tris_by_name)
    names, voff, eoff, owner = g["names"], g["voff"], g["eoff"], g["owner"]
    nv, ne, pos, edges_g, tris_flat = g["nv"], g["ne"], g["pos"], g["edges"], g["tris"]
    height = g["height"]
    gate = gate_mm(height)
    print(f"HEIGHT {height:.4f}m GATE {gate:.2f}mm verts={nv} edges={ne}")

    dom = np.empty(nv, dtype=object)
    for ob in meshes:
        d = SS.dominant_bone(ob)
        dom[voff[ob.name]:voff[ob.name] + len(d)] = d

    # —— 接缝池（R24-F2 收口，docs/703 plan②）：旧版动作通道 seam 恒空（硬写 seam_pairs_total:0），
    #    同壳错位（seam_slip 的盲区读数）在动画里没有任何数字。配对逻辑与 defect_export 同一条：
    #    静息 KD 树近邻 + 主导骨不同 = 接缝对（seam_slip.build_pairs，tol 0.006 同口径）。
    parts = {n: (rest[n][0], voff[n], len(rest[n][0])) for n in names}
    pi, pj, _dom2 = SS.build_pairs(meshes, parts, 0.006,
                                   lambda m: print(f"  {m}"), dominant=dom)
    print(f"SEAM_PAIRS {len(pi)}")

    # 动作清单与 NLA/slot 绑定计划：与 anim_probe 同一实现（anim_action_eval）。
    acts = list(bpy.data.actions)
    if a.actions:
        want = {x.strip() for x in a.actions.split(",") if x.strip()}
        acts = [x for x in acts if x.name in want]
    plans = build_action_plan(arm, acts)
    plan_by_name = {p["name"]: p for p in plans}
    nla_tracks = sorted({r["track"] for p in plans for r in p["refs"]})
    print(f"ACTIONS {[x.name for x in acts]} nla={nla_tracks}")

    sev = np.zeros(nv)
    poses_out = []
    action_summary = {}
    strain_actions = {}
    ob_by_name = {m.name: m for m in meshes}

    for plan in plans:
        act = plan["action"]
        if plan["ambiguous"]:
            print(f"  AMBIGUOUS {act.name}: NLA 引用 {len(plan['refs'])} 条 tracks={plan['tracks']} → 选 {plan['track']}")
        with action_evaluation_context(arm, plan) as ctx:
            bound = ctx.bound
            if bound["skip"]:
                print(f"  SKIP {act.name}: 动作 slot 不属于该骨架")
                continue
            frame_seq = list(iter_plan_frames(plan, a.step))
            if not frame_seq:
                print(f"  SKIP {act.name}: 没有落在采样窗内的帧")
                continue
            f0, f1 = frame_seq[0]["scene_frame"], frame_seq[-1]["scene_frame"]
            acc = defaultdict(float)
            cnt = defaultdict(int)
            bbox = {}
            worst = (0.0, None)
            act_frames = []
            st_events = []
            for fr in frame_seq:
                f = fr["scene_frame"]
                ctx.set_frame(f)
                dg = bpy.context.evaluated_depsgraph_get()
                posed = sample_world(meshes, dg)
                frame_rec = {"pose": f"{act.name} f{f}", "label": f"{act.name} · 帧{f}",
                             "action": act.name, "frame": f,
                             "max_mm": 0.0, "over": 0, "edges": [], "seam": [],
                             "seam_over": 0, "seam_p95_mm": 0.0, "bones": []}
                if fr["action_frame"] != f:
                    frame_rec["action_frame"] = fr["action_frame"]
                    frame_rec["sampling_domain"] = fr["domain"]
                frame_acc = defaultdict(float)
                frame_cnt = defaultdict(int)
                for n in names:
                    w, ev = posed[n]
                    if ev.shape != rest[n][1].shape:
                        continue
                    if a.strain and n in strain_tris and len(strain_tris[n]):
                        _st = batch_triangle_strain(rest[n][0], w, strain_tris[n])
                        _vm = _st["valid"]
                        _s1, _s2, _sh = _st["stretch_max"], _st["compression_min"], _st["shear"]
                        _over = _vm & ((_s1 > _STRAIN_STRETCH) | (_sh > _STRAIN_SHEAR) | (_s2 < _STRAIN_COMP))
                        for _k in np.nonzero(_over)[0]:
                            st_events.append({"frame": int(f), "mesh": n, "triangle_id": int(_k),
                                              "stretch_max": round(float(_s1[_k]), 4),
                                              "compression_min": round(float(_s2[_k]), 4),
                                              "shear": round(float(_sh[_k]), 4),
                                              "area_ratio": round(float(_st["area_ratio"][_k]), 4)})
                    # 绝对增量 + max/p95/over/worst_edges 走共享度量层（口径单源 edge_delta_mm）。
                    metric = measure_edge_deform(rest_len[n], edge_lengths(w, ev), gate, top_n=a.top_edges)
                    d = metric["delta"]
                    gi = eoff[n] + np.arange(len(ev))
                    np.maximum.at(sev, edges_g[gi][:, 0], d)
                    np.maximum.at(sev, edges_g[gi][:, 1], d)
                    frame_rec["max_mm"] = max(frame_rec["max_mm"], metric["max_mm"])
                    over = metric["over_indices"]
                    frame_rec["over"] += metric["over_count"]
                    if not len(over):
                        continue
                    base = voff[n]
                    for oi, mmv in metric["worst_edges"]:
                        ea, eb = int(ev[oi, 0]) + base, int(ev[oi, 1]) + base
                        frame_rec["edges"].append([ea, eb, round(mmv, 1),
                                                   str(dom[ea]), str(dom[eb])])
                    for oi in over:
                        # R14：每边算一次 half/mid（原先帧级与动作级、两条归因各重复一遍同值累加）
                        e0, e1 = int(ev[oi, 0]), int(ev[oi, 1])
                        half = float(d[oi]) * 0.5
                        mid = (w[e0] + w[e1]) * 0.5
                        for bn in (dom[e0 + base], dom[e1 + base]):
                            frame_acc[bn] += half
                            frame_cnt[bn] += 1
                            acc[bn] += half
                            cnt[bn] += 1
                            st = bbox.setdefault(bn, [1e9, 1e9, 1e9, -1e9, -1e9, -1e9])
                            st[0] = min(st[0], mid[0]); st[1] = min(st[1], mid[1]); st[2] = min(st[2], mid[2])
                            st[3] = max(st[3], mid[0]); st[4] = max(st[4], mid[1]); st[5] = max(st[5], mid[2])
                # 接缝滑移（R24-F2 收口）：与 defect_export 同口径——delta=posed-rest 逐顶点，
                # slip=|delta[pi]−delta[pj]|。全量超线对数 seam_over + p95 落真值，top-N 样本进 seam[]。
                # 动作通道原先 seam 恒空：同壳错位（seam_slip 盲区）在动画里现在有了数。
                if len(pi):
                    delta = np.zeros((nv, 3))
                    for n in names:
                        w = posed[n][0]
                        delta[voff[n]:voff[n] + len(w)] = w - rest[n][0]
                    slip = np.linalg.norm(delta[pi] - delta[pj], axis=1) * 1000.0
                    frame_rec["seam_over"] = int((slip > gate).sum())
                    frame_rec["seam_p95_mm"] = round(float(np.percentile(slip, 95)), 1)
                    top = np.argsort(-slip)[:a.top_seam]
                    same = owner[pi[top]] == owner[pj[top]]
                    for k, i in enumerate(top):
                        ia, ib = int(pi[i]), int(pj[i])
                        frame_rec["seam"].append([ia, ib, round(float(slip[i]), 1), bool(same[k]),
                                                  str(dom[ia]), str(dom[ib])])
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
                # 保留条件（R24-F2 收口）：原来只看 `over`（边超线）——「边变形干净、接缝错位大」的帧
                # （seam_slip 盲区读数的动作通道版本）会被整个丢掉。现在 `seam_over`（接缝对超线数）
                # 同样触发保留：动作通道里同壳错位的帧不再因「没有超线边」而静默消失。
                if frame_rec["over"] or frame_rec["seam_over"]:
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
            if a.strain:
                _srep = _strain_clusters_from_events(st_events, strain_tris, rest, dom, voff, ob_by_name)
                _srep["action"] = act.name
                strain_actions[act.name] = _srep
                print("STRAIN %s events=%d clusters=%d worst_stretch=%.2f" % (
                    act.name, _srep["total_events"], _srep["total_clusters"],
                    max([c["max_stretch"] for c in _srep["clusters"]] or [1.0])))
            print(f"ACTION {act.name} worst={worst[0]:.2f}mm @f{worst[1]} "
                  f"over_frames={len(act_frames)} kept={len(keep)}")
            for k, v in top[:5]:
                bb = bbox.get(k, [0] * 6)
                print(f"    {k:<26} acc={v:8.1f} edges={cnt[k]:5d} "
                      f"bbox x[{bb[0]:+.2f},{bb[3]:+.2f}] z[{bb[2]:+.2f},{bb[5]:+.2f}]")

    poses_out.sort(key=lambda r: -r["max_mm"])
    if a.posed_frames > 0:
        # R38-F52：`--posed-frames` 原先是**死参数**（全文件只有 pop、从无赋值）⇒ viewer
        # 判 `D.poses.some(p => p.posed_positions)` 恒假，「变形形态」层对动作读数永久置灰。
        # 现在按最终排序取最坏前 N 条，**二次摆到该帧**再采位置（只采 N 帧，不把每帧坐标
        # 都留在内存里；大件 nv×3×8B × 60 帧会吃掉上百 MB）。
        by_name = {x.name: x for x in acts}

        def _positions(rec):
            act = by_name.get(rec.get("action"))
            if act is None:
                return None
            plan = plan_by_name.get(act.name) or build_action_plan(arm, [act])[0]
            with action_evaluation_context(arm, plan) as ctx:
                ctx.set_frame(int(rec["frame"]))
                dg2 = bpy.context.evaluated_depsgraph_get()
                posed2 = sample_world(meshes, dg2)
                pp = np.empty((nv, 3), dtype=np.float64)
                for n in names:
                    w = posed2[n][0]
                    if len(w) != len(rest[n][0]):
                        return None     # 拓扑对不上就不挂空壳（同主循环的 shape 守卫）
                    pp[voff[n]:voff[n] + len(w)] = to_gltf(w)
                return pp.round(4).tolist()

        got = keep_posed_positions(poses_out, a.posed_frames, _positions)
        print(f"POSED_POSITIONS {got} 帧（viewer 变形形态层；--posed-frames={a.posed_frames}）")

    comp_id, n_comp = components(nv, edges_g)
    _src_rel = repo_rel(a.glb)
    _idx = OS.status_index(OS.asset_from_outpath(a.out))
    _outfit, _inferred = OS.stamp_source(_idx, _src_rel, explicit=a.outfit or None)
    report = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": _src_rel,
        "glb": repo_rel(a.glb),
        "outfit": _outfit,
        "outfit_inferred": _inferred,
        # 读数指纹（2026-12-02 普查 top3③）：anim 侧原来连 probe_ref 都没有，最差一档——
        # 补 src_sha256 + rev 与静态侧同口径（源件重导/判据升级 → 消费端判旧）
        "src_sha256": sha256_of(a.glb, short=16),
        "defect_rev": DEFECT_TOOL_REV,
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
        "seam_pairs_total": int(len(pi)),
        # R24-F2 收口：动作通道接缝真值（旧版硬写 0）——全帧接缝超线对合计 + 全量 top-200 样本里的最坏
        "seam_over_total": int(sum(r.get("seam_over", 0) for r in poses_out)),
        # 口径与 defect_export.py 同型：seam rec = [ia, ib, mm, same, dom_a, dom_b]，
        # 守卫（if r.get("seam")）已保证非空；防御写法防守卫日后被删时 KeyError（2026-12-02 评审 L5）。
        "seam_worst_mm": round(max([r.get("seam", [[]])[0][2] for r in poses_out if r.get("seam")] or [0.0]), 1),
        # 截断规则随读数走（docs/166）：动作读数比静态多一维——帧本身也只导前 N 个
        "top_edges": int(a.top_edges), "top_frames": int(a.top_frames), "top_seam": int(a.top_seam),
        "component_count": int(n_comp),
        "components": comp_id.tolist(),
        "uvs": [],
        "textures": [],
        "poses": poses_out,
        "action_summary": action_summary,
    }
    if a.strain:
        report["strain_actions"] = strain_actions
    write_json(a.out, report)
    kb = os.path.getsize(a.out) // 1024
    print(f"ANIM_DEFECT_EXPORT poses={len(poses_out)} verts={nv} edges={ne} → {a.out} ({kb} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
