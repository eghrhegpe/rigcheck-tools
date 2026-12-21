"""tools/part/obj_three.py — 白模 .obj|.glb → three.js 几何 JSON（纯 Python，不开 Blender）

    python _rigcheck\\tools/part/obj_three.py x.obj|x.glb [--out reports/part/<资产>/<件名>_three.json]

    GLB 支持（2026-12-01，docs/704）：纯 GLB 生成源（Tripo 智能网格）也要能在变体页看 3D；
    读取复用 part_peek.load_mesh（OBJ 解析 / glbchunk accessor/node 世界矩阵），不另写一套。

为什么：缺陷页的 three 渲染器几何全来自 defect JSON 的 positions/triangles/components 数组
（app.js applyData 实锤，零 GLB/OBJLoader 依赖）。白模 variant 页此前只有数字 + 静态平涂 PNG，
缺「能转的 3D」。本脚本复用 part_peek 的焊 0.1mm 并查集（同一口径，不另立一套连通判定），
吐一份与 defect 读数**同 schema** 的 JSON，直接喂现成渲染器 → 连通件分色（tComp）+
可疑件高亮（tSus，把 part_peek 已算的 suspect 布尔上色，非新指标）一眼可见「哪些件该回生成端重造」。

schema 对齐（与 defect_export.py 一致，前端零改动即可渲）：
  positions   nested [[x,y,z],...]（原始 OBJ 顶点序，1-based→这里原样）
  triangles   FLAT   [i0,i1,i2,...]（多边形扇形三角化后，0-based）
  edges       nested [[a,b],...]（真实拓扑线框，去重无向边；四边面不含对角线）
  components  FLAT   int[]（每顶点所属件在 parts 的下标；= part_peek 焊后连通块）
  suspect     FLAT   0/1[]（该顶点所在件 part_peek 是否标 suspect——纯展示，不算新数值）
  flags       FLAT   int[]（该顶点所在件的主类别 0健康/1薄壳/2负体积/3碎/4开壳/5非流形/6未识别；
                            从 part_peek 已判的 suspect 字符串解析，**取最需处置项**，
                            单源 rigcheck_util.flag_of，不新算指标）
  bands       FLAT   int[]（该顶点所在件的高度带 0脚/1腿臀/2胸腰/3颈肩/4头顶；
                            从 part_peek 已判的 y_band 映射，绑骨预期用）
  severity    空 []（白模无形变，不铺热力通道）
  uvs         nested [[u,v],...] 逐顶点 UV（12-04；OBJ 读 vt + v/vt 双索引，GLB 读 TEXCOORD_0；无 UV 留空）
  uv_density  FLAT float[] 逐顶点相对 texel density（0..1，log 归一；无 UV 留空）——
              逐三角形算 UV面积/3D面积再按顶点聚合，不用壳级 density_rel_median（存量 58/65 都=1.00，
              壳级统计看不出拉伸；三角形级能看出局部挤压/拉伸，同 threejsdemos 的 stretch heatmap 判据）
  n_verts / verts / faces / raw_components / parts / gate_mm:null / poses:[] / textures:[]

坐标：按 OBJ 原样输出（与 part_peek 的 bbox/y_band 同系，显示自洽即可）。
缓存：--out 已存在且比源 obj 新 → 跳过（同 viewer_serve._want 判据）。
"""
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402  根唯一来源
from rigcheck_util import VOLUME_ASSETS, VOLUME_DIST, read_json, get_roots  # noqa: E402
import rigcheck_util  # noqa: E402
from core.part_peek import analyze, load_mesh  # noqa: E402  （焊 0.1mm 连通块、OBJ/GLB 读取唯一实现，别在这儿重写一套）
from diagnostics.probes import edge_diag  # noqa: E402  （边分类唯一实现，服务端四图同口径）

rigcheck_util.ensure_utf8_stdio()

