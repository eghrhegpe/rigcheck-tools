# -*- coding: utf-8 -*-
"""uv_overlap.py — GLB 的 UV 壳重叠读数（UV 判决缺的那一条；2026-12-01 试点，2026-12-10 抽入共享）

抽入说明：原在 rigcheck-binding/…/绑定过程石山/uv_overlap_probe.py，随绑定区清理迁来，
只加了 CLI（--json/--md/--selftest）与台账登记，算法与常量一行未改。

口径：
- 逐 primitive 取 TEXCOORD_0 + 索引，三角形按世界坐标键（同 glb_uv_peek 岛定义）去重成「UV 三角形」；
- 重叠只在**同一材质内**判（prim.material 相同才成候选对）：跨材质 = 不共享同一张贴图，重叠不是病
  （拆件各占满 [0,1]² 的合法布局因此不再误报；2026-12-01 修）；
- 退化三角形（UV 面积≈0）不计重叠，单独报数；
- 候选对用同材质 AABB sweep-line 粗筛（不再按中心入 1/64 网格查 ±2 格——大三角会整对漏掉）+ SAT/clip 精判；
- 相交判定先用 2D 分离轴（含边/角接触豁免），再用半平面裁剪算真实重叠面积，
  <1e-6（@4096² 约 17 px²）的邻接微面尘埃不计病；
- 镜像壳统计：三角形三点 UV（量化后排序）完全相同但世界坐标不同 → 镜像/复制壳；
- 顺带出「空间利用率」对照数：三角形 UV 面积和 / [0,1]²。

用法: python -I uv_overlap_probe.py <x.glb>
输出: 控制台 JSON（试点读数，人工判读后再决定并进 glb_uv_peek）
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os, json
from tools.glb import glbchunk  # noqa: E402  （同目录）
import struct  # noqa: F401
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from uv import uv_geom as _geom  # noqa: E402


def load(path):
    js, binb = glbchunk.load(path)
    return js, binb


def acc_rows(js, binb, i):
    if i is None:
        return None
    rows = glbchunk.read_accessor(js, binb, i)
    if rows is None:
        return None
    return [x for row in rows for x in row]  # 扁平序列，同 glb_uv_peek.acc 口径


def world_mats(js):
    return glbchunk.node_world_matrices(js)


def mat_mul(a, b):
    out = [0.0] * 16
    for c in range(4):
        for r in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + r] * b[c * 4 + k]
            out[c * 4 + r] = s
    return out


def xform(m, p):
    x, y, z = p
    return (m[0]*x+m[4]*y+m[8]*z+m[12],
            m[1]*x+m[5]*y+m[9]*z+m[13],
            m[2]*x+m[6]*y+m[10]*z+m[14])


def collect_tris(js, binb):
    """→ list of (tri_uv6, uvid_keys3, poskey3, mat_idx)。世界位置键量化到 1e-5。"""
    wms = world_mats(js)
    tris = []
    seen_v = {}  # (pos,uv) -> uvid 全局共享，与 island 口径一致
    uvid_of = {}

    def vid(pkey, ukey):
        k = (pkey, ukey)
        v = uvid_of.get(k)
        if v is None:
            v = len(seen_v)
            uvid_of[k] = v
            seen_v[v] = (pkey, ukey)
        return v

    meshes_nodes = {}
    for ni, n in enumerate(js.get("nodes", [])):
        if "mesh" in n:
            meshes_nodes.setdefault(n["mesh"], []).append(ni)

    for mi, mesh in enumerate(js.get("meshes", [])):
        nids = meshes_nodes.get(mi, [])
        for pi, prim in enumerate(mesh.get("primitives", [])):
            attrs = prim.get("attributes", {})
            mk = prim.get("material", -1)  # 缺省 = GLTF 默认材质（同一 UV 空间）
            if "TEXCOORD_0" not in attrs or "POSITION" not in attrs:
                continue
            uv = acc_rows(js, binb, attrs["TEXCOORD_0"])
            pos = acc_rows(js, binb, attrs["POSITION"])
            idx = acc_rows(js, binb, prim.get("indices"))
            if idx is None:
                continue
            # 取该节点（首个使用 mesh 的节点）世界矩阵；多节点复用时逐节点计
            for ni in nids:
                wm = wms.get(ni, [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]) if isinstance(wms, dict) else wms[ni]
                for t in range(0, len(idx), 3):
                    ii = idx[t], idx[t+1], idx[t+2]
                    tv, pk = [], []
                    ok = True
                    for j in ii:
                        u0, v0 = uv[j*2], uv[j*2+1]
                        p = xform(wm, (pos[j*3], pos[j*3+1], pos[j*3+2]))
                        pk.append((round(p[0],5), round(p[1],5), round(p[2],5)))
                        tv.append(u0); tv.append(v0)
                    if not ok:
                        continue
                    vid_keys = [vid(pk[q], (round(tv[q*2],6), round(tv[q*2+1],6))) for q in range(3)]
                    if len(set(vid_keys)) < 3:
                        continue  # 退化索引
                    tris.append((tuple(tv), vid_keys, pk, mk))
    return tris


# 2D 三角有符号双倍面积单源：uv_geom.tri_area2
tri_area2 = _geom.tri_area2


def overlap_area(t1, t2):
    """2D 三角形相交布尔判定（快速预筛）：分离轴 = 两三角形的 6 条边法线。

    R38-F48 病根：原实现 s1 用循环变量 A/B 投影。遍历 t1 的边时 A/B=t1，三条轴有效；
    遍历 t2 的边时 A/B 已变成 t2，s1 与 s2 都投影 t2 自身（逐字相同），后三条轴恒重叠、
    零判别力 —— SAT 实际只用 t1 的 3 条轴，共顶点/共边的邻接对被判重叠（随机 2 万对
    实测 4.90% 假阳，且全部 clip_area == 0）。现固定 s1←t1、s2←t2，6 轴全有效。
    """
    a1 = [t1[0], t1[2], t1[4]]; b1 = [t1[1], t1[3], t1[5]]
    a2 = [t2[0], t2[2], t2[4]]; b2 = [t2[1], t2[3], t2[5]]
    # 分离轴 = 两三角形的 6 条边法线
    for (A, B) in ((a1, b1), (a2, b2)):
        for e in range(3):
            ex = A[(e+1) % 3] - A[e]; ey = B[(e+1) % 3] - B[e]
            nx, ny = ey, -ex
            if nx == 0.0 and ny == 0.0:
                continue
            # 法向归一化：未归一化时投影带边长量纲（L·距离），1e-5 量级小三角的浅重叠
            # 会被 eps=1e-7 静默判成“分离”（与 uv_injectivity._sat_separated 同一病根）。
            ln = (nx * nx + ny * ny) ** 0.5
            nx, ny = nx / ln, ny / ln
            # 投影基准固定为 t1/t2 各自的点集：用循环变量 A/B 时，遍历 t2 的边
            # A 已变成 t2，s1/s2 都投影 t2 自身，后三条轴恒重叠、零判别力（R38-F48）
            s1 = [nx*(a1[i]-A[e]) + ny*(b1[i]-B[e]) for i in range(3)]
            s2 = [nx*(a2[i]-A[e]) + ny*(b2[i]-B[e]) for i in range(3)]
            lo1, hi1 = min(s1), max(s1)
            lo2, hi2 = min(s2), max(s2)
            if lo1 >= hi2 - 1e-7 or lo2 >= hi1 - 1e-7:
                return False  # 分开，或仅边/角接触
    return True


def _line_hit(p, q, a, b):
    """直线 pq 与线段 ab 的交点（den≈0 平行时退化为端点，面积影响可忽略）。"""
    qx, qy = q[0] - p[0], q[1] - p[1]
    bx, by = b[0] - a[0], b[1] - a[1]
    den = qx * by - qy * bx
    if den == 0.0:
        return b
    t = ((a[0] - p[0]) * by - (a[1] - p[1]) * bx) / den
    return (p[0] + t * qx, p[1] + t * qy)


def clip_area(t1, t2):
    """真实重叠面积：t1 被 t2 三条边的半平面逐一裁剪（三角形∩三角形必为凸），鞋带公式收尾。

    坐标先平移到 t2[0] 原点再裁剪与算鞋带：否则绝对 UV 量级（~0.1–1）下相邻共边三角形的
    舍入残差可达 ~1e-17，低于灰区扫描门槛（1e-18）时会凭空多出“重叠对”尘埃。
    """
    ox, oy = t2[0], t2[1]
    poly = [(t1[0] - ox, t1[1] - oy), (t1[2] - ox, t1[3] - oy), (t1[4] - ox, t1[5] - oy)]
    a2 = [(t2[0] - ox, t2[1] - oy), (t2[2] - ox, t2[3] - oy), (t2[4] - ox, t2[5] - oy)]
    for e in range(3):
        p, q, r = a2[e], a2[(e + 1) % 3], a2[(e + 2) % 3]
        side = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        if side == 0.0:
            continue  # t2 退化边，无约束
        newp = []
        n = len(poly)
        for i in range(n):
            a = poly[i]
            b = poly[(i + 1) % n]
            da = (q[0] - p[0]) * (a[1] - p[1]) - (q[1] - p[1]) * (a[0] - p[0])
            db = (q[0] - p[0]) * (b[1] - p[1]) - (q[1] - p[1]) * (b[0] - p[0])
            if da * side >= 0.0:
                newp.append(a)
                if db * side < 0.0:
                    newp.append(_line_hit(p, q, a, b))
            elif db * side >= 0.0:
                newp.append(_line_hit(p, q, a, b))
        poly = newp
        if not poly:
            return 0.0
    s = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        s += x1 * y2 - x2 * y1
    return 0.5 * abs(s)


def clip_prep(t2):
    """预计算 clip_area_pre 所需的 t2 原点平移、三条边向量与半平面符号（同一 t2 被多对裁剪时复用）。

    与 clip_area 内部对 a2 的构造及 side 公式逐运算一致，只把与 t1 无关的部分提到循环外。
    """
    ox, oy = t2[0], t2[1]
    x1, y1 = t2[2] - ox, t2[3] - oy
    x2, y2 = t2[4] - ox, t2[5] - oy
    s0 = x1 * y2 - y1 * x2
    qpx = x2 - x1; qpy = y2 - y1
    s1 = qpx * (-y1) - qpy * (-x1)
    qpx2 = -x2; qpy2 = -y2
    s2 = qpx2 * (y1 - y2) - qpy2 * (x1 - x2)
    return (ox, oy, ((0.0, 0.0, x1, y1, s0),
                     (x1, y1, qpx, qpy, s1),
                     (x2, y2, qpx2, qpy2, s2)))


def clip_area_pre(t1, pre):
    """clip_area 的预计算版本：输入 clip_prep(t2) 的结果，逐值与 clip_area(t1, t2) 相同。"""
    ox, oy = pre[0], pre[1]
    poly = [(t1[0] - ox, t1[1] - oy), (t1[2] - ox, t1[3] - oy), (t1[4] - ox, t1[5] - oy)]
    for px, py, qpx, qpy, side in pre[2]:
        if side == 0.0:
            continue
        newp = []
        n = len(poly)
        for i in range(n):
            a = poly[i]
            ax = a[0]; ay = a[1]
            b = poly[i + 1] if i + 1 < n else poly[0]
            bx = b[0]; by = b[1]
            da = qpx * (ay - py) - qpy * (ax - px)
            db = qpx * (by - py) - qpy * (bx - px)
            if da * side >= 0.0:
                newp.append(a)
                if db * side < 0.0:
                    ex = bx - ax; ey = by - ay
                    den = qpx * ey - qpy * ex
                    if den == 0.0:
                        newp.append(b)
                    else:
                        tt = ((ax - px) * ey - (ay - py) * ex) / den
                        newp.append((px + tt * qpx, py + tt * qpy))
            elif db * side >= 0.0:
                ex = bx - ax; ey = by - ay
                den = qpx * ey - qpy * ex
                if den == 0.0:
                    newp.append(b)
                else:
                    tt = ((ax - px) * ey - (ay - py) * ex) / den
                    newp.append((px + tt * qpx, py + tt * qpy))
        poly = newp
        if not poly:
            return 0.0
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[i + 1] if i + 1 < n else poly[0]
        s += x1 * y2 - x2 * y1
    return 0.5 * abs(s)


def aabb_candidate_pairs(data, tol=1e-9):
    """同材质 AABB 候选对（x sweep-line + y 粗筛），逐对产出 (i, j)。

    旧实现按 AABB 中心入 1/64 网格、只查邻域 ±2 格：大三角（跨多格）彼此重叠时
    中心可能相距几十格，整对不会进入候选（实测 0.6 与 0.55 大三角重叠 0.011 却
    pairs_tested=0）。sweep-line 只依赖 AABB 本身，不假设三角尺寸上限。
    """
    by_mat = {}
    for i, d in enumerate(data):
        by_mat.setdefault(d[7], []).append(i)
    for ids in by_mat.values():
        order = sorted(ids, key=lambda i: (data[i][0], data[i][2], i))
        active = []
        for i in order:
            di = data[i]
            x0, y0, y1 = di[0], di[2], di[3]
            active = [j for j in active if data[j][1] >= x0 - tol]
            for j in active:
                dj = data[j]
                if dj[3] < y0 - tol or y1 < dj[2] - tol:
                    continue
                yield (j, i) if j < i else (i, j)
            active.append(i)


MAX_TRIS = 60000   # collect_tris 是纯 python 逐三角建表，137k 面件实测会被 OOM 杀掉


def probe(path, max_tris=MAX_TRIS):
    js, binb = load(path)
    # 预检：先用 accessor 的 count 估三角数，别等造完表再被 OOM
    est = 0
    for m in js.get("meshes", []):
        for prim in m.get("primitives", []):
            ia = prim.get("indices")
            if ia is not None and "TEXCOORD_0" in (prim.get("attributes") or {}):
                est += js["accessors"][ia]["count"] // 3
    if est == 0:
        return {"glb": os.path.basename(path), "tris_total": 0, "verdict": "NO_UV",
                "why": "没有任何 primitive 同时带 indices 与 TEXCOORD_0——没展开 UV 的件，重叠无从判"}
    if est > max_tris:
        return {"glb": os.path.basename(path), "tris_total": est, "verdict": "TOO_BIG",
                "why": "≈%d 面 > --max-tris %d；本探针纯 python 逐三角，先抽样或调大闸门" % (est, max_tris)}
    tris = collect_tris(js, binb)
    n = len(tris)
    # 面积与 AABB
    data = []
    degen = 0
    flipped = 0
    total_area = 0.0
    for t in tris:
        tv = t[0]
        cr = tri_area2(tv[0], tv[1], tv[2], tv[3], tv[4], tv[5])
        ar = 0.5 * abs(cr)
        if cr < 0:
            flipped += 1
        if ar < 1e-12:
            degen += 1
            continue
        total_area += ar
        xs = (tv[0], tv[2], tv[4]); ys = (tv[1], tv[3], tv[5])
        data.append((min(xs), max(xs), min(ys), max(ys), ar, tv, t, t[3]))
    m = len(data)
    ubox = (min(d[0] for d in data), max(d[1] for d in data),
            min(d[2] for d in data), max(d[3] for d in data)) if data else None
    DUST = 1e-6  # 重叠面积低于此 = 邻接微面尘埃（@4096² 约 17 px²），不计病
    pairs_tested = 0
    overlapped = set()
    overlap_area_w = 0.0
    pair_count = 0
    pair_area_sum = 0.0
    shared_pairs = 0
    for i, j in aabb_candidate_pairs(data):
        di = data[i]; dj = data[j]
        pairs_tested += 1
        if not overlap_area(di[5], dj[5]):
            continue
        ar = clip_area(di[5], dj[5])
        if ar < DUST:
            continue
        pair_count += 1
        pair_area_sum += ar
        if set(di[6][1]) & set(dj[6][1]):
            shared_pairs += 1  # 共享 UV 顶点 = 同岛折叠/邻接，不是两壳叠放
        if i not in overlapped:
            overlapped.add(i)
            overlap_area_w += di[4]
        if j not in overlapped:
            overlapped.add(j)
            overlap_area_w += dj[4]
    # 镜像壳：量化 UV 三点集合 相同、世界位置不同（同材质内才算，口径与重叠一致）
    from collections import defaultdict
    sig = defaultdict(list)
    for d in data:
        tv = d[5]
        pts = tuple(sorted((round(tv[0], 4), round(tv[1], 4), round(tv[2], 4),
                            round(tv[3], 4), round(tv[4], 4), round(tv[5], 4))))
        sig[(d[7], pts)].append(d[6][2])  # poskey tuple
    mirrored = 0
    for k, v in sig.items():
        if len(v) > 1 and len(set(map(tuple, v))) > 1:
            mirrored += len(v) - 1
    # 逐材质明细：重叠与利用率只在材质内有语义
    def mat_name(mk):
        marr = js.get("materials", [])
        if isinstance(mk, int) and 0 <= mk < len(marr):
            return marr[mk].get("name") or mk
        return mk
    mat_rows = defaultdict(lambda: [0, 0.0, 0, 0.0])  # tris, area, overlapped, over_area
    for i, d in enumerate(data):
        r = mat_rows[d[7]]
        r[0] += 1
        r[1] += d[4]
        if i in overlapped:
            r[2] += 1
            r[3] += d[4]
    per_mat = [{
        "material": mat_name(mk),
        "tris": r[0],
        "uv_area": round(r[1], 4),
        "overlap_tri_frac": round(r[2] / r[0], 4) if r[0] else 0,
        "overlap_area_frac": round(r[3] / r[1], 6) if r[1] else 0,
    } for mk, r in mat_rows.items()]
    per_mat.sort(key=lambda x: -x["tris"])
    return {
        "glb": os.path.basename(path),
        "tris_total": n,
        "tris_nondegenerate": m,
        "degenerate": degen,
        "flipped_winding": flipped,
        "uv_area_sum": round(total_area, 4),
        "utilization": round(total_area / 1.0, 4),  # 相对 [0,1]² 的铺满度（近似：不并集去重）
        "uv_bbox": [round(x, 4) for x in ubox] if ubox else None,
        "material_count": len(mat_rows),
        "per_material": per_mat[:12],  # 按三角形数取前 12 个材质
        "per_material_trimmed": max(0, len(per_mat) - 12),
        "overlapped_tris": len(overlapped),
        "overlap_tri_frac": round(len(overlapped) / m, 6) if m else 0,
        "overlap_area_frac": round(overlap_area_w / total_area, 6) if total_area else 0,
        "overlap_pairs": pair_count,
        "overlap_pair_area": round(pair_area_sum, 4),
        "shared_vertex_pairs": shared_pairs,
        "cross_shell_pairs": pair_count - shared_pairs,
        "mirrored_dup_shells": mirrored,
        "pairs_tested": pairs_tested,
    }


def selftest():
    """合成已知答案验证 overlap_area/clip_area 的契约：
    - 布尔与裁剪面积必须同向（bool True ⇒ 有交叠；bool False ⇒ 面积必 < 尘埃阈）；
    - 两种尘埃都不得计病：厚 < 触摸余量 1e-7（SAT 吸收）/ 厚 > 余量但面积 < 1e-6（尘埃阈过滤）。"""
    T = lambda *p: tuple(v for pt in p for v in pt)
    t1 = T((0, 0), (1, 0), (0, 1))   # 参考直角三角形
    cases = [  # (名, t2, 期望布尔, 期望面积; None = 尘埃，只要求「不得计病」)
        ("same",         T((0, 0), (1, 0), (0, 1)),              True,  0.5),
        ("half_over",    T((0.5, -0.5), (1.5, -0.5), (0.5, 0.5)), True,  0.125),
        ("vertex_touch", T((1, 0), (2, 0), (1, 1)),              False, 0.0),
        ("edge_opp",     T((0, 0), (1, 0), (1, -1)),             False, 0.0),
        ("edge_same",    T((0, 0), (1, 0), (1, 1)),              True,  0.25),
        ("dust_thin",    T((0, 0), (0.5, 5e-8), (0, 5e-8)),      None,  None),  # 厚 5e-8 < 余量
        ("dust_strip",   T((0, 0), (0.5, 3e-6), (0, 3e-6)),      None,  None),  # 厚 3e-6 > 余量, 面积 7.5e-7 < 阈
        ("apart",        T((2, 2), (3, 2), (2, 3)),              False, 0.0),
        ("mirror",       T((0, 1), (1, 0), (0, 0)),              True,  0.5),
    ]
    ok = True
    for name, t2, wbool, warea in cases:
        b = overlap_area(t1, t2)
        a = clip_area(t1, t2)
        if wbool is None:
            good = not (b and a >= 1e-6)  # 尘埃契约：布尔真也必须被面积阈拦下
        else:
            good = (b == wbool) and abs(a - warea) < 1e-9
        if not good:
            ok = False
        print(f"  {name}: bool={b} area={a:.3e} want=bool {wbool} / area {warea} {'PASS' if good else 'FAIL'}")
    assert ok, "selftest FAIL"
    print("selftest PASS")


def verdict(r):
    """判码：重叠面积占比是主判据，镜像壳单列（不是重叠，是复制壳）。

    注意 NO_UV/TOO_BIG 不是「干净」：没 UV 的件判不了，必须先过 UV 展开。
    """
    if r.get("verdict") in ("NO_UV", "TOO_BIG"):
        return r["verdict"]
    af = r.get("overlap_area_frac") or 0.0
    if af <= 1e-5:
        return "NO_OVERLAP"
    if af <= 1e-3:
        return "DUST"      # 千分之一以内，4096² 约 1.6 万 px²，属岛边毛刺
    return "OVERLAP"


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?", help="GLB 路径（含 TEXCOORD_0）")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--max-tris", type=int, default=MAX_TRIS)
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not a.glb:
        ap.error("需要 GLB 路径（或用 --selftest）")
    r = probe(a.glb, a.max_tris)
    v = verdict(r)
    if r.get("verdict") in ("NO_UV", "TOO_BIG"):
        print("UVOVL %s → %s：%s" % (r["glb"], r["verdict"], r.get("why", "")))
        if a.json:
            write_json(a.json, r, indent=1)
        return 0
    print("UVOVL %s 三角=%d 占用率=%.3f 重叠面=%.4f%% 重叠面积=%.5f%% 对=%d 镜像壳=%d 翻绕=%d 退化=%d → %s" % (
        r["glb"], r["tris_total"], r.get("utilization") or 0.0,
        100 * (r.get("overlap_tri_frac") or 0), 100 * (r.get("overlap_area_frac") or 0),
        r.get("overlap_pairs", 0), r.get("mirrored_dup_shells", 0),
        r.get("flipped_winding", 0), r.get("degenerate", 0), v))
    r["verdict"] = v
    if a.json:
        write_json(a.json, r, indent=1)
        print("UVOVL JSON", a.json)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as _wf_out:
            _wf_out.write("| glb | 重叠面%% | 重叠面积%% | 对 | 镜像壳 | 翻面 | 退化 | 判 |\n|---|---|---|---|---|---|---|---|\n"
            "| %s | %.4f | %.5f | %d | %d | %d | %d | %s |\n" % (
                a.glb.split("/")[-1], 100 * (r.get("overlap_tri_frac") or 0),
                100 * (r.get("overlap_area_frac") or 0), r.get("overlap_pairs", 0),
                r.get("mirrored_dup_shells", 0), r.get("flipped_winding", 0),
                r.get("degenerate", 0), v))
        print("UVOVL MD", a.md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
