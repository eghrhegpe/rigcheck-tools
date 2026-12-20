"""uv_peek.py — S5 侧进门检查（对应 obj_peek 的精神, 2026-11-28）.

用法: python _rigcheck/uv_peek.py x.obj
看这些数: vt 数 / UV 覆盖率 / 重叠面积比 / 退化 vt / MTL+贴图完整性 / UV 岛数.
纯 Python 无依赖, OBJ 文本解析 (与 obj_peek 同口径)。

岛数报两个口径（2026-12-02 加，焊接感知）：
- `uv_islands`        = 原始索引口径（导出件原样，同坐标重复顶点会切碎岛）
- `uv_islands_welded` = 0.1mm 虚拟焊接口径（只合并顶点，不要求先改文件）
判闸门用焊后口径；两口径差得多且 dup_vert_pct 高才叫「未焊件岛数虚高」。
壳数(焊后 3D 连通块)与岛数不是同一个数：一壳多岛是 UV 缝的正常结果。

判读口径 (对照 obj_peek「不为 0 = 没焊」):
- vt=0 或全 0        → 零 UV, 不能进贴图阶段 (芦花 v4 实测: 零 UV 直接烘不了)
- coverage < 0.5     → UV 排布浪费 (texel density 低), 贴图会糊
- overlap > 0.05     → 有大面积重叠岛, 烘焙/图集会串色 (对称件重叠可接受, 写进说明)
- degenerate > 0     → 塌缩 vt, 采样会出细条纹
- missing textures   → mtllib 指向的贴图文件不存在 (芦花 v4: mtl 一个都没有)
"""

import sys, os, math, json
from collections import defaultdict

import rigcheck_util  # noqa: E402  （load_obj_faces 焊接映射唯一实现，R16-F6；sha256_of 源件指纹）
from core.mesh_topo import list_union_find, union_find  # noqa: E402
from proc_io import write_json  # noqa: E402

# 判据版本（docs/720 freshness 口径，与 part_peek.TOOL_REV 同型单源）：
# 改判据/加字段时 +1，variant_select 靠它判「读数口径是不是现行的」——
# 2026-12-02 教训：ae1cd85 加焊接感知前落盘的旧读数因 variant_scan 的 mtime 门控永不重算，
# （注：ae1cd85 属 2026-12-03 压缩前的工具仓历史，已不可解析；
#   焊接感知这一改动现以 uv_peek 的 weld_shells/dup_vert_pct 实现与本注释为准。）
# 与新口径读数混在 reports/uv/ 里消费端分辨不了（评审 B4-#1/#2）。
# rev3（2026-12-02）：加 uv_islands_welded（虚拟焊接口径），island_inflated 不再用
# islands/weld_shells>=10 判未焊（已焊件 278 岛/26 壳=10.7 被误报「未焊件…重合顶点 0.0%」），
# 贴图识别补 map_Ns/map_refl/map_d（Blender 重导出 MTL 用这两个键，曾少计 2 张 ⇒ textures_found=2）。
# rev4（2026-12-03）：负索引归一修到 weld_shell_count（原先壳数恒 0），岛标签抽
# uv_island_labels 单源（uv_island_stats 收编）；读数口径变更 → 旧读数按 revision 重算。
# rev5（2026-12-17）：UV 岛计数契约修复——改为「共享网格边 + 两端 UV 坐标连续」判连通；
# 仅顶点接触、不同壳 UV 坐标重合、仅坐标相同的独立图块不再被并成一个岛。
UV_TOOL_REV = 5

# 换义的版本（不是修 bug）：跨过它的旧读数与现在的不可比，别只标"旧"。
# r3 把岛数换成焊后口径（uv_islands_welded），原始岛数会因同坐标重复顶点虚高。
UV_SEMANTIC_REVS = {
    3: "岛数改用焊后口径（uv_islands_welded），原始岛数不可与焊后并排",
    5: "UV 岛改为共享网格边+UV 端点连续口径（仅顶点接触/坐标重合不再并岛）",
}


def uv_semantic_gap(old_rev: int) -> list:
    """(old_rev, 现役] 之间发生过的换义，按版本升序。"""
    return [f"r{r} {UV_SEMANTIC_REVS[r]}" for r in sorted(UV_SEMANTIC_REVS)
            if old_rev < r <= UV_TOOL_REV]


