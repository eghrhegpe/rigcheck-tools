# AI生成
"""defect_export.py — 把探针读数变成「哪里有问题」：最坏姿态重跑 → 超线边/装配接缝点坐标导出

    # 形变模式（GLB 交付件，超线边 + 接缝 + 顶点热力）
    blender -b --python _rigcheck/defect_export.py -- --glb x.glb --probe probe.json --out _rigcheck/reports/defect/<资产>/defect_x.json
    # 结构模式（.blend / OBJ：真拓扑线框 + 连通块着色，无姿态——glTF 不装四边面，
    # 四边布线只能在 blend/obj 源上看）；真实 blend 形变：--blend x.blend --deform --gate-json g6.json
    # （gate-json 给最坏 (bone, deg, deg_z) 姿态，约束按 core.pose.apply_deg 静音并与 gate 同口径）
    blender -b --python _rigcheck/defect_export.py -- --blend x.blend --out _rigcheck/reports/defect/<资产>/defect_x.json
    blender -b --python _rigcheck/defect_export.py -- --obj x.obj --out _rigcheck/reports/defect/<资产>/defect_x.json
    形变模式可选：--top-poses 10 --top-edges 400 --top-seam 200 --named 3 --bones a,b（无 probe 报告时手动点名）
    读数按资产分目录（reports/defect/<资产>/）＝与 viewer 的 POST /api/defect 落盘同址：平铺时 defect_unicorn*.json 两件同名族分属碧蓝与战舰，跨资产互踩（docs/146 §六）。

为什么不是给 probe_deform / seam_slip 加参数：
  两个探针的 JSON 只落计数与最坏值（多少条超线），视觉工作要的是「哪几条、在模型哪个位置」。
  本脚本不新算指标——姿态清单直接抄现成 probe 报告的最坏条目（gt_edge, max_mm 排序），
  逐姿态重跑后导出元素级坐标；姿态 mm 是当场重测的，与交付读数一致性由 gate 公式保证。
接缝复用 seam_slip 的配对逻辑（KD 树近邻 + 主导骨不同 = 接缝对，描边副本已排除），
在同一个姿态循环里顺带量滑移——不另起一轮 Blender，也不复制那份代码。
输出 defect.json 自带快照网格（positions/triangles/edges，space=gltf_yup_world），
defect_viewer 拿 JSON 就能渲：不需要解析 GLB，也不存在「Blender 顶点序 ≠ glTF 顶点序」的错位问题。
edges 是真实拓扑边（me.edges）——四边面源不含对角线，viewer 线框开关显示的就是真四边布线；
components = 顶点连通块 id（BFS/并查集），碎块诊断用。
severity = 该顶点在本次导出的最坏姿态里最大的边长增量(mm)，只覆盖被选中的姿态（top-N），不是全姿态包络。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from pathlib import Path
import argparse
import json
import os
import re
import sys
from datetime import datetime

import bpy
import numpy as np

# 判据版本（docs/720 freshness 口径）：缺 rev 的旧读数=unpinned，消费端标注不阻塞
DEFECT_TOOL_REV = 1
from mathutils import Euler

from riglib import clear_pose, edge_lengths, fetch_tris, import_model, mesh_children, neutralize_double_deform, sample_world  # noqa: E402  （fetch_tris 曾与 anim_defect_export 逐字各一份；sample_world 是顶点采样唯一实现；import_model 导入收口 2026-12-02）
from rigcheck_util import argv_after_ddash, components, gate_mm, refused_empty_deform, repo_rel, sha256_of, stitch, to_gltf, write_json, read_json  # noqa: E402
from core import seam_slip as SS    # noqa: E402
from core import outfit_scope as OS  # noqa: E402  （2026-12-04：读数落盘写 outfit，与读取端同一把尺）


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", default="", help="形变模式源：GLB 交付件（探针姿态重跑 + 接缝 + 热力）")
    ap.add_argument("--obj", default="", help="结构模式源：OBJ（真拓扑线框 + 连通块，无姿态）")
    ap.add_argument("--blend", default="", help="结构模式源：.blend（同 obj，读工程四边拓扑）；配合 --deform 可做真实骨架形变")
    ap.add_argument("--deform", action="store_true", help="配合 --blend：按真实骨架做形变模式（需 --gate-json 或 --bones）")
    ap.add_argument("--gate-json", default="", help="从 bind_gate 的 g6.parts 读取最坏 (bone, deg, deg_z) 姿态")
    ap.add_argument("--probe", default="", help="现成 probe_deform/glb_probe 报告，取其最坏姿态清单")
    ap.add_argument("--out", required=True)
    ap.add_argument("--top-poses", type=int, default=10)
    ap.add_argument("--top-edges", type=int, default=400, help="每姿态最多导出多少条超线边（按 mm 降序）")
    ap.add_argument("--top-seam", type=int, default=200, help="每姿态最多导出多少对接缝点")
    ap.add_argument("--named", type=int, default=3, help="追加多少个最坏命名复合姿态（walk/arm_raise…）")
    ap.add_argument("--bones", default="", help="无 probe 报告时的回退：逗号分隔骨名，每根跑 X/Y/Z ±45")
    ap.add_argument("--deg", type=float, default=45.0)
    ap.add_argument("--posed-poses", type=int, default=3,
                    help="导出最坏前 N 个姿态的变形位置快照（viewer「变形形态」层用；0=不带，省体积）")
    ap.add_argument("--outfit", default="",
                    help="本读数归属服装（如 私服/校服）。不传则从源路径按 outfit_scope 判据推定并标 outfit_inferred")
    a = ap.parse_args(argv_after_ddash())

    if sum(bool(x) for x in (a.glb, a.obj, a.blend)) != 1:
        print("source 三选一：--glb（形变模式）/ --obj 或 --blend（结构模式）")
        return 2
    pi = pj = np.empty(0, dtype=np.int64)
    mode = "deform"
    if a.glb:
        _m, arms_all, _o = import_model(a.glb)
        arms = [o for o in arms_all if mesh_children(o)]
        if not arms:
            print("NO_ARMATURE_WITH_MESH")
            return 2
        arm = arms[0]
        meshes = sorted(mesh_children(arm), key=lambda o: o.name)
        neutralize_double_deform(meshes)
    elif a.blend and a.deform:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
        src = a.blend
        from core import bind_scope as _bs
        arm, meshes = _bs.pick_targets(list(bpy.context.view_layer.objects))
        if arm is None or not meshes:
            print("NO_ARMATURE_WITH_MESH")
            return 2
        meshes = sorted(meshes, key=lambda o: o.name)
    else:
        if a.blend:
            bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
            src = a.blend
        else:
            meshes, _arms, _o = import_model(a.obj)
            src = a.obj
        mode = "structure"
        meshes = sorted(
            (ob for ob in bpy.data.objects
             if ob.type == "MESH" and len(ob.data.vertices) and len(ob.data.polygons)),
            key=lambda o: -len(o.data.vertices))
        arm = None
        if not meshes:
            print("NO_MESH")
            return 2
        print(f"STRUCTURE_MODE {os.path.abspath(src)} meshes={len(meshes)}")
    if arm:
        clear_pose(arm)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    rest = sample_world(meshes, dg)
    rest_len = {k: edge_lengths(v[0], v[1]) for k, v in rest.items()}
    # —— 全局顶点/边/三角索引空间（拼接与轴向转换在 rigcheck_util.stitch）——
    g = stitch(rest, tris=fetch_tris(meshes, dg))
    names, voff, eoff, owner = g["names"], g["voff"], g["eoff"], g["owner"]
    nv, ne, pos, edges_g, tris_flat = g["nv"], g["ne"], g["pos"], g["edges"], g["tris"]
    height = g["height"]
    gate = gate_mm(height)
    print(f"ASSET {arm.name if arm else '(structure)'} height={height:.3f}m gate={gate:.2f}mm meshes={len(meshes)}")

    dom = np.empty(nv, dtype=object)
    if mode == "deform":
        for ob in meshes:
            d = SS.dominant_bone(ob)
            dom[voff[ob.name]:voff[ob.name] + len(d)] = d
    else:
        dom[:] = ""

    # —— 接缝对（形变模式才有：静息 KD 树配对，主导骨不同 + 距离≤tol，描边副本不配对）——
    if mode == "deform":
        parts = {n: (rest[n][0], voff[n], len(rest[n][0])) for n in names}
        pi, pj, _dom2 = SS.build_pairs(meshes, parts, 0.006,
                                       lambda m: print(f"  {m}"), dominant=dom)
        print(f"SEAM_PAIRS {len(pi)}")

    # —— 姿态清单：优先抄 probe 报告的最坏条目（结构模式无姿态）——
    sel = []
    # 姿态来源与跳过数一律进 json（R13-F5）：探针选错骨架时骨名对不上，下面整批 SKIP，
    # 原先只在 stdout 打一行、响应只看「json 能否 load」→ 削减过的读数照报成功。
    probe_stats = None
    if mode == "deform":
        if a.probe and os.path.exists(a.probe):
            rep = read_json(a.probe)
            singles = sorted(
                [r for r in rep.get("all_poses", []) if r.get("gt_edge", 0) > 0],
                key=lambda r: (r["gt_edge"], r["max_mm"]), reverse=True)[:a.top_poses]
            for r in singles:
                sel.append({"bone": r["bone"], "bones": [r["bone"]], "axis": r["axis"],
                            "deg": r["deg"], "src": "single"})
            named = sorted(
                [r for r in rep.get("named_poses", []) if r.get("gt_edge", 0) > 0 and "bones" in r],
                key=lambda r: (r["gt_edge"], r["max_mm"]), reverse=True)[:a.named]
            for r in named:
                sel.append({"pose": r["pose"], "bones": list(r["bones"]), "axis": r["axis"],
                            "deg": r["deg"], "src": "named"})
            probe_stats = {"file": os.path.basename(a.probe),
                           "armature": rep.get("armature"), "height_m": rep.get("height_m"),
                           "single": len(singles), "named": len(named)}
            print(f"POSES_FROM_PROBE single={len(singles)} named={len(named)} ({a.probe})")
        if a.gate_json and os.path.exists(a.gate_json):
            _rep = read_json(a.gate_json)
            _rows = ((_rep.get("g6") or {}).get("parts") or [])
            for _r in _rows:
                if not _r.get("worst_bone") or _r.get("deg") is None:
                    continue
                _pn = _r.get("part_worst") if _r.get("part") == "*union*" else _r.get("part")
                _we = _r.get("worst_edge") or []
                _wg = ([voff[_pn] + int(_we[0]), voff[_pn] + int(_we[1])]
                       if _pn in voff and len(_we) == 2 else None)
                sel.append({"bone": _r["worst_bone"], "bones": [_r["worst_bone"]],
                            "axis": "X", "deg": float(_r["deg"]),
                            "z": float(_r.get("deg_z") or 0.0), "src": "gate",
                            "part": _r.get("part", ""), "we_globals": ([_wg] if _wg else [])})
            print(f"POSES_FROM_GATE rows={len(sel)} ({a.gate_json})")
        if not sel and a.bones:
            for bn in [x.strip() for x in a.bones.split(",") if x.strip()]:
                for axis in "XYZ":
                    for sign in (1, -1):
                        sel.append({"bone": bn, "bones": [bn], "axis": axis,
                                    "deg": a.deg * sign, "src": "manual"})
            print(f"POSES_FROM_BONES {len(sel)}")
        if not sel:
            print("NO_POSES_SELECTED — 传 --probe 报告或 --bones 骨名清单")
            return 2
        seen, uniq = {}, []
        for s in sel:
            key = (tuple(s["bones"]), s["axis"], s["deg"], s.get("z"))
            if key not in seen:
                seen[key] = s
                uniq.append(s)
            else:
                seen[key].setdefault("we_globals", []).extend(s.get("we_globals") or [])
        sel = uniq

    sev = np.zeros(nv)  # 顶点级严重度：导出姿态里的最大边长增量
    poses_out = []
    n_skip = 0
    from core import pose as _cp, pose_util as _pu
    for item in sel:
        if item.get("src") == "gate":
            _pu.unmute_all()
        clear_pose(arm)
        ok = True
        if item.get("src") == "gate":
            ok = _cp.apply_deg(arm, item["bones"][0], item["deg"], 0.0,
                               float(item.get("z") or 0.0), mute_fn=_pu.mute)
        else:
            for bn in item["bones"]:
                pb = arm.pose.bones.get(bn)
                if pb is None:
                    ok = False
                    break
                e = [0.0, 0.0, 0.0]
                e["XYZ".index(item["axis"])] = np.deg2rad(item["deg"])
                pb.rotation_euler = Euler(e, "XYZ")
        if not ok:
            n_skip += 1
            print(f"  SKIP {item.get('bone') or item.get('pose')}（骨不存在）")
            continue
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        posed = sample_world(meshes, dg)

        edge_recs, pose_max, over_total = [], 0.0, 0
        for n in names:
            w, ev = posed[n]
            if ev.shape != rest[n][1].shape:
                continue
            d = np.abs(edge_lengths(w, ev) - rest_len[n]) * 1000.0
            pose_max = max(pose_max, float(d.max()))
            gi = eoff[n] + np.arange(len(ev))
            np.maximum.at(sev, edges_g[gi][:, 0], d)
            np.maximum.at(sev, edges_g[gi][:, 1], d)
            over = np.nonzero(d > gate)[0]
            over_total += len(over)
            if len(over):
                base = voff[n]
                for oi in over[np.argsort(-d[over])][:a.top_edges]:
                    ea, eb = int(ev[oi, 0]) + base, int(ev[oi, 1]) + base
                    edge_recs.append([ea, eb, round(float(d[oi]), 1),
                                      str(dom[ea]), str(dom[eb])])

        _bone = str(item.get("bone") or "")
        for _wg in item.get("we_globals") or []:
            _key = frozenset(_wg)
            if any(frozenset((int(e[0]), int(e[1]))) == _key and (e[3] == _bone or e[4] == _bone)
                   for e in edge_recs):
                continue
            for n in names:
                lo, hi = voff[n], voff[n] + len(rest[n][0])
                if lo <= _wg[0] < hi and lo <= _wg[1] < hi:
                    _ia, _ib = _wg[0] - lo, _wg[1] - lo
                    w = posed[n][0]
                    _mm = abs(float(np.linalg.norm(w[_ia] - w[_ib]) -
                                    np.linalg.norm(rest[n][0][_ia] - rest[n][0][_ib])) * 1000.0)
                    edge_recs.append([int(_wg[0]), int(_wg[1]), round(_mm, 1), _bone, _bone])
                    break

        seam_recs = []
        seam_over = seam_p95 = 0
        if len(pi):
            delta = np.zeros((nv, 3))
            for n in names:
                w = posed[n][0]
                delta[voff[n]:voff[n] + len(w)] = w - rest[n][0]
            slip = np.linalg.norm(delta[pi] - delta[pj], axis=1) * 1000.0
            # R24 收口（docs/703 plan①）：滑移全量真值随姿态落盘——旧读数只有 top-N 样本，
            # 「接缝超线对数」无从全量读（seam_slip 的 in_over/cross_over 口径，seam_slip.py:248）。
            # seam 侧无顶点级截断问题（对数就是全量），与边侧「导出样本≠真值」区分开。
            seam_over = int((slip > gate).sum())
            seam_p95 = round(float(np.percentile(slip, 95)), 1)
            top = np.argsort(-slip)[:a.top_seam]
            same = owner[pi[top]] == owner[pj[top]]
            for k, i in enumerate(top):
                ia, ib = int(pi[i]), int(pj[i])
                seam_recs.append([ia, ib, round(float(slip[i]), 1), bool(same[k]),
                                  str(dom[ia]), str(dom[ib])])

        rec = {k: item[k] for k in ("bone", "pose", "bones", "axis", "deg", "src", "z", "part") if k in item}
        rec.update({"max_mm": round(pose_max, 2), "over": over_total,
                    "edges": edge_recs, "seam": seam_recs,
                    "seam_over": seam_over, "seam_p95_mm": seam_p95})
        # 变形位置快照：与 rest 同一套顶点序 + 同一 glTF Y-up 转换（(x,y,z)→(x,z,-y)），
        # 仅位置数组不同 → viewer 换 position 属性即画，不重新定朝向、无顶点序错位风险。
        if a.posed_poses:
            pp = np.empty((nv, 3))
            for n in names:
                w = posed[n][0]
                pp[voff[n]:voff[n] + len(w)] = to_gltf(w)
            rec["posed_positions"] = pp.round(4).tolist()
        poses_out.append(rec)
        tag = rec.get("bone") or rec.get("pose")
        print(f"  {tag or '?'} {item['axis']}{item['deg']:+.0f}  max={pose_max:8.2f}mm  "
              f"over={over_total}  edges_out={len(edge_recs)}  seam_out={len(seam_recs)}")

    poses_out.sort(key=lambda r: -r["max_mm"])
    # 变形位置快照只留最坏前 N 条（排序后剥掉多余的，控制 JSON 体积）
    if a.posed_poses and len(poses_out) > a.posed_poses:
        for r in poses_out[a.posed_poses:]:
            r.pop("posed_positions", None)
    if arm:
        _pu.unmute_all()
        clear_pose(arm)
        bpy.context.view_layer.update()
    comp_id, n_comp = components(nv, edges_g)
    print(f"COMPONENTS {n_comp}")

    # UV 收集 (每顶点取首个 loop 的 uv; GLB 角点已拆分故基本一一对应) + 贴图外置
    # R14：逐 poly/逐 loop 的 Python 扫描换 foreach_get + np.unique——polygons 按索引序、
    # loop_indices 连续，所以「首个 loop」= loop 索引序的首次出现，np.unique 文档保证返回首现。
    uvs_arr = np.zeros(nv * 2)
    n_uv = 0
    for m in meshes:
        me = m.data
        if not me.uv_layers or m.name not in voff:
            continue
        off = voff[m.name]
        nloop = len(me.loops)
        if not nloop:
            continue
        uvl = me.uv_layers[0]
        lvid = np.empty(nloop, dtype=np.intc)
        me.loops.foreach_get("vertex_index", lvid)
        luv = np.empty(nloop * 2, dtype=np.float64)
        uvl.data.foreach_get("uv", luv)
        uniq, first = np.unique(lvid, return_index=True)
        uvs_arr.reshape(nv, 2)[off + uniq] = np.round(luv.reshape(-1, 2)[first], 4)
        n_uv += len(uniq)
    uvs = uvs_arr.tolist()
    print(f"UV {n_uv}/{nv}")
    textures = []
    out_dir = os.path.dirname(os.path.abspath(a.out))
    for im in bpy.data.images:
        if im.size[0] == 0 or im.users == 0:
            continue
        tex = {"name": im.name, "w": im.size[0], "h": im.size[1], "img": ""}
        try:
            fp = bpy.path.abspath(im.filepath_raw) if im.filepath_raw else None
            if fp and os.path.exists(fp):
                data, ext = Path(fp).read_bytes(), os.path.splitext(fp)[1]
            elif im.packed_file:
                data, ext = im.packed_file.data, "." + (im.file_format or "PNG").lower()
            else:
                data = None
            if data:
                fn = re.sub(r"[^\w.\-]", "_", im.name) + (ext or ".png")
                with open(os.path.join(out_dir, fn), "wb") as fh:
                    fh.write(data)
                tex["img"] = fn
        except Exception as e:
            print(f"  tex skip {im.name}: {e}")
        textures.append(tex)
    print(f"TEXTURES {len(textures)} 外置 {sum(1 for t in textures if t['img'])}")

    # —— 骨架对不上的假干净守卫（R26）：deform 模式选定了姿态却全被 skip（骨名/骨架不匹配，
    #    典型 = 拿旧骨架 probe 喂新骨架指针 GLB，如 lian_tri_anim_probe_v 的 Armature/L_CalfTwist01
    #    喂 Lian_Rig/DEF 骨）→ 零姿态读数写出来的 seam_worst_mm 字段「在场但恒 0」，前端
    #    seamFull=(!=null) 误读成「全量真值·干净」，把最危险件的缝病报成无缝病。拒出件，回 2。
    if refused_empty_deform(mode, len(sel), len(poses_out)):
        print(f"REFUSED_EMPTY_DEFORM — 选定 {len(sel)} 姿态全部 skip（骨架/骨名不匹配），"
              f"拒写零姿态假干净读数；核对 --probe 的 armature 是否 = 目标 GLB 的骨架")
        return 2

    # 服装归属写进读数本体：显式 --outfit 优先，否则从源路径按同一判据推定。
    # 存量老路径（绑定成品/xxx.glb）会落到 primary + inferred=True，UI 上照实标「推定」。
    _src_rel = repo_rel(a.glb or a.obj or a.blend)
    _ms = None
    _face_order_hashes = {}
    if arm is not None:
        from core.mesh_scope import build_mesh_scope, MODE_ALL_BOUND
        from core.pose_targets import tri_order_digest
        _ms = build_mesh_scope(bpy.data.objects, arm=arm, mode=MODE_ALL_BOUND)
        _tri_map = fetch_tris(meshes, bpy.context.evaluated_depsgraph_get())
        _face_order_hashes = {n: tri_order_digest(_tri_map[n]) for n in names if n in _tri_map}
    _idx = OS.status_index(OS.asset_from_outpath(a.out))
    _outfit, _inferred = OS.stamp_source(_idx, _src_rel, explicit=a.outfit or None)
    report = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": _src_rel,
        "glb": repo_rel(a.glb or a.obj or a.blend),
        "outfit": _outfit,
        "outfit_inferred": _inferred,
        # 读数指纹（2026-12-02 普查 top3③）：源件变过（重导）→ 消费端按 sha 失配判旧；
        # rev 侧按「缺 rev=unpinned」标注不阻塞（存量 19 份不重算——108MB 点云+Blender 真机，料可重跑）。
        "src_sha256": sha256_of(a.glb or a.obj or a.blend, short=16),
        "defect_rev": DEFECT_TOOL_REV,
        "mode": mode,        "probe_ref": repo_rel(a.probe) if a.probe else "",
        "probe_poses": probe_stats, "poses_selected": len(sel), "skips": n_skip,
        "space": "gltf_yup_world",
        "mesh_scope_source_hash": (_ms.source_hash if _ms is not None else ""),
        "mesh_source_hashes": (dict(sorted(_ms.mesh_source_hashes.items())) if _ms is not None else {}),
        "mesh_face_order_hashes": _face_order_hashes,
        "armature": arm.name if arm else "",
        "height_m": round(height, 4),
        "gate_mm": round(gate, 2),
        "n_verts": nv, "n_edges": ne, "n_tris": int(len(tris_flat)),
        "meshes": [{"name": n, "offset": voff[n], "count": len(rest[n][0])} for n in names],
        "positions": pos.round(4).tolist(),
        "triangles": tris_flat.reshape(-1).tolist(),
        "edges": edges_g.tolist(),
        "severity": sev.round(1).tolist(),
        "seam_pairs_total": int(len(pi)),
        # R24 收口：接缝全量真值聚合（seam_slip 的 in_over 口径，seam_slip.py:248）。
        # 每姿态 rec 已带 seam_over（该姿态超线对数）；这里给「全姿态合计」供概览卡成对读。
        "seam_over_total": int(sum(r.get("seam_over", 0) for r in poses_out)),
        "seam_worst_mm": round(max([r.get("seam", [[]])[0][2] for r in poses_out
                                     if r.get("seam")] or [0.0], default=0.0), 1),
        # 截断规则要随读数一起走：viewer 表头披露「每姿态前 N 条」时读这里，别硬编码
        # （docs/166：样本条数被当成超线总数读过——最大值可信、条数不可信，口径必须自证）。
        "top_edges": int(a.top_edges), "top_seam": int(a.top_seam),
        "component_count": int(n_comp),
        "components": comp_id.tolist(),
        "uvs": uvs if n_uv else [],
        "textures": textures,
        "poses": poses_out,
    }
    write_json(a.out, report)
    kb = os.path.getsize(a.out) // 1024
    print(f"DEFECT_EXPORT poses={len(poses_out)}/{len(sel)} skips={n_skip} verts={nv} edges={ne} "
          f"sev_max={sev.max():.1f}mm → {a.out} ({kb} KB)")
    if sel and not poses_out:
        print("  ⚠ 姿态清单非空却一条没跑成：探针骨架与本件骨名对不上（读数为空≠无超线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