# 白模 three 几何的顶点上限护栏（见 build() 说明）。400k 顶点 ≈ 30 万面级，已能看出件形态；
# 再大前端 positions.flat() 会明显卡死，回生成端出低面数网格更合算。
MAX_VERTS = 400000
# 尺度带（mm）：ADR-009 §二十.57。全量 162 件实测 bbox 939–1178（p5–p95，中位 1000），
# 只有两件 100000（小春高精度 h3.1 的 glb，单位差 100×）。带外不静默：标 unit-suspect 让人看到。
SCALE_BAND = (500.0, 2500.0)


def load_raw_mesh(path):
    """按扩展名分派 OBJ / GLB；统一返回 ((xs, ys, zs), faces)，faces 为 1-based 顶点索引。

    R44：删掉本地第二份 OBJ v/f 循环，改走 part_peek.load_mesh → rigcheck_util.load_obj_faces：
    负索引归一、FBX 显式报错、GLB 世界矩阵都在同一入口，不再各写一套。
    """
    _nv, coords, faces = load_mesh(path)
    return coords, faces



def scale_kind(bbox_mm):
    """尺度是否在角色身高带内（ADR-009 §二十.57）。只管「读出来的世界尺寸对不对」，不管缺陷。"""
    lo, hi = SCALE_BAND
    if not bbox_mm:
        return "unknown"
    if lo <= bbox_mm <= hi:
        return "ok"
    return "unit-suspect" if bbox_mm > hi else "tiny"


def resolution_stats(xs, ys, zs, tris, band=(57000, 62000), coarse_rel=0.0075):
    """分辨率档位判据（ADR-009 §二十.53–55）：面数带 + 尺度无关的「细节/身高」比。

    全量 162 件（含 GLB）实测：
      - 混元 remesh：面数 59518–60006，细节 0.67–1.36% 身高，边长均匀（p90/p10 中位 6.5）
      - tripo-p2：40606–54809，0.30–0.86%，自适应（12.1）
      - tripo-h3.1：1.43M–1.49M，0.13–0.15%，均匀（3.1）
      - tripo-高精度h3.1：90213–90245，0.55–0.56%，均匀（4.1）
    只看「≥57k」会把两个 h3.1 高精度源（90k / 1.4M）也判成封顶 —— 方向反了。
    改成面数**带** [57k, 62k] 且细节占比 ≥0.75%：混元 11/11 命中，tripo-p2 / h3.1 0 误判。
    边长一律用「中位边长 / bbox 最长边」的百分比，避免 GLB 以 mm/cm 为单位时毫米数失真。
    纯 stdlib（本模块不引 numpy）；tris 为扁平索引表，按 3 个一组读。
    """
    nt = len(tris) // 3
    if not nt:
        return {"tris": 0, "edge_med_mm": 0.0, "edge_med_rel_pct": 0.0, "edge_ratio": 0.0,
                "bbox_mm": 0.0, "scale": "unknown",
                "capped": False, "gen": "unknown", "detail_mm": 0.0, "detail_rel_pct": 0.0,
                "rule": "空网格", "note": "只判分辨率档位，不判缺陷"}
    L = []
    for k in range(0, nt * 3, 3):
        a, b, c = tris[k], tris[k + 1], tris[k + 2]
        for u, v in ((a, b), (b, c), (c, a)):
            L.append(math.dist((xs[u], ys[u], zs[u]), (xs[v], ys[v], zs[v])) * 1000.0)
    L.sort(); n = len(L)
    med, p10, p90 = L[n // 2], L[int(n * 0.10)], L[min(n - 1, int(n * 0.90))]
    bb = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) * 1000.0
    rel = (med / bb) if bb > 0 else 0.0
    scale = scale_kind(bb)
    lo, hi = band
    in_band = lo <= nt <= hi
    capped = bool(in_band)   # 顶带即判：rel 只描述不判——混元 0.67–1.36 与 tripo 0.30–0.86 有重叠，分不开（ADR §二十.55）
    if nt > hi:
        gen = "high-density"
    elif capped:
        gen = "remesh-capped"
    else:
        gen = "adaptive"
    # R49-F7：口径写明「三角面」——part_peek 的 f 是 OBJ 多边形行数，两者同屏都叫「面数」差近一倍。
    rules = [f"三角面数 {nt}（顶带 {lo}–{hi}）" if in_band else f"三角面数 {nt} 不在顶带 {lo}–{hi}",
             f"细节 {rel * 100:.2f}% 身高" + ("（偏粗，提示线 0.75%）" if rel >= coarse_rel else "")]
    if gen == "high-density":
        rules.insert(0, f"高密度源：{nt} 三角面，不在 remesh 顶带内")
    if scale != "ok":
        rules.insert(0, f"尺度 {bb:.0f}mm 出 {SCALE_BAND[0]:.0f}–{SCALE_BAND[1]:.0f}mm 带"
                        + ("（疑似 100× 单位错乱）" if scale == "unit-suspect" else "（疑似过小/贴片件）"))
    return {"tris": int(nt), "edge_med_mm": round(med, 2), "edge_p10_mm": round(p10, 2),
            "edge_p90_mm": round(p90, 2), "edge_med_rel_pct": round(rel * 100, 2),
            "edge_ratio": round(p90 / p10 if p10 > 0 else 0.0, 2),
            "bbox_mm": round(bb, 1), "scale": scale, "capped": capped, "gen": gen,
            "detail_mm": round(med, 1), "detail_rel_pct": round(rel * 100, 2),
            "rule": "；".join(rules),
            "note": "只判分辨率档位，不判缺陷；mm 只在 obj_native（米）尺度可信，跨单位看 rel%"}