def _uv_face_loops(faces_v, faces_vt, vt, n_v, weld_remap=None):
    """归一化逐面角点：返回与 faces_v 同序的 [(weld_v, (u4, v4)), ...] 或 None。"""
    n_vt = len(vt)

    def norm(idx, n):
        return idx - 1 if idx > 0 else n + idx

    out = []
    for fv, ft in zip(faces_v, faces_vt):
        if len(ft) < 3 or any(t is None for t in ft):
            out.append(None)
            continue
        loops = []
        ok = True
        for vi, ti in zip(fv, ft):
            v0 = norm(vi, n_v)
            if weld_remap:
                v0 = weld_remap.get(v0 + 1, v0 + 1) - 1
            t0 = norm(ti, n_vt)
            if not (0 <= t0 < n_vt):
                ok = False
                break
            u, v = vt[t0]
            if not (math.isfinite(u) and math.isfinite(v)):
                ok = False
                break
            loops.append((v0, (round(u, 4), round(v, 4))))
        out.append(loops if ok else None)
    return out


def uv_topo_face_labels(faces_v, faces_vt, vt, n_v, weld_remap=None):
    """拓扑 UV 岛逐面根标签：共享网格边且两端 UV 坐标连续才算同岛。

    这是 UV 岛计数的唯一拓扑口径（rev5）：
    - 只共享一个顶点、但无共享网格边的面，不并岛（仅顶点接触）；
    - 不同独立壳即使 UV 坐标完全重合，也不并岛（不按坐标全局并查集）；
    - 非流形共享边按 UV 端点坐标区分：UV 不同即分属不同岛。
    返回 (face_root, count)；无效面（缺 vt/角数<3）为 None。
    """
    loops = _uv_face_loops(faces_v, faces_vt, vt, n_v, weld_remap)
    nf = len(loops)
    find, union = list_union_find(nf)
    edge_owner = {}
    for fi, lp in enumerate(loops):
        if not lp:
            continue
        n = len(lp)
        for k in range(n):
            a, b = lp[k], lp[(k + 1) % n]
            (va, ca), (vb, cb) = a, b
            if va == vb:
                continue
            if va < vb:
                key = (va, vb, ca, cb)
            else:
                key = (vb, va, cb, ca)
            if key in edge_owner:
                union(fi, edge_owner[key])
            else:
                edge_owner[key] = fi
    roots = [find(fi) if loops[fi] else None for fi in range(nf)]
    count = len({r for r in roots if r is not None})
    return roots, count


def uv_topo_island_labels(faces_v, faces_vt, vt, n_v, weld_remap=None):
    """拓扑 UV 岛角标签（返回与旧 uv_island_labels 同形的 face_corners, count）。"""
    roots, count = uv_topo_face_labels(faces_v, faces_vt, vt, n_v, weld_remap)
    corners = []
    for fi, lp in enumerate(_uv_face_loops(faces_v, faces_vt, vt, n_v, weld_remap)):
        corners.append([roots[fi]] * len(lp) if lp else None)
    return corners, count


def uv_island_labels(faces_v, faces_vt, vt, n_v, weld_remap=None):
    """UV 岛角标签（公共唯一实现；rev5 起按共享网格边 + UV 端点连续）。"""
    return uv_topo_island_labels(faces_v, faces_vt, vt, n_v, weld_remap)


def uv_island_count(faces_v, faces_vt, vt, n_v, weld_remap=None):
    """UV 岛数（薄包装；口径与签名说明见 uv_island_labels 单源实现）。"""
    return uv_island_labels(faces_v, faces_vt, vt, n_v, weld_remap)[1]


