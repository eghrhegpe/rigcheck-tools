# -*- coding: utf-8 -*-
"""glb_uv_overlap_peek.py — GLB 的 UV 壳重叠读数（论文四读数里本仓缺的那条，2026-12-01 试点）

口径：
- 逐 primitive 取 TEXCOORD_0 + 索引，三角形按世界坐标键（同 glb_uv_peek 岛定义）去重成「UV 三角形」；
- 重叠只在**同一材质内**判（prim.material 相同才成候选对）：跨材质 = 不共享同一张贴图，重叠不是病
  （拆件各占满 [0,1]² 的合法布局因此不再误报，莲 103 件实测 100%→0.75%；2026-12-01 定）；
- 退化三角形（UV 面积≈0）不计重叠，单独报数；
- 候选对用均匀网格桶（桶键带材质：跨材质永不成对；按三角形中心入桶，查邻域 ±2 格）+ AABB 预筛；
- 相交判定先用 2D 分离轴（含边/角接触豁免），再用半平面裁剪算真实重叠面积，
  <1e-6（@4096² 约 17 px²）的邻接微面尘埃不计病；
- 共享 UV 顶点的对单独计数（同岛折叠/邻接），与跨壳叠放分开判读；
- 镜像壳统计：同材质内三角形三点 UV（量化后排序）完全相同但世界坐标不同 → 镜像/复制壳；
- 顺带出「空间利用率」对照数：三角形 UV 面积和 / [0,1]²（多材质时仅材质内有语义）。

用法:
  python -I glb_uv_overlap_peek.py <x.glb>          # 控制台 JSON
  python -I glb_uv_overlap_peek.py --selftest      # 合成已知答案自测（9 例，尘埃两机制）
自测: --selftest 全绿（same/half/vertex_touch/edge_opp/edge_same/dust×2/apart/mirror）。
"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 同仓 glbchunk
from pathlib import Path
import glbchunk  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402  (docs/143 修复 #6)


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


def tri_area2(ax, ay, bx, by, cx, cy):
    return (bx-ax)*(cy-ay) - (by-ay)*(cx-ax)


def _box_area(box):
    """(lo_u, hi_u, lo_v, hi_v) 的面积；空/退化盒返回 0（调用方据此跳过比值）。"""
    if not box:
        return 0.0
    du = max(0.0, box[1] - box[0]); dv = max(0.0, box[3] - box[2])
    return du * dv


def overlap_area(t1, t2):
    """2D 三角形相交布尔判定（快速预筛）：分离轴 = 两三角形的 6 条边法线。

    R38-F48 病根（比「余量太大」更实）：原实现第一组循环里 `s1` 用循环变量 `A/B` 投影。
    遍历 t1 的边时 A/B=t1，`s1` 是 t1、`s2` 是 t2，三条轴有效；**遍历 t2 的边时 A/B 已
    变成 t2**，于是 `s1` 与 `s2` 都投影 t2 自身（逐字相同的两条区间），后三条轴恒重叠、
    零区分力。SAT 实际只用了 t1 的 3 条轴 → 对凸形不完备，共顶点/共边的邻接对被判重叠
    （随机 20 万对实测 5.8% 假阳，且全部是 `clip_area == 0`）。现固定 s1 投影 t1、
    s2 投影 t2，6 轴都有效：只剩「真重叠」才返回 True。
    """
    a1 = [t1[0], t1[2], t1[4]]; b1 = [t1[1], t1[3], t1[5]]
    a2 = [t2[0], t2[2], t2[4]]; b2 = [t2[1], t2[3], t2[5]]
    # 分离轴 = 两三角形的 6 条边法线；投影基准随边取（平移不改区间关系）
    for (A, B) in ((a1, b1), (a2, b2)):
        for e in range(3):
            ex = A[(e+1) % 3] - A[e]; ey = B[(e+1) % 3] - B[e]
            nx, ny = ey, -ex
            if nx == 0.0 and ny == 0.0:
                continue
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
    """真实重叠面积：t1 被 t2 三条边的半平面逐一裁剪（三角形∩三角形必为凸），鞋带公式收尾。"""
    poly = [(t1[0], t1[1]), (t1[2], t1[3]), (t1[4], t1[5])]
    a2 = [(t2[0], t2[1]), (t2[2], t2[3]), (t2[4], t2[5])]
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


def probe(path):
    js, binb = load(path)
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
    # 网格桶：边长 = 1/64，按中心入桶；桶键带材质 → 跨材质永不成对
    CS = 1.0 / 64.0
    grid = {}
    for i, d in enumerate(data):
        cx = (d[0] + d[1]) * 0.5; cy = (d[2] + d[3]) * 0.5
        key = (d[7], int(cx / CS), int(cy / CS))
        grid.setdefault(key, []).append(i)
    R = 2
    DUST = 1e-6  # 重叠面积低于此 = 邻接微面尘埃（@4096² 约 17 px²），不计病
    pairs_tested = 0
    overlapped = set()
    overlap_area_w = 0.0
    pair_count = 0
    pair_area_sum = 0.0
    shared_pairs = 0
    seen_pair = set()
    for (mk, gx, gy), bucket in grid.items():
        neigh = []
        for dx in range(-R, R + 1):
            for dy in range(-R, R + 1):
                neigh.extend(grid.get((mk, gx + dx, gy + dy), ()))
        neighset = set(neigh)
        for i in bucket:
            di = data[i]
            for j in neighset:
                if j <= i or (i, j) in seen_pair:
                    continue
                seen_pair.add((i, j))
                dj = data[j]
                pairs_tested += 1
                if di[1] < dj[0] - 1e-9 or dj[1] < di[0] - 1e-9 or di[3] < dj[2] - 1e-9 or dj[3] < di[2] - 1e-9:
                    continue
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
    # 逐材质明细：重叠与利用率只在材质内有语义。每材质带自己的 UV bbox → 各自的铺满度
    # （R38-F49：跨材质的 bbox 与面积不可比，只有材质内比值有判别力）
    def mat_name(mk):
        marr = js.get("materials", [])
        if isinstance(mk, int) and 0 <= mk < len(marr):
            return marr[mk].get("name") or mk
        return mk
    mat_rows = defaultdict(lambda: [0, 0.0, 0, 0.0])  # tris, area, overlapped, over_area
    mat_box = defaultdict(lambda: [1e9, -1e9, 1e9, -1e9])
    for i, d in enumerate(data):
        r = mat_rows[d[7]]
        r[0] += 1
        r[1] += d[4]
        bb = mat_box[d[7]]
        bb[0] = min(bb[0], d[0]); bb[1] = max(bb[1], d[1])
        bb[2] = min(bb[2], d[2]); bb[3] = max(bb[3], d[3])
        if i in overlapped:
            r[2] += 1
            r[3] += d[4]
    per_mat = [{
        "material": mat_name(mk),
        "tris": r[0],
        "uv_area": round(r[1], 4),
        "overlap_tri_frac": round(r[2] / r[0], 4) if r[0] else 0,
        "overlap_area_frac": round(r[3] / r[1], 6) if r[1] else 0,
        # 材质内铺满度：面积 / 本材质 UV bbox 面积（0-1 有语义，>1 只可能是壳叠放）
        "fill_ratio": (round(r[1] / _box_area(mat_box[mk]), 4)
                       if _box_area(mat_box[mk]) > 0 else None),
    } for mk, r in mat_rows.items()]
    per_mat.sort(key=lambda x: -x["tris"])
    box_area = _box_area(ubox) if ubox else 0.0
    return {
        "glb": os.path.basename(path),
        "tris_total": n,
        "tris_nondegenerate": m,
        "degenerate": degen,
        "flipped_winding": flipped,
        "uv_area_sum": round(total_area, 4),
        # R38-F49：这里原本叫 utilization 但分母恒为 1.0（[0,1]² 的整块面积），
        # 与 uv_bbox 不联动 —— UV 只铺 0–0.5 的合法件报 0.25（真铺满度是 1.0），
        # 多材质各自铺满 [0,1]² 的件因面积累加报 >1。现拆成两个各说各话的字段：
        #   area_in_unit_square = 面积和 / 1.0（用了几张整块 UV，多材质可累加到 >1，合法）
        #   utilization         = 面积和 / uv_bbox 面积（真铺满度；**只在单材质时有语义**）
        # 多材质时面积和可跨 UV 空间叠加、bbox 却是并集 → 比值无意义，给 None 而不是编个数，
        # 逐材质看 per_material[*].fill_ratio（那才是材质内的铺满度）。
        "uv_bbox_area": round(box_area, 4),
        "area_in_unit_square": round(total_area / 1.0, 4),
        "single_material": len(mat_rows) <= 1,
        "utilization": (round(total_area / box_area, 4)
                        if (box_area > 0 and len(mat_rows) <= 1) else None),
        "utilization_basis": "uv_bbox" if len(mat_rows) <= 1 else "per_material",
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


if __name__ == "__main__":
    ensure_utf8_stdio()
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(json.dumps(probe(sys.argv[1]), ensure_ascii=False, indent=2))