def contact_stats(xs, ys, zs, comp, radius_mm=1.5, top_k=10):
    """件级接触图（纯 stdlib）：跨连通块、距离 ≤ radius_mm 的顶点对统计。

    只登记不判红：≥8 对=层叠接触（正常），1 对=点接触（正常），2–7 对=待查。
    这是 2026-12-09 白模检测收口时新立的登记项，不参与任何闸门（ADR-009 §二十.46）。
    """
    r = radius_mm / 1000.0
    r2 = r * r
    cell = r
    grid = {}
    for i, (x, y, z) in enumerate(zip(xs, ys, zs)):
        k = (int(math.floor(x / cell)), int(math.floor(y / cell)), int(math.floor(z / cell)))
        grid.setdefault(k, []).append(i)
    pairs = {}
    for i, (x, y, z) in enumerate(zip(xs, ys, zs)):
        ci = comp[i] if i < len(comp) else -1
        cx, cy, cz = int(math.floor(x / cell)), int(math.floor(y / cell)), int(math.floor(z / cell))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in grid.get((cx + dx, cy + dy, cz + dz), ()):
                        if j <= i:
                            continue
                        cj = comp[j] if j < len(comp) else -1
                        if cj == ci:
                            continue
                        ddx, ddy, ddz = x - xs[j], y - ys[j], z - zs[j]
                        if ddx * ddx + ddy * ddy + ddz * ddz <= r2:
                            key = (ci, cj) if ci < cj else (cj, ci)
                            pairs[key] = pairs.get(key, 0) + 1
    b_one = b_mid = b_big = 0
    for n in pairs.values():
        if n == 1:
            b_one += 1
        elif n < 8:
            b_mid += 1
        else:
            b_big += 1
    top = sorted(pairs.items(), key=lambda kv: -kv[1])[:top_k]
    return {
        "radius_mm": radius_mm,
        "shells": len(set(comp)),
        "pairs": len(pairs),
        "pair_vert_pairs": {"1": b_one, "2-7": b_mid, "8+": b_big},
        "max_pairs_one_pair": top[0][1] if top else 0,
        "top": [{"a": int(a), "b": int(b), "verts": int(n)} for (a, b), n in top],
        "note": "跨连通块 1.5mm 内重合顶点对；只登记不判红（ADR-009 §二十.46）",
    }