def overlap_component_count(faces_v, faces_vt, vt, n_v, weld_remap=None, grid=64):
    """UV 空间重叠连通区域数（近似：同栅格内不同 UV 岛的三角被并查集连起来）。

    返回重叠连通区域数量（0 表示未发现不同岛之间的 UV 重叠）。
    只统计不同拓扑岛的互相重叠；同一岛内相邻面共边不算重叠。
    """
    roots, _n = uv_topo_face_labels(faces_v, faces_vt, vt, n_v, weld_remap)
    nf = len(faces_v)
    loops = _uv_face_loops(faces_v, faces_vt, vt, n_v, weld_remap)
    if grid <= 0:
        return 0
    cell_faces = {}
    for fi, lp in enumerate(loops):
        if not lp or roots[fi] is None:
            continue
        uv = [c for _v, c in lp]
        # fan triangulation (quads/ngons)
        for k in range(1, len(uv) - 1):
            tri = [uv[0], uv[k], uv[k + 1]]
            minx = min(p[0] for p in tri); maxx = max(p[0] for p in tri)
            miny = min(p[1] for p in tri); maxy = max(p[1] for p in tri)
            x0 = max(0, int(math.floor(minx * grid)))
            x1 = min(grid - 1, int(math.floor(maxx * grid)))
            y0 = max(0, int(math.floor(miny * grid)))
            y1 = min(grid - 1, int(math.floor(maxy * grid)))
            if x1 < x0 or y1 < y0:
                continue
            a, b, c = tri
            for gx in range(x0, x1 + 1):
                px = (gx + 0.5) / grid
                for gy in range(y0, y1 + 1):
                    py = (gy + 0.5) / grid
                    d = ((b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1]))
                    if abs(d) < 1e-14:
                        continue
                    w1 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (py - c[1])) / d
                    w2 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (py - c[1])) / d
                    w3 = 1.0 - w1 - w2
                    if w1 < -1e-9 or w2 < -1e-9 or w3 < -1e-9:
                        continue
                    key = (gx, gy)
                    lst = cell_faces.get(key)
                    if lst is None:
                        cell_faces[key] = [fi]
                    else:
                        if fi not in lst:
                            lst.append(fi)
    # union faces sharing a raster cell with a different UV island root
    find, union = union_find(nf)
    involved = set()
    for lst in cell_faces.values():
        if len(lst) < 2:
            continue
        for i in range(len(lst)):
            fi = lst[i]
            for j in range(i + 1, len(lst)):
                fj = lst[j]
                if roots[fi] == roots[fj]:
                    continue
                involved.add(fi); involved.add(fj)
                union(fi, fj)
    return len({find(f) for f in involved})


def weld_shell_count(faces_v, remap):
    """焊后 3D 连通壳数：0.1mm 重映射 + 按共享顶点并查集（721 壳/岛对照口径）。

    与 uv_island_count 的 UV 岛数对照：
    - 壳数与岛数同量级     → 干净拆件（一壳一岛或一壳少数岛）
    - 岛数 >> 壳数          → 先分清两种成因：①未焊件同坐标碎片（dup_vert_pct 高）；
                              ②已焊件的 UV 缝/多材质分割（**正常**，v1su 焊后 278 岛/26 壳）。
                              rev2 曾把②也判成「未焊件」，实测误报。
    - 壳数仍大且脸区碎     → 生成端碎壳脸（v3 未焊索引壳 1,568 → 焊后 42 壳；
                              碎壳脸按**焊后壳数**判，别拿未焊数当 3D 真相）。
    """
    n_v = len(remap)

    def norm1(vi):
        # R38-F45：负索引是 OBJ 相对索引（-1=末顶点），remap 的键全是 1-based 正数；
        # 原样 get() 全 miss → 用到的顶点集为空 → 壳数恒 0。先归一再查。
        return vi if vi > 0 else n_v + vi + 1

    find, union = union_find(n_v + 1)

    for idx in faces_v:
        ni = [norm1(v) for v in idx]
        base = remap.get(ni[0], ni[0])
        for vi in ni[1:]:
            union(base, remap.get(vi, vi))
    used = {remap.get(norm1(v), norm1(v)) for f in faces_v for v in f
            if 0 < norm1(v) <= n_v}
    return len({find(v) for v in used}) if used else 0


def parse_uv(path):
    """OBJ 文本直读 UV 拓扑（147 B5：flowcheck 的 Blender 数岛包装改吃本实现）。

    返回 (faces_v, faces_vt, vt, v_count, mtllib, used_tex)。
    """
    mtl_files, used_tex = [], []
    vt = []
    v_count = 0
    faces_v, faces_vt = [], []
    mtllib = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            if p[0] == "vt":
                vt.append((float(p[1]), float(p[2])))
            elif p[0] == "v":
                v_count += 1
            elif p[0] == "f":
                corners = [c.split("/") for c in p[1:]]
                faces_v.append([int(c[0]) for c in corners])
                faces_vt.append([int(c[1]) if len(c) > 1 and c[1] else None for c in corners])
            elif p[0] == "mtllib":
                mtllib = p[1]
            elif p[0] == "usemtl":
                pass
            elif p[0] == "map_Kd" and len(p) > 1:
                used_tex.append(" ".join(p[1:]))
    return faces_v, faces_vt, vt, v_count, mtllib, used_tex


