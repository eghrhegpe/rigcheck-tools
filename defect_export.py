"""defect_export.py — 把探针读数变成「哪里有问题」：最坏姿态重跑 → 超线边/接缝点坐标导出

    # 形变模式（GLB 交付件，超线边 + 接缝 + 顶点热力）
    blender -b --python _rigcheck/defect_export.py -- --glb x.glb --probe probe.json --out defect.json
    # 结构模式（.blend / OBJ：真拓扑线框 + 连通块着色，无姿态——glTF 不装四边面，
    # 四边布线只能在 blend/obj 源上看；.blend 的形变不量（约束挡摆位是已知墙），数字永远走 GLB 路径）
    blender -b --python _rigcheck/defect_export.py -- --blend x.blend --out defect.json
    blender -b --python _rigcheck/defect_export.py -- --obj x.obj --out defect.json
    形变模式可选：--top-poses 10 --top-edges 400 --top-seam 200 --named 3 --bones a,b（无 probe 报告时手动点名）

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
import argparse
import json
import base64
import os
import sys
from datetime import datetime

import bpy
import numpy as np
from mathutils import Euler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from probe_deform import clear_pose, edge_lengths, evaluate_positions, mesh_children  # noqa: E402
from riglib import neutralize_double_deform  # noqa: E402
import seam_slip as SS  # noqa: E402


def argv_after_ddash():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def fetch_tris(meshes, dg):
    """每网格的三角索引（evaluated，全局序）。无三角（纯线框件）返回空。"""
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
    """顶点连通块 id（并查集）。碎块诊断：生成 OBJ 未焊时这个数就是 obj_peek 的连通块数。"""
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
    ap.add_argument("--glb", default="", help="形变模式源：GLB 交付件（探针姿态重跑 + 接缝 + 热力）")
    ap.add_argument("--obj", default="", help="结构模式源：OBJ（真拓扑线框 + 连通块，无姿态）")
    ap.add_argument("--blend", default="", help="结构模式源：.blend（同 obj，读工程四边拓扑）")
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
    a = ap.parse_args(argv_after_ddash())

    if sum(bool(x) for x in (a.glb, a.obj, a.blend)) != 1:
        print("source 三选一：--glb（形变模式）/ --obj 或 --blend（结构模式）")
        return 2
    pi = pj = np.empty(0, dtype=np.int64)
    mode = "deform"
    if a.glb:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=os.path.abspath(a.glb))
        arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and mesh_children(o)]
        if not arms:
            print("NO_ARMATURE_WITH_MESH")
            return 2
        arm = arms[0]
        meshes = mesh_children(arm)
        neutralize_double_deform(meshes)
    else:
        if a.blend:
            bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
            src = a.blend
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.wm.obj_import(filepath=os.path.abspath(a.obj))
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
    rest = evaluate_positions(meshes, dg)
    rest_len = {k: edge_lengths(v[0], v[1]) for k, v in rest.items()}
    lo = np.array([1e9] * 3)
    hi = np.array([-1e9] * 3)
    for w, _e, _m in rest.values():
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    height = float(hi[2] - lo[2])
    gate = max(1.0, height * 1000 * 0.9 / 100)
    print(f"ASSET {arm.name if arm else '(structure)'} height={height:.3f}m gate={gate:.2f}mm meshes={len(meshes)}")

    # —— 全局顶点/边索引空间（按网格顺序拼接，与 seam_slip 的全局序同构）——
    names = list(rest.keys())
    voff, eoff = {}, {}
    nv = ne = 0
    for n in names:
        w, ev, _m = rest[n]
        voff[n] = nv
        nv += len(w)
        eoff[n] = ne
        ne += len(ev)
    owner = np.empty(nv, dtype=np.int64)
    pos = np.empty((nv, 3))
    edges_g = np.empty((ne, 2), dtype=np.int64)
    for k, n in enumerate(names):
        w, ev, _m = rest[n]
        owner[voff[n]:voff[n] + len(w)] = k
        # blender Z-up world → glTF Y-up world：(x, y, z) → (x, z, -y)
        pos[voff[n]:voff[n] + len(w)] = w[:, [0, 2, 1]] * [1.0, 1.0, -1.0]
        edges_g[eoff[n]:eoff[n] + len(ev)] = ev + voff[n]
    tris = fetch_tris(meshes, dg)
    tris_g = [t + voff[n] for n, t in ((n, tris.get(n)) for n in names) if t is not None]
    tris_flat = np.concatenate(tris_g) if tris_g else np.empty((0, 3), dtype=np.int64)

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
        pi, pj, _dom2 = SS.build_pairs(meshes, parts, 0.006, lambda m: print(f"  {m}"))
        print(f"SEAM_PAIRS {len(pi)}")

    # —— 姿态清单：优先抄 probe 报告的最坏条目（结构模式无姿态）——
    sel = []
    if mode == "deform":
        if a.probe and os.path.exists(a.probe):
            rep = json.load(open(a.probe, encoding="utf-8"))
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
            print(f"POSES_FROM_PROBE single={len(singles)} named={len(named)} ({a.probe})")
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
        seen, uniq = set(), []
        for s in sel:
            key = (tuple(s["bones"]), s["axis"], s["deg"])
            if key not in seen:
                seen.add(key)
                uniq.append(s)
        sel = uniq

    sev = np.zeros(nv)  # 顶点级严重度：导出姿态里的最大边长增量
    poses_out = []
    for item in sel:
        clear_pose(arm)
        ok = True
        for bn in item["bones"]:
            pb = arm.pose.bones.get(bn)
            if pb is None:
                ok = False
                break
            e = [0.0, 0.0, 0.0]
            e["XYZ".index(item["axis"])] = np.deg2rad(item["deg"])
            pb.rotation_euler = Euler(e, "XYZ")
        if not ok:
            print(f"  SKIP {item.get('bone') or item.get('pose')}（骨不存在）")
            continue
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        posed = evaluate_positions(meshes, dg)

        edge_recs, pose_max, over_total = [], 0.0, 0
        for n in names:
            w, ev, _m = posed[n]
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

        seam_recs = []
        if len(pi):
            delta = np.zeros((nv, 3))
            for n in names:
                w = posed[n][0]
                delta[voff[n]:voff[n] + len(w)] = w - rest[n][0]
            slip = np.linalg.norm(delta[pi] - delta[pj], axis=1) * 1000.0
            top = np.argsort(-slip)[:a.top_seam]
            same = owner[pi[top]] == owner[pj[top]]
            for k, i in enumerate(top):
                ia, ib = int(pi[i]), int(pj[i])
                seam_recs.append([ia, ib, round(float(slip[i]), 1), bool(same[k]),
                                  str(dom[ia]), str(dom[ib])])

        rec = {k: item[k] for k in ("bone", "pose", "bones", "axis", "deg", "src") if k in item}
        rec.update({"max_mm": round(pose_max, 2), "over": over_total,
                    "edges": edge_recs, "seam": seam_recs})
        # 变形位置快照：与 rest 同一套顶点序 + 同一 glTF Y-up 转换（(x,y,z)→(x,z,-y)），
        # 仅位置数组不同 → viewer 换 position 属性即画，不重新定朝向、无顶点序错位风险。
        if a.posed_poses:
            pp = np.empty((nv, 3))
            for n in names:
                w = posed[n][0]
                pp[voff[n]:voff[n] + len(w)] = w[:, [0, 2, 1]] * [1.0, 1.0, -1.0]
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
        clear_pose(arm)
    comp_id, n_comp = components(nv, edges_g)
    print(f"COMPONENTS {n_comp}")

    # UV 收集 (每顶点取首个 loop 的 uv; GLB 角点已拆分故基本一一对应) + 贴图 base64
    uvs = [0.0] * (nv * 2)
    seen_uv = [False] * nv
    n_uv = 0
    for m in meshes:
        me = m.data
        if not me.uv_layers or m.name not in voff:
            continue
        off = voff[m.name]
        uvl = me.uv_layers[0]
        for poly in me.polygons:
            for li in poly.loop_indices:
                vi = off + me.loops[li].vertex_index
                if not seen_uv[vi]:
                    u = uvl.data[li].uv
                    uvs[2 * vi] = round(float(u[0]), 4)
                    uvs[2 * vi + 1] = round(float(u[1]), 4)
                    seen_uv[vi] = True
                    n_uv += 1
    print(f"UV {n_uv}/{nv}")
    textures = []
    for im in bpy.data.images:
        if im.size[0] == 0 or im.users == 0:
            continue
        try:
            fp = bpy.path.abspath(im.filepath_raw) if im.filepath_raw else None
            if fp and os.path.exists(fp) and os.path.getsize(fp) < 8 * 2**20:
                b64 = base64.b64encode(open(fp, "rb").read()).decode()
                textures.append({"name": im.name, "w": im.size[0], "h": im.size[1], "b64": b64})
            elif im.packed_file and len(im.packed_file.data) < 8 * 2**20:
                b64 = base64.b64encode(im.packed_file.data).decode()
                textures.append({"name": im.name, "w": im.size[0], "h": im.size[1], "b64": b64})
            else:
                textures.append({"name": im.name, "w": im.size[0], "h": im.size[1], "b64": ""})
        except Exception as e:
            print(f"  tex skip {im.name}: {e}")
    print(f"TEXTURES {len(textures)}")

    report = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": os.path.abspath(a.glb or a.obj or a.blend),
        "glb": os.path.abspath(a.glb or a.obj or a.blend),
        "mode": mode,        "probe_ref": os.path.abspath(a.probe) if a.probe else "",
        "space": "gltf_yup_world",
        "armature": arm.name if arm else "",
        "height_m": round(height, 4),
        "gate_mm": round(gate, 2),
        "n_verts": nv, "n_edges": ne, "n_tris": int(len(tris_flat)),
        "meshes": [{"name": n, "offset": voff[n], "count": len(rest[n][0])} for n in names],
        "positions": pos.round(4).tolist(),
        "triangles": tris_flat.tolist(),
        "edges": edges_g.tolist(),
        "severity": sev.round(1).tolist(),
        "seam_pairs_total": int(len(pi)),
        "component_count": int(n_comp),
        "components": comp_id.tolist(),
        "uvs": uvs if n_uv else [],
        "textures": textures,
        "poses": poses_out,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, separators=(",", ":"))
    kb = os.path.getsize(a.out) // 1024
    print(f"DEFECT_EXPORT poses={len(poses_out)} verts={nv} edges={ne} "
          f"sev_max={sev.max():.1f}mm → {a.out} ({kb} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