def defect_edges(xs, ys, zs, polys, min_m=0.0005):
    """焊 0.1mm 后按边分类，返回 (nm, flip) 边端点（0-based 原始代表顶点号）。

    与服务端 suspect_render 共用 edge_diag.classify_tris：先按 polygon 扇形三角化，
    再统一做 ≥3 面=非流形、2 面绕向相反=翻转、<min_m 短边丢弃。三角网格计数不变；
    四边形面不再出现「一份按环扫、一份按三角化」的边集合分叉。
    """
    remap = rigcheck_util.weld_remap(xs, ys, zs)
    coords = list(zip(xs, ys, zs))
    tris = []
    for poly in polys:
        w = [remap[v] - 1 for v in poly]
        for k in range(1, len(w) - 1):
            tris.append((w[0], w[k], w[k + 1]))
    ec = edge_diag.classify_tris(tris, coords, min_m)
    return ec["nm"], ec["flip"]


def _density_from_triplets(triplets, xs, ys, zs, nv):
    """逐三角面 UV面积/3D面积 → log 归一 → 逐顶点均值（OBJ/GLB 共用的唯一口径）。

    triplets: 每面 3 个 (顶点下标, (u,v))；不能凑齐 3 个的面给空列表。
    与旧 OBJ 实现的数值口径逐字一致（中位=0.5、6 档 log2 铺满 0..1）。
    """
    uvs = [[0.0, 0.0] for _ in range(nv)]
    hit = [False] * nv
    ratios = [[] for _ in range(nv)]
    face_ratios = []

    def tri_area(a, b, c):
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) * 0.5

    for tri in triplets:
        if len(tri) != 3:
            face_ratios.append(None); continue
        p3 = [t[0] for t in tri]
        if any(v < 0 or v >= nv for v in p3):
            face_ratios.append(None); continue
        ux, uy, uz = (xs[p3[1]] - xs[p3[0]], ys[p3[1]] - ys[p3[0]], zs[p3[1]] - zs[p3[0]])
        vx, vy, vz = (xs[p3[2]] - xs[p3[0]], ys[p3[2]] - ys[p3[0]], zs[p3[2]] - zs[p3[0]])
        area3 = 0.5 * ((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2) ** 0.5
        area_uv = tri_area(*[t[1] for t in tri])
        if area3 <= 1e-14 or area_uv <= 1e-14:
            face_ratios.append(None); continue
        ratio = area_uv / area3
        face_ratios.append(ratio)
        for vi, (u, v) in tri:
            if not hit[vi]:
                uvs[vi] = [round(u, 5), round(v, 5)]
                hit[vi] = True
            ratios[vi].append(ratio)
    valid = [r for r in face_ratios if r is not None]
    if not valid:
        return [], [], {"reason": "no-valid-face"}
    import math
    srt = sorted(valid)
    med = srt[len(srt) // 2]
    density = []
    for rs in ratios:
        if not rs:
            density.append(0.5); continue
        r = sum(rs) / len(rs)
        t = 0.5 + math.log2(max(r, 1e-9) / max(med, 1e-9)) / 6.0
        density.append(round(max(0.0, min(1.0, t)), 4))
    meta = {"n_face_uv": len(valid), "ratio_min": round(min(valid), 6),
            "ratio_med": round(med, 6), "ratio_max": round(max(valid), 6)}
    return uvs, density, meta


def glb_uv_by_vertex(path, nv):
    """GLB 的 TEXCOORD_0 按 glbchunk.mesh_cloud 同序拼到 nv 个顶点上。

    必须按同样顺序遍历 mesh/primitive（part_peek 的 faces 就是这个顺序），
    否则 UV 索引与几何顶点错位——比没有 UV 更糟。无 TEXCOORD_0 的 primitive 填零。
    """
    from core import glbchunk
    js, binc = glbchunk.load(path)
    out, off = [], 0
    for mesh in js.get("meshes", []):
        for pr in mesh.get("primitives", []):
            attrs = pr.get("attributes") or {}
            if pr.get("mode", 4) != 4 or "POSITION" not in attrs:
                continue
            pos = glbchunk.read_accessor(js, binc, attrs["POSITION"])
            if pos is None:
                continue
            n0 = len(pos)
            ta = attrs.get("TEXCOORD_0")
            uv = glbchunk.read_accessor(js, binc, ta) if ta is not None else None
            if uv is None:
                out.extend([[0.0, 0.0]] * n0)
            else:
                out.extend([[float(p[0]), float(p[1])] for p in uv])
            off += n0
    if len(out) != nv:
        return None
    return out


def uv_per_vertex(path, nv, polys, coords):
    """逐顶点 UV 与相对 texel density（OBJ 的 vt / GLB 的 TEXCOORD_0 同口径）。

    12-04 P1-B 前 GLB 直接返回空：GLB 明明带 UV，3D 视口却看不到热力图，
    只有离线 uvmap PNG 能读——同一份文件的两条判读路割裂。现在两边共用
    _density_from_triplets，数值口径逐字一致。

    复用 uv_peek.parse_uv（vt/v/vt 双索引/负索引归一都已在那里收口，不重写），但按
    **三角面**算密度：单个三角形 uv_area / area3 的相对值 → log 归一到 0..1；
    同一顶点落在多面时取均值。壳级的 density_rel_median 在存量件里 58/65=1.00 看不出
    拉伸，三角形级能看出局部挤压（同 threejsdemos 的 stretch heatmap 判据）。

    返回 (uvs, density, meta)：uvs 长度 = nv（[[u,v],...]，无 UV 顶点 [0,0]）；
    density 长度 = nv（0..1，无面顶点 0.5 中性）；meta = {n_vt, n_face_uv, min/max ratio}。
    缺 vt / 面无 vt 索引 / 退化面 → 两个数组都留空列表（前端据此灰掉热力图入口）。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".glb":
        # 12-04 P1-B：GLB 自带 TEXCOORD_0，此前直接 return 空让 3D 里看不到 UV；
        # 离线 uvmap 能读、three 不能读的割裂就出在这里。口径与 OBJ 共用 _density_from_triplets。
        try:
            xs, ys, zs = coords
            by_v = glb_uv_by_vertex(path, nv)
            if by_v is None:
                return [], [], {"reason": "glb-uv-count-mismatch"}
            if not any(u or v for u, v in by_v):
                return [], [], {"reason": "glb-no-TEXCOORD_0"}
            triplets = []
            for poly in polys:
                p3 = [v - 1 for v in poly[:3]]
                triplets.append([(vi, by_v[vi]) for vi in p3]
                                if all(0 <= vi < nv for vi in p3) else [])
            uvs, density, meta = _density_from_triplets(triplets, xs, ys, zs, nv)
            if not uvs:
                return [], [], meta
            # 不落在任何面上的顶点也带 UV：用全量 by_v 覆盖（密度仍按面算）。
            uvs = [[round(u, 5), round(v, 5)] for u, v in by_v]
            return uvs, density, {**meta, "source": "glb-TEXCOORD_0"}
        except Exception as e:
            return [], [], {"reason": f"glb-uv: {type(e).__name__}"}
    if ext != ".obj":
        return [], [], {"reason": "unsupported-format"}
    try:
        from tools.uv.uv_peek import parse_uv
        faces_v, faces_vt, vt, _vc, _mtl, _tex = parse_uv(path)
    except Exception as e:
        return [], [], {"reason": f"parse-uv: {type(e).__name__}"}
    if not vt or len(faces_v) != len(polys):
        return [], [], {"reason": "no-vt-or-face-mismatch"}
    n_vt = len(vt)
    xs, ys, zs = coords
    # parse_uv 的面序与 load_raw_mesh 的 polys 同序（都按 f 行出现序），逐面对齐。
    # 12-04 P1-B：计算口径抽到 _density_from_triplets，GLB 分支复用同一份。
    triplets = []
    for _fv, ft, poly in zip(faces_v, faces_vt, polys):
        if len(ft) < 3 or any(t is None for t in ft[:3]):
            triplets.append([]); continue
        p3 = [v - 1 for v in poly[:3]]
        if any(v < 0 or v >= nv for v in p3):
            triplets.append([]); continue
        t3 = [(t - 1 if t > 0 else n_vt + t) for t in ft[:3]]
        if any(t < 0 or t >= n_vt for t in t3):
            triplets.append([]); continue
        triplets.append([(p3[i], vt[t3[i]]) for i in range(3)])
    uvs, density, meta = _density_from_triplets(triplets, xs, ys, zs, nv)
    return uvs, density, ({**meta, "n_vt": n_vt} if meta else {"reason": "no-valid-face", "n_vt": n_vt})


def build(path, parts_override=None, *, source_label=None, max_verts=None):
    """源 .obj|.glb → three 几何 dict（schema 见模块头）。part_peek 的 suspect/parts 作权威口径。

    R28-F9：服务端必须把对应 *_parts.json 的 parts 传进来（parts_override），不要自己重跑
    analyze 后拿新判据当权威——否则 parts.json 未随判据重跑时，3D 分色/指导栏会跟逐件表
    对不上。几何（vertex_comp/positions）仍由本函数现算，只把件级判据换成权威读数。
    `source_label` preserves the original public identity when path is a private snapshot.
    """
    path = os.fspath(path)  # legacy facing entry still expects a path string
    (xs, ys, zs), polys = load_raw_mesh(path)
    nv = len(xs)
    # 性能护栏：白模页每次「现读现生成」几何，positions 是嵌套 list、前端还要 positions.flat()
    # 全量拷贝（app.js）。存量有 143 万面级网格（AGENTS 死路表），无上限时 build 分钟级 +
    # JSON 数百 MB + 主线程卡死。超上限直接拒（且避开后面 part_peek 的重活），给可执行出路。
    limit = MAX_VERTS if max_verts is None else int(max_verts)
    if nv > limit:
        return {"error": f"白模顶点 {nv:,} 超过上限 {limit:,}：直接生成 three 几何会卡死前端。"
                         f"先回生成端出低面数网格（docs/119 §二：减面会丢 UV，别本地硬减）再进白模页。"}
    r = analyze(path, vertex_maps=True)
    if "error" in r:
        return r
    if parts_override is not None:
        if not isinstance(parts_override, list) or len(parts_override) != len(r["parts"]):
            return {"error": "parts.json 件数与现算不一致：先重跑 part_peek，别用旧读数铺 3D 色"}
        r["parts"] = parts_override   # 判据真源；几何/连通仍用本次现算结果
    vertex_comp = r["vertex_comp"]  # 原始 1-based 顶点（列表 0-based）→ 件下标

    tris = []       # flat 0-based
    edges = []      # nested [a,b] 0-based，无向去重
    seen_edge = set()
    for poly in polys:
        idx = [v - 1 for v in poly]           # 1-based → 0-based
        for k in range(1, len(idx) - 1):      # 扇形三角化
            tris.extend([idx[0], idx[k], idx[k + 1]])
        for k in range(len(idx)):             # 真实拓扑边
            a, b = idx[k], idx[(k + 1) % len(idx)]
            ek = (a, b) if a < b else (b, a)
            if ek not in seen_edge:
                seen_edge.add(ek)
                edges.append([ek[0], ek[1]])

    de_nm, de_flip = defect_edges(xs, ys, zs, polys)
    # suspect 逐顶点：查该顶点所在件（component 下标）→ part_peek 是否标 suspect
    part_sus = [1 if p.get("suspect") else 0 for p in r["parts"]]
    suspect = [part_sus[ci] if 0 <= ci < len(part_sus) else 0 for ci in vertex_comp]

    # 161/162：判据类别 + 高度带逐顶点。全部从 part_peek 已判字段解析映射，零新增指标。
    # 类别码走 rigcheck_util.flag_of（单源）：**取最需处置项，不取第一个 token**——
    # suspect 串是多 flag 拼接（「负体积 碎97%」），取首项会让本函数铺的 3D 色
    # 与前端表格「处置」列判成两类（存量 2381 件实测分叉 15.2%）。前端同表镜像见 configs.js。
    part_flags = []
    part_bands = []
    for p in r["parts"]:
        part_flags.append(rigcheck_util.flag_of(p.get("suspect") or ""))
        yb = p.get("y_band") or 0
        part_bands.append(0 if yb < .20 else 1 if yb < .45 else 2 if yb < .70
                          else 3 if yb < .85 else 4)
    flags = [part_flags[ci] if 0 <= ci < len(part_flags) else 0 for ci in vertex_comp]
    bands = [part_bands[ci] if 0 <= ci < len(part_bands) else 0 for ci in vertex_comp]

    positions = [[round(xs[i], 4), round(ys[i], 4), round(zs[i], 4)] for i in range(nv)]

    # 2026-12-04：OBJ vt / GLB TEXCOORD_0 的逐顶点 texel density（都无 UV → 留空，不冒充有数）。
    # 用 uv_peek.parse_uv 单源读 vt，三角形级算密度；前端据此出「UV 密度热力图」着色模式。
    uvs, uv_density, uv_meta = uv_per_vertex(path, nv, polys, (xs, ys, zs))

    # 朝向判据（obj_facing 几何判据）：前端白模页据此显示「面朝哪」并给正/背视按钮。
    # 判不出/异常不拦渲染，只把结论/原因塞进 facing（纯展示，不改任何几何）。
    facing = None
    try:
        from tools.geometry import obj_facing
        fr = obj_facing.analyze(path)
        facing = ({"front": fr.get("front"), "up_axis": fr.get("up_axis"),
                   "axis_confidence": fr.get("axis_confidence"),
                   "sign_confidence": fr.get("sign_confidence"),
                   "confidence": fr.get("confidence"), "verdict": fr.get("verdict"),
                   "front_axis_dev_deg": fr.get("front_axis_dev_deg"),
                   "reason": fr.get("reason", "")}
                  if fr.get("ok") else {"error": fr.get("reason", "判不出")})
    except Exception as e:
        facing = {"error": f"{type(e).__name__}: {e}".replace(str(path), str(source_label or path))}
    label = rigcheck_util.repo_rel(source_label or path)
    return {
        "generated_kind": "obj_three",   # 前端据此知道白模读数（无 poses/severity）
        "source": label,
        "file": label,
        # 坐标空间：OBJ 原样；GLB 已应用 node 世界矩阵，是 glTF Y-up —— 两者都只用于显示，
        # 别互相当身高比较（bbox/y_band 由 part_peek 同一份坐标算）。
        "space": "gltf_yup_world" if str(path).lower().endswith(".glb") else "obj_native",
        "gate_mm": None,
        "n_verts": nv, "n_edges": len(edges), "n_tris": len(tris),
        "verts": r["verts"], "faces": r["faces"], "mb": r.get("mb"),
        "raw_components": r["raw_components"],
        "component_count": len(r["parts"]),
        "positions": positions,
        "triangles": tris,
        "edges": edges,
        "components": vertex_comp,
        "suspect": suspect,
        "flags": flags,
        "bands": bands,
        "severity": [],                  # 白模无形变 → 不铺热力通道
        "seam_pairs_total": 0,          # renderStats 对 null 直接 .toLocaleString() 炸（实测）→ 补 0 兜底
        "poses": [], "uvs": uvs, "uv_density": uv_density, "uv_meta": uv_meta, "textures": [],
        "parts": r["parts"],
        "contact": contact_stats(xs, ys, zs, vertex_comp),
        "resolution": resolution_stats(xs, ys, zs, tris),
        "defect_edges": {"nm": de_nm, "flip": de_flip,
                         "min_mm": 0.5, "note": "焊0.1mm边级；短边<0.5mm丢弃；与服务端边级图同口径"},
        "facing": facing,                # obj_facing 结论（纯展示：前端显示面朝哪 + 正/背视按钮）
    }


def out_default(path):
    """默认落盘路径：reports/part/<资产>/<件名>_three.json（沿用 E2 契约目录）。
    资产名从 obj 路径里找仓内一级目录；找不到退回件名同级。"""
    here = TOOL_REPO_ROOT
    root = REPO_ROOT
    ap = os.path.abspath(path)
    rel = os.path.relpath(ap, root).replace("\\", "/")
    # 仓拆分后资产根是 rigcheck-assets/（docs/753）：不剥这层，默认落点会变成
    # reports/part/rigcheck-assets/… 一个没人读的假目录，缓存永远「命中」旧件。
    if rel.split("/")[0] in (VOLUME_ASSETS, VOLUME_DIST):
        rel = "/".join(rel.split("/")[1:])
    adir = rel.split("/")[0] if not rel.startswith("..") else ""
    # 保持 CLI 报告的旧命名；Viewer 的可重建缓存另存。
    tail = "/".join(rel.split("/")[1:]) if adir else rel
    stem = os.path.splitext(tail)[0].replace("/", "__")
    d = str(get_roots(tool_root=here).reports_root / "part" / adir) if adir else os.path.dirname(ap)
    return os.path.join(d, stem + "_three.json")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__); return 0
    path = argv[0]
    out = None
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
    if not out:
        out = out_default(path)
    # 缓存门控要同时看判据真源（docs/704 R28-F9）：three.json 是 parts.json 的显示派生，
    # 只比源 OBJ mtime 会让「OBJ 没变、part_peek 判据变了」的旧缓存永远不重算，
    # 顶栏可疑件计数与颜色就跟 parts 对不上（2026-12-07 闸门实测 6 组）。
    # parts 落点有两套命名（裸件名 / 跨源前缀），按「件名相同」找最新那份，别用 out 推。
    base = os.path.splitext(os.path.basename(path))[0]
    d_out = os.path.dirname(out)
    parts_cands = []
    if os.path.isdir(d_out):
        for f in os.listdir(d_out):
            if f.endswith("_parts.json"):
                stem0 = f[:-len("_parts.json")]
                if stem0 == base or stem0.endswith("__" + base):
                    parts_cands.append(os.path.join(d_out, f))
    stale_parts = bool(parts_cands and os.path.isfile(out)
                       and os.path.getmtime(max(parts_cands, key=os.path.getmtime)) > os.path.getmtime(out))
    has_edges = True
    if os.path.isfile(out):
        try:
            has_edges = "defect_edges" in read_json(out)
        except Exception:
            has_edges = False
    if (os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(path)
            and not stale_parts and has_edges):
        print(f"cache hit → {out}（源未变，跳过）")
        return 0
    r = build(path)
    if "error" in r:
        print(f"{os.path.basename(path)}: {r['error']}"); return 1
    rigcheck_util.write_json(out, r)
    cov = sum(1 for c in r["components"] if c >= 0)
    n_sus = sum(1 for p in r["parts"] if p.get("suspect"))
    print(f"obj_three verts={r['n_verts']:,} tris={r['n_tris']:,} edges={r['n_edges']:,} "
          f"件={r['component_count']}（可疑 {n_sus}） comp覆盖={cov}/{r['n_verts']} → {out}")
    if cov != r["n_verts"]:
        print("⚠ 有顶点未落到件（vertex_comp=-1）——并查集与原始顶点映射漏，别用这版")
    return 0


if __name__ == "__main__":
    sys.exit(main())