def _uv_tri_area(a, b, c):
    return abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2


def _scan_uv_overlap(faces_v, faces_vt, vt, n_vt):
    """UV 空间三角面积 + 64x64 覆盖栅格的重叠比例近似。"""
    overlap_cells = defaultdict(int)
    n_tri = 0
    for fv, ft in zip(faces_v, faces_vt):
        if len(ft) < 3 or any(t is None for t in ft):
            continue
        # R38-F45：负 vt 索引是相对索引（-1=末 vt），直接 ft[i]-1 会取错/越界。
        ia, ib, ic = (t - 1 if t > 0 else n_vt + t for t in ft[:3])
        if not (0 <= ia < n_vt and 0 <= ib < n_vt and 0 <= ic < n_vt):
            continue
        a, b, c = vt[ia], vt[ib], vt[ic]
        ar = _uv_tri_area(a, b, c)
        if ar <= 0:
            continue
        n_tri += 1
        # 重心采样 21 点标记覆盖栅格 (64x64), 细长三角不虚报
        for i in range(6):
            wi = i / 5
            for j in range(6 - i):
                wj = j / 5
                wk = 1 - wi - wj
                u = a[0] * wk + b[0] * wi + c[0] * wj
                v = a[1] * wk + b[1] * wi + c[1] * wj
                overlap_cells[(int(u * 64), int(v * 64))] += 1
    overlapped_cells = sum(1 for c in overlap_cells.values() if c > 1)
    return n_tri, overlapped_cells / max(len(overlap_cells), 1)


def _scan_uv_textures(path, mtllib, used_tex):
    tex_missing = []
    tex_found = 0
    seen = set()
    if mtllib:
        base = os.path.dirname(os.path.abspath(path))
        mtl_path = os.path.join(base, mtllib)
        if not os.path.exists(mtl_path):
            tex_missing.append("mtl 文件不存在: " + mtllib)
        else:
            mtl_dir = os.path.dirname(mtl_path)
            with open(mtl_path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = line.split()
                    # Blender 重导出把 roughness/metallic 写成 map_Ns/map_refl（旧清单漏认，
                    # 实测 4K PBR 四件套被数成 textures_found=2）；map_d 是透明度。
                    if p and p[0] in ("map_Kd", "map_Ks", "map_Bump", "map_Ke", "map_Pr",
                                      "map_Pm", "map_Ns", "map_refl", "map_d") and len(p) > 1:
                        # 文件名 = 末 token；MTL 选项参数（-bm 强度 / -s 缩放…）在中间，
                        # 旧写法 join(p[1:]) 会把参数拼进文件名 → 假报「贴图缺失」（4Kpbr 件复现）
                        tex = p[-1]
                        if tex in seen:
                            continue
                        seen.add(tex)
                        if os.path.exists(os.path.join(mtl_dir, tex)):
                            tex_found += 1
                        else:
                            tex_missing.append("贴图缺失: " + tex)
    elif used_tex:
        tex_missing.append("usemtl 存在但 mtllib 未声明")
    return tex_missing, tex_found


def _uv_gate_msg(res):
    islands_welded = res["uv_islands_welded"]
    islands = res["uv_islands"]
    return (f"{islands_welded} 岛（焊后口径，原始 {islands}）"
            if islands_welded != islands else f"{islands_welded} 岛")


def _uv_verdict(res):
    coverage = res["_coverage_raw"]
    overlap_ratio = res["_overlap_ratio_raw"]
    islands_welded = res["uv_islands_welded"]
    islands = res["uv_islands"]
    gate_msg = _uv_gate_msg(res)
    if res["vt"] == 0 or coverage == 0:
        return "零/退化 UV → 禁止进 S5"
    if res["tex_missing"]:
        return "UV 在, 贴图链断 → 先补 mtl/贴图"
    if res["weld_hint"]:
        return (f"未焊件：原始 {islands} 岛含同坐标重复顶点碎片，{gate_msg}"
                f"（重合顶点 {res['dup_vert_pct']}%）→ 岛数闸门按焊后口径判"
                + (f"；仍 >{rigcheck_util.UV_ISLAND_GATE} → 禁采样型取色/岛选拆件"
                   if islands_welded > rigcheck_util.UV_ISLAND_GATE
                   else f"；≤{rigcheck_util.UV_ISLAND_GATE} 可进"))
    if res["per_face_uv"]:
        return (f"逐面 UV：{gate_msg} / {res['uv_tri']} 面 ≈ 每面一岛 → 重展 UV，禁采样取色"
                "（多材质分块也可能如此，先看材质数再定）")
    if islands_welded > rigcheck_util.UV_ISLAND_GATE:
        return (f"岛数 {gate_msg} >{rigcheck_util.UV_ISLAND_GATE} → 禁采样型取色/岛选拆件"
                + ("；生成端直出贴图不受限（overlap≈1 对称镜像叠放属常态）"
                   if overlap_ratio > 0.5 else "；生成端直出贴图不受限"))
    if overlap_ratio > 0.5:
        return ("UV 大面积重叠 → 图集烘焙会串色; 走顶点色/烘焙通道前先重排 UV "
                "(芳乃走顶点色正是这个原因)")
    return "PASS (S5 可进)"


def _build_uv_result(path, uvdata):
    faces_v, faces_vt, vt, v_count, mtllib, used_tex = uvdata
    n_vt = len(vt)
    degenerate = sum(1 for u, v in vt if not (math.isfinite(u) and math.isfinite(v))) \
        + sum(1 for i, (u, v) in enumerate(vt) if i and (u, v) == vt[i - 1])
    lo_u = min(u for u, v in vt); hi_u = max(u for u, v in vt)
    lo_v = min(v for u, v in vt); hi_v = max(v for u, v in vt)
    coverage = (hi_u - lo_u) * (hi_v - lo_v)
    n_tri, overlap_ratio = _scan_uv_overlap(faces_v, faces_vt, vt, n_vt)
    islands = uv_island_count(faces_v, faces_vt, vt, v_count)
    # 721 壳/岛对照 + 焊接感知：岛数可能被「同坐标重复顶点碎片」虚高（v1su 实测 1,408 岛 → 焊后 278）。
    nv3, _, faces3d, remap, weld_nv = rigcheck_util.load_obj_faces(path)
    weld_shells = weld_shell_count(faces3d, remap)
    islands_welded = uv_island_count(faces_v, faces_vt, vt, v_count, weld_remap=remap)
    # rev5 UV 岛计数契约：四类计数分开落盘，最终产物以 packed OBJ 拓扑口径为准。
    raw_topo = uv_island_count(faces_v, faces_vt, vt, v_count)
    welded_topo = uv_island_count(faces_v, faces_vt, vt, v_count, weld_remap=remap)
    overlap_components = overlap_component_count(faces_v, faces_vt, vt, v_count, weld_remap=remap)
    dup_verts = nv3 - weld_nv
    dup_vert_pct = round(100.0 * dup_verts / max(1, nv3), 1)
    island_inflated = dup_vert_pct >= 20.0 and islands_welded < islands
    per_face_uv = n_tri > 0 and (islands_welded / n_tri) >= 0.5
    tex_missing, tex_found = _scan_uv_textures(path, mtllib, used_tex)
    res = {
        "file": os.path.basename(path), "vt": n_vt,
        # 源件指纹 + 判据版本（docs/720 freshness 口径）：没有它们，判据升级后旧读数
        # 因 mtime 门控永不重算、且与 GLB 读数（无 weld 概念）缺键难辨——评审 B4-#1。
        "src_sha": rigcheck_util.sha256_of(path, short=16),
        "tool_rev": UV_TOOL_REV,
        "faces": len(faces_v), "uv_tri": n_tri,
        # 147 B5: bbox 面积改名 uv_bbox_area；旧键 uv_coverage 留一版兼容（读侧过渡）
        "uv_bbox_area": round(coverage, 4), "uv_coverage": round(coverage, 4),
        "uv_overlap": round(overlap_ratio, 4),
        "degenerate_vt": degenerate, "uv_islands": islands,
        "uv_islands_welded": islands_welded,
        "chart_count": None,
        "uv_topo_island_count": welded_topo,
        "uv_topo_island_count_raw": raw_topo,
        "packed_island_count": welded_topo,
        "overlap_component_count": overlap_components,
        "island_contract_rev": 1,
        "per_face_uv": per_face_uv,
        "weld_shells": weld_shells, "dup_vert_pct": dup_vert_pct,
        "weld_hint": island_inflated,
        "mtllib": mtllib, "textures_found": tex_found, "tex_missing": tex_missing,
        "verdict": "",
        "_coverage_raw": coverage, "_overlap_ratio_raw": overlap_ratio,
    }
    res["verdict"] = _uv_verdict(res)
    return res


def _print_uv_result(path, res):
    coverage = res["_coverage_raw"]
    overlap_ratio = res["_overlap_ratio_raw"]
    print("uv_peek:", os.path.basename(path))
    print(f"  vt={res['vt']} (faces={res['faces']}, uv-tri={res['uv_tri']})")
    print(f"  uv_bbox_area={coverage:.3f}   UV 图集占了多大画布；<0.5 = 一半画布浪费了")
    print(f"  uv_overlap={overlap_ratio:.3f}   UV 三角互相叠放程度；>0.05 = 叠着贴图会串色（对称件镜像叠放属正常）")
    print(f"  degenerate_vt={res['degenerate_vt']}   塌缩成一点的 UV 坐标数；>0 = 贴图上会出现细条纹")
    print(f"  uv_islands={res['uv_islands']}   UV 岛数；>{rigcheck_util.UV_ISLAND_GATE} = 岛太碎，不能按岛取色、不能按岛拆件")
    print(f"  uv_islands_welded={res['uv_islands_welded']}   把重合顶点焊起来后的岛数（判闸门用这个，防碎片虚高）")
    print(f"  uv_topo_island_count={res['uv_topo_island_count']}  packed_island_count={res['packed_island_count']}  overlap_component_count={res['overlap_component_count']}  chart_count=None")
    print(f"  weld_shells={res['weld_shells']}  dup_vert={res['dup_vert_pct']}%   "
          f"(壳 = 3D 上连在一起的整块；壳少岛多 = 只是 UV 缝多，正常)")
    print(f"  mtllib={res['mtllib']}  textures_found={res['textures_found']}")
    for m in res["tex_missing"]:
        print("  !! " + m)
    print(f"  判读: {res['verdict']}")


def _public_uv_result(res):
    return {k: v for k, v in res.items() if not str(k).startswith("_")}


def _emit_zero_uv(path, json_out):
    print("uv_peek:", os.path.basename(path))
    print("  vt=0  → 零 UV, 不能进贴图阶段")
    # 白模的正常形态也要落 JSON（viewer F2 要读「vt=0 = 白模 ✓」中性判定，不是缺数）
    if json_out:
        # 指纹键不能只在「有 UV」那条分支写：零 UV 件也带源码，缺了就会被
        # toollint/readout-fp 判成「旧读数」（2026-12-07 小春甜品店服 8 件实测）。
        _write_json(json_out, {"file": os.path.basename(path), "vt": 0,
                               "src_sha": rigcheck_util.sha256_of(path, short=16),
                               "tool_rev": UV_TOOL_REV,
                               "verdict": "零 UV → 当前件无 UV 可采样 (白模正常形态; 单网格走 G2 网页 UV 网页展 UV, 拆分件直接 G2 网页贴图)"})


def main(path, json_out=None):
    uvdata = parse_uv(path)
    if len(uvdata[2]) == 0:
        _emit_zero_uv(path, json_out)
        return
    res = _build_uv_result(path, uvdata)
    _print_uv_result(path, res)
    # 142/E1c：--json 落盘（字段名=本脚本变量名，viewer 只读此 JSON 不现算；stdout 口径不动）
    if json_out:
        _write_json(json_out, _public_uv_result(res))


def _write_json(out, rep):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    write_json(out, rep, indent=1)
    print("json → " + out)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    args = [a for a in sys.argv[1:]]
    jout = None
    if "--json" in args:
        j = args.index("--json")
        if j + 1 >= len(args):
            print("--json 需要输出路径"); sys.exit(2)
        jout = args[j + 1]
        args = args[:j] + args[j + 2:]
    if not args:
        print(__doc__)
        sys.exit(2)
    main(args[0], json_out=jout)
