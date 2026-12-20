"""uv_area_budget.py — UV 面积预算表 + 连通件渲染图（给用户选版时看的那张图）。

用法:
  python _rigcheck/uv_area_budget.py x.obj --png out.png --json out.json
                    [--res 2048] [--height-cm 150] [--label-top 12]

为什么需要它（2026-12-02）：
  - 「利用率」只回答图集浪费多少，**不回答哪个部位贴图更清楚**；
    真正决定清晰度的是 **texel density（px/cm）** = sqrt(UV 面积份额 / 3D 面积份额) × 分辨率。
  - 选版时用户只能主观判「脸要不要更清楚」，得先把「脸现在拿到多少像素、相对全身是几倍」
    变成看得见的数 + 看得见的图。

输出:
  - JSON：逐壳（0.1mm 焊后 3D 连通块）一行——
      3D 面积份额 / UV 足迹份额 / texel density（相对全件中位 + 4K/2K 的 px/cm）
      / 该壳被切成几个 UV 岛 / flags（过分配·欠分配·碎壳候选·多岛小件）
  - PNG：三视连通件渲染图（每壳一色 + 大件编号 + 脸区碎壳高亮），纯 Python z-buffer，
    不占 Blender/GPU（避免同机并发抢 GPU 的老坑，docs/149）。

口径与已知边界:
  - UV 足迹份额按**栅格独占像素**逐壳统计；镜像叠放的对称件各算全份（overlap 另由 uv_peek 报）。
  - 3D 面积用焊后坐标算；真实尺寸未知，按 --height-cm（默认 150cm 身高）把 bbox 最大边当身高换算，
    **绝对 px/cm 只在同假设下横比**，相对比（中位倍数）不受此影响。
  - 碎壳候选 = 位于模型上部（高度 >60%）且 3D 面积 <0.5% 的壳（脸/发丝碎壳典型形态），
    是**几何属性**，UV 布局改不了它——标出来是为了让人别误以为换 UV 能修。
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from proc_io import read_json  # noqa: E402

import sys
import os
import json
import math
from collections import defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import rigcheck_util  # noqa: E402  （load_obj_faces 焊接映射唯一实现；sha256_of 源件指纹）

rigcheck_util.ensure_utf8_stdio()  # Windows 直跑控制台编码兜底（docs/143 修复 #6）

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from proc_io import write_json  # noqa: E402

TOOL_REV = 1


def parse_obj(path):
    """OBJ 直读：顶点 / vt / 面（v//vt 双索引）。

    R43-F6：实现已收敛到 rigcheck_util.load_obj_vt（唯一实现）。负索引在读该行时
    归一成 1-based 正索引（R38-F45）的语义保留在新实现里。
    """
    return rigcheck_util.load_obj_vt(path)


def shell_of_vertices(faces, remap):
    """0.1mm 焊后 3D 连通壳 → (vmap, n_shell)。

    vmap 键是 1-based 焊后代表顶点，值是 0..n_shell-1 的壳号。CLI 与 /api/area3d
    必须共用这一份：两处各写 union-find，壳号会漂移（实测与 part_peek 的 component
    同数量但顶点匹配仅 18%），颜色就会挂到错误的壳上——比没有图更糟。

    key_space=vertex（域=面引用到的焊后顶点）；relation=**面共享顶点**（面内星形
    union，共享一个顶点即同壳，**不是**边连通）；连通划分委托 core.topo.components。

    **壳号 = 面遍历首见序**，这是跨版本硬契约：viewer_serve 拿现算壳号去对存量
    area_budget JSON 的 shells[i]（颜色由 area_share 现算），换序等于给错壳上色。
    components 给的是体积降序标签，所以这里必须显式按首见重排：域内顶点先按面遍历
    编号，壳号 = 该壳最小节点下标升序，与旧实现逐位相同。域只含面引用到的顶点，
    未引用顶点不进 components，否则会多出空壳（golden 实测 41 → 44）。
    """
    from core.topo import components   # 局部导入：与本文件其他迁移点同惯例

    rank, order, star = {}, [], []
    for vi, _ti in faces:
        ids = []
        for v in vi:
            b = remap.get(v, v)
            r = rank.get(b)
            if r is None:
                r = rank[b] = len(order)
                order.append(b)
            ids.append(r)
        star.extend((ids[0], x) for x in ids[1:])

    if not order:                      # 没有面：旧实现同样返回空映射
        return {}, 0
    labels, _sizes = components(len(order), star)
    lab, vmap = {}, {}
    for b in order:                    # 首见序遍历 → 壳号 0,1,2… 与旧 root_new 同序
        r = int(labels[rank[b]])
        if r not in lab:
            lab[r] = len(lab)
        vmap[b] = lab[r]
    return vmap, len(lab)


def face_uv_islands(faces, vts, n_v, n_vt, remap):
    """UV 岛标签：{面下标: 岛号}，岛号 0 起、按面遍历首见编号。

    只返回「有完整 vt」的面；无 vt 或角数 <3 的面不出现——调用方按 dict 取，天然对位
    （R38-F41 的教训：别用「有效面计数器」按下标取，会整体错位）。

    key_space=uv-corner；relation=(0.1mm 焊后代表顶点, round4 uv) —— 与 uv_peek 的
    R1 同义：同面相邻角相连、同键角相连。连通划分委托 core.topo.components。
    岛号只被「每壳岛数 / 全局岛数 / 面→岛」消费，不进配色，所以只需划分正确；
    这里仍按首见重排，让同一件在新旧实现下拿到逐位相同的岛号。
    """
    from core.topo import components

    def norm(i, n):
        return i - 1 if i > 0 else n + i

    keys_of_face, offset, n_corner = {}, {}, 0
    for k, (vi, ti) in enumerate(faces):
        if len(ti) < 3 or any(t is None for t in ti):
            continue
        offset[k] = n_corner
        ks = []
        for v, t in zip(vi, ti):
            v0 = norm(v, n_v)
            t0 = norm(t, n_vt)
            coord = (round(vts[t0][0], 4), round(vts[t0][1], 4)) if 0 <= t0 < n_vt else None
            ks.append((remap.get(v0 + 1, v0 + 1), coord))
            n_corner += 1
        keys_of_face[k] = ks

    if not keys_of_face:
        return {}

    pairs, first = [], {}
    for k, ks in keys_of_face.items():
        base = offset[k]
        ids = [base + i for i in range(len(ks))]
        for i in range(len(ids)):                 # 同面相邻角成环相连
            pairs.append((ids[i], ids[(i + 1) % len(ids)]))
        for i, key in enumerate(ks):              # 同 (顶点, uv) 角相连
            j = first.setdefault(key, ids[i])
            if j != ids[i]:
                pairs.append((j, ids[i]))

    labels, _sizes = components(n_corner, pairs)
    lab, out = {}, {}
    for k in sorted(keys_of_face):                # 面序遍历 → 岛号首见序
        r = int(labels[offset[k]])
        if r not in lab:
            lab[r] = len(lab)
        out[k] = lab[r]
    return out


def vertex_shell_map(src):
    """原始顶点 1-based → 壳号（列表 0-based），供 /api/area3d 上色。
    与 CLI 的 shell_of_vertices 同源；无 vt 也照算（几何壳不依赖 UV）。"""
    verts, _vts, faces = parse_obj(src)
    n_v, _coords, _fs, remap, _n_weld = rigcheck_util.load_obj_faces(src)
    vmap, n_shell = shell_of_vertices(faces, remap)
    return [vmap.get(remap.get(i, i), -1) for i in range(1, n_v + 1)], n_shell, n_v


def area3d_build(src, area_json):
    """面积预算的 three 显示数据：几何 + 顶点→壳 + 权威壳色（12-04 P1）。

    色与份额只读存量 area_budget JSON，不在 API 里重算密度/面积——那是 CLI 的判据，
    两处各算迟早分叉。几何用原始顶点全量三角化（含无 vt 面），壳映射走同源
    vertex_shell_map，所以颜色不会挂错壳。
    """
    rec = read_json(area_json)
    if rec.get("tool") != "uv_area_budget.py":
        return {"error": "不是 uv_area_budget.py 读数，不能拿它的壳色上模型"}
    vmap, n_shell, n_v = vertex_shell_map(src)
    verts, _vts, faces = parse_obj(src)
    P = [float(x) for xyz in verts for x in xyz]
    tris = []
    for vi, _ti in faces:
        a = vi[0] - 1 if vi[0] > 0 else n_v + vi[0]
        for j in range(1, len(vi) - 1):
            b = vi[j] - 1 if vi[j] > 0 else n_v + vi[j]
            c = vi[j + 1] - 1 if vi[j + 1] > 0 else n_v + vi[j + 1]
            if 0 <= a < n_v and 0 <= b < n_v and 0 <= c < n_v:
                tris += [a, b, c]
    by_sh = {}
    for r in rec.get("shells") or []:
        sh = int(r.get("shell", -1))
        c = _area_color(float(r.get("area3_share") or 0.0))
        frag = "FACE_FRAGMENT_SHELL" in (r.get("flags") or [])
        by_sh[sh] = {
            "shell": sh,
            "share": r.get("area3_share"),
            "color": "#%02x%02x%02x" % c,
            # 碎壳候选按 PNG 同款标红，不能只靠色阶（图例已写明「红=上部碎壳候选」）
            "frag": frag,
            "islands": r.get("uv_islands"),
            "density": r.get("density_rel_median"),
        }
    return {
        "generated_kind": "area3d",
        "file": os.path.basename(src),
        "area_json": os.path.basename(area_json),
        "n_verts": n_v, "n_tris": len(tris) // 3, "n_faces": len(tris) // 3,
        "n_shells": n_shell,
        # 形变/接缝/UV 密度字段此读数没有，给空壳让 applyData 能复用同一几何管线；
        # 别塞假 0  severity（那会被误读成「无超线」的判据）， severity 由前端按空处理。
        "edges": [], "poses": [], "parts": [], "facing": {}, "gate_mm": None,
        "positions": P, "triangles": tris, "vertex_shell": vmap,
        "shells": [by_sh.get(i, {"shell": i, "share": 0, "color": "#273244", "frag": False})
                   for i in range(n_shell)],
        "totals": rec.get("totals") or {},
    }


def _raster(mask, x0, y0, x1, y1, x2, y2, W, H):
    """把一个 UV 三角形填进布尔 mask（像素中心采样）。"""
    xmin = max(int(math.floor(min(x0, x1, x2))), 0)
    xmax = min(int(math.ceil(max(x0, x1, x2))), W - 1)
    ymin = max(int(math.floor(min(y0, y1, y2))), 0)
    ymax = min(int(math.ceil(max(y0, y1, y2))), H - 1)
    if xmax < xmin or ymax < ymin:
        return
    xs = np.arange(xmin, xmax + 1) + 0.5
    ys = np.arange(ymin, ymax + 1) + 0.5
    X, Y = np.meshgrid(xs, ys)
    d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(d) < 1e-12:
        return
    w0 = ((y1 - y2) * (X - x2) + (x2 - x1) * (Y - y2)) / d
    w1 = ((y2 - y0) * (X - x2) + (x0 - x2) * (Y - y2)) / d
    w2 = 1.0 - w0 - w1
    inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
    mask[ymin:ymax + 1, xmin:xmax + 1] |= inside


def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return 2

    def opt(flag, default=None):
        return argv[argv.index(flag) + 1] if flag in argv else default

    src = argv[0]
    png_out = opt("--png")
    json_out = opt("--json")
    res = int(opt("--res", "2048"))
    height_cm = float(opt("--height-cm", "150"))
    label_top = int(opt("--label-top", "12"))

    verts, vts, faces = parse_obj(src)
    if not vts:
        print("没有 vt：这个文件没有 UV，先展 UV（见 .agents/skills/3d-asset-pipeline/references/g2-smart-uv.md）")
        return 1

    n_v, _coords, _fs, remap, n_weld = rigcheck_util.load_obj_faces(src)
    n_vt = len(vts)

    def norm(i, n):
        return i - 1 if i > 0 else n + i

    # ---------------- 壳（0.1mm 焊后 3D 连通块）----------------
    # 12-04 P1：唯一实现抽到 shell_of_vertices()，/api/area3d 复用——两处各算会壳号漂移。
    vmap, n_shell = shell_of_vertices(faces, remap)

    # ---------------- 岛（UV 空间连通块，坐标键口径，与 uv_peek 对齐）----------------
    # R38-F41/F47：face_meta 用**面索引**做键（dict），不用 list append ——
    # 原实现只给「有完整 vt 的面」append，三角化却按全部面 enumerate：
    # 前面夹一个无 vt 面 → 下标整体错位（合法面拿到别的面的 sh/isl，尾部还会漏），
    # 且错位后 ti 里是 None → norm(None) 抛 TypeError。dict 键对位，天然免疫。
    isl_of_face = face_uv_islands(faces, vts, n_v, n_vt, remap)
    face_meta = {k: (vmap[remap.get(faces[k][0][0], faces[k][0][0])], isl)
                 for k, isl in isl_of_face.items()}   # 面索引 k -> (shell, 岛号)
    n_island = len(set(isl_of_face.values()))

    # ---------------- 三角化 + 面积 ----------------
    P = np.array(verts, dtype=np.float64)
    tris = []  # (a,b,c, uva,uvb,uvc, shell, island)
    area3 = defaultdict(float)
    shell_uv_area = defaultdict(float)
    shell_islands = defaultdict(set)
    shell_centroid = defaultdict(lambda: [0.0, 0.0, 0.0, 0])

    for k, (vi, ti) in enumerate(faces):
        meta = face_meta.get(k)
        if meta is None:      # 无完整 vt 的面：不参与 UV 面积/岛统计（R38-F41）
            continue
        sh, isl = meta
        for j in range(1, len(vi) - 1):
            a, b, c = norm(vi[0], n_v), norm(vi[j], n_v), norm(vi[j + 1], n_v)
            ta, tb, tc = norm(ti[0], n_vt), norm(ti[j], n_vt), norm(ti[j + 1], n_vt)
            if not (0 <= ta < n_vt and 0 <= tb < n_vt and 0 <= tc < n_vt):
                continue
            p0, p1, p2 = P[a], P[b], P[c]
            ar = 0.5 * float(np.linalg.norm(np.cross(p1 - p0, p2 - p0)))
            uva, uvb, uvc = vts[ta], vts[tb], vts[tc]
            ur = 0.5 * abs((uvb[0] - uva[0]) * (uvc[1] - uva[1]) -
                            (uvc[0] - uva[0]) * (uvb[1] - uva[1]))
            tris.append((a, b, c, uva, uvb, uvc, sh, isl))
            area3[sh] += ar
            shell_uv_area[sh] += ur
            shell_islands[sh].add(isl)
            acc = shell_centroid[sh]
            for p in (p0, p1, p2):
                acc[0] += p[0]; acc[1] += p[1]; acc[2] += p[2]; acc[3] += 1

    # ---------------- 尺寸换算 ----------------
    lo, hi = P.min(axis=0), P.max(axis=0)
    extent = float((hi - lo).max()) or 1.0
    cm_per_unit = height_cm / extent
    tot3 = sum(area3.values()) or 1.0
    # R38-F42：碎壳判据原本硬编码第 3 轴当「高度」——Y-up 件（仓库 Y-up/Z-up 两套约定并存）
    # 上第 3 轴是前后向，「上部碎壳」会误标/漏标。按 part_peek 的动态 up 规则：
    # 默认 up=Y（=1），只有另一轴显著更长（>1.15×）才切换；否则 Y 是默认 up。
    ext = [float(hi[a] - lo[a]) for a in range(3)]
    up = 1
    cand = max(range(3), key=lambda a: ext[a])
    if cand != 1 and ext[cand] > ext[1] * 1.15:
        up = cand

    # ---------------- 逐壳 UV 足迹（栅格独占像素）----------------
    us = [u for u, _v in vts]
    vs = [v for _u, v in vts]
    u0, u1v = min(us), max(us)
    v0, v1v = min(vs), max(vs)
    span = max(u1v - u0, v1v - v0) or 1.0
    scale = res / span
    W = int((u1v - u0) * scale) + 1
    H = int((v1v - v0) * scale) + 1
    by_shell = defaultdict(list)
    for (a, b, c, uva, uvb, uvc, sh, isl) in tris:
        by_shell[sh].append((uva, uvb, uvc))
    shell_px = {}
    for sh, tl in by_shell.items():
        m = np.zeros((H, W), dtype=bool)
        for uva, uvb, uvc in tl:
            _raster(m, (uva[0] - u0) * scale, (uva[1] - v0) * scale,
                    (uvb[0] - u0) * scale, (uvb[1] - v0) * scale,
                    (uvc[0] - u0) * scale, (uvc[1] - v0) * scale, W, H)
        shell_px[sh] = int(m.sum())

    # ---------------- 逐壳表 + texel density ----------------
    rows = []
    for sh in range(n_shell):
        a3_cm2 = area3.get(sh, 0.0) * cm_per_unit ** 2
        foot = shell_px.get(sh, 0) / float(W * H)
        d4 = math.sqrt((4096 ** 2) * foot / a3_cm2) if a3_cm2 > 0 and foot > 0 else None
        d2 = math.sqrt((2048 ** 2) * foot / a3_cm2) if a3_cm2 > 0 and foot > 0 else None
        acc = shell_centroid.get(sh)
        cup = (acc[up] / acc[3]) if acc and acc[3] else 0.0
        rows.append({
            "shell": sh,
            "area3_cm2": round(a3_cm2, 3),
            "area3_share": round(area3.get(sh, 0.0) / tot3, 6),
            "uv_footprint_share": round(foot, 6),
            "uv_occ_area": round(shell_uv_area.get(sh, 0.0), 6),
            "uv_islands": len(shell_islands.get(sh, ())),
            "density_4k_px_per_cm": round(d4, 2) if d4 else None,
            "density_2k_px_per_cm": round(d2, 2) if d2 else None,
            "centroid_up": round(cup, 5),
        })

    vals = [r["density_4k_px_per_cm"] for r in rows if r["density_4k_px_per_cm"]]
    med = float(np.median(vals)) if vals else 1.0
    for r in rows:
        r["density_rel_median"] = round((r["density_4k_px_per_cm"] or 0) / med, 3) if med else 0.0

    up_min, up_max = float(lo[up]), float(hi[up])
    for r in rows:
        flags = []
        if r["density_rel_median"] >= 2.0:
            flags.append("OVER_ALLOCATED")
        if r["density_rel_median"] <= 0.5 and r["area3_share"] >= 0.01:
            flags.append("UNDER_ALLOCATED")
        if r["uv_islands"] >= 8 and r["area3_share"] < 0.02:
            flags.append("MANY_ISLANDS_SMALL")
        # 上部判据按动态 up 轴（R38-F42）：质心在身高 >60% 且面积 <0.5% = 碎壳候选。
        if up_max > up_min and (r["centroid_up"] - up_min) / (up_max - up_min) > 0.6 \
                and r["area3_share"] < 0.005:
            flags.append("FACE_FRAGMENT_SHELL")
        r["flags"] = flags

    rows.sort(key=lambda r: -r["area3_cm2"])

    out = {
        "tool": "uv_area_budget.py",
        "rev": TOOL_REV,
        "src_sha": rigcheck_util.sha256_of(src, short=16),
        "file": os.path.basename(src),
        "note": ("shell=0.1mm 焊后 3D 连通块；area3_share=3D 面积份额；uv_footprint_share=该壳占图集的"
                 "栅格足迹份额（镜像件各算全份）；density_rel_median=texel density 相对全件中位"
                 "（>1 优先给到像素，<1 被摊薄）；px/cm 按 height_cm 的身高假设换算，只在同假设下横比。"),
        "assumptions": {"height_cm": height_cm, "cm_per_unit": round(cm_per_unit, 6),
                        "bbox_min": [round(float(x), 4) for x in lo],
                        "bbox_max": [round(float(x), 4) for x in hi]},
        "totals": {
            "verts": n_v, "faces": len(faces), "welded_verts": n_weld,
            "shells": n_shell, "uv_islands": n_island,
            "total_area3_cm2": round(tot3 * cm_per_unit ** 2, 3),
            "atlas_px": [W, H],
        },
        "density_median_4k_px_per_cm": round(med, 2),
        "shells": rows,
    }

    if png_out:
        render_png(tris, P, rows, n_shell, png_out, label_top)

    print(json.dumps({k: out[k] for k in ("file", "totals", "density_median_4k_px_per_cm")},
                     ensure_ascii=False, indent=1))
    print("  shell   3D面积%  UV足迹%   密度rel  4K px/cm  岛数  flags")
    for r in rows[:20]:
        print("  %4d  %8.3f %8.3f %8.2f %10s %5d  %s" % (
            r["shell"], r["area3_share"] * 100, r["uv_footprint_share"] * 100,
            r["density_rel_median"], r["density_4k_px_per_cm"], r["uv_islands"],
            ",".join(r["flags"])))
    if len(rows) > 20:
        print("  … 共 %d 壳，完整表见 JSON" % len(rows))

    if json_out:
        write_json(json_out, out, indent=1)
        print("json →", json_out)
    return 0


def _views(lo, hi, span):
    """三视图：up 轴按 bbox 最大延伸猜（站立件≈身高），另两轴做 front/side。

    口径诚实：朝向轴的权威判据是 `run.py objface`（零骨架件），
    本函数只保证「渲染出来是站着的」，不做面朝判定；front/side 的左右可能互换。
    """
    ext = hi - lo
    up = int(np.argmax(ext))
    h = [a for a in (0, 1, 2) if a != up]
    names = "XYZ"
    return [
        ("front (depth=%s, up=%s)" % (names[h[0]], names[up]), h[0], h[1], up),
        ("side  (depth=%s, up=%s)" % (names[h[1]], names[up]), h[1], h[0], up),
        ("top   (depth=%s)" % names[up], up, h[0], h[1]),
    ]


# 密度/面积色阶锚点（冷→暖）。面积份额跨 ~2 个数量级，取对数映射；
# 碎壳红单独留给 FACE_FRAGMENT_SHELL，色阶里刻意不含红，避免语义撞车。
_AREA_RAMP = [(40, 92, 168), (44, 150, 190), (86, 190, 170), (214, 196, 96), (238, 148, 62)]


def _area_color(share):
    """3D 面积份额 → 色阶。share 是该壳 area3_share（0..1），对数放大尾部。"""
    s = max(0.0, min(1.0, share))
    t = math.log10(s * 100.0 + 1.0) / math.log10(101.0)  # 0→0, 0.01→.5, 1→1
    x = t * (len(_AREA_RAMP) - 1)
    i = min(int(x), len(_AREA_RAMP) - 2)
    f = x - i
    a, b = _AREA_RAMP[i], _AREA_RAMP[i + 1]
    return tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3))


def render_png(tris, P, rows, n_shell, out_png, label_top):
    """三视（沿 X / Y / Z 轴）连通件渲染 + 大件编号 + 碎壳高亮。

    2026-12-04：随机调色板换成面积份额语义色阶（原版每壳随机 RGB，粉紫乱炖无判据），
    碎壳红/编号保留；2× 超采样抗锯齿；色条图例说明颜色 = 面积份额。
    密度相对值（density_rel_median）在存量件里 58/65 都是 1.00，不适合做主色阶——
    它仍逐壳写在表格 flags 列（OVER/UNDER_ALLOCATED），图只标几何碎壳。
    """
    lo, hi = P.min(axis=0), P.max(axis=0)
    span = float((hi - lo).max()) or 1.0
    by_shell = {r["shell"]: r for r in rows}
    palette = [_area_color(by_shell[s].get("area3_share", 0.0) if s in by_shell else 0.0)
               for s in range(max(n_shell, 0))]

    frag = {r["shell"] for r in rows if "FACE_FRAGMENT_SHELL" in r["flags"]}
    labels = [r["shell"] for r in rows[:label_top]]
    # 前视用各壳质心打编号
    shells_pts = defaultdict(list)
    for (a, b, c, uva, uvb, uvc, sh, isl) in tris:
        shells_pts[sh].append(a); shells_pts[sh].append(b); shells_pts[sh].append(c)

    views = _views(lo, hi, span)
    panel = 700
    ss = 2                      # 2× 超采样：软件光栅化没有 MSAA，只能画大缩回
    foot = 92                   # 页脚：色条 + 两行说明
    W, H = panel * 3, panel + foot
    img = Image.new("RGB", (W * ss, H * ss), (18, 18, 22))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 22 * ss)
        fs = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 16 * ss)
    except Exception:
        font = ImageFont.load_default()
        fs = font
    try:  # 图例/页脚有中文，arial 没有字形 → 会画成方框；统一用 CJK 字体
        fcjk = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 15 * ss)
        fleg = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13 * ss)
    except Exception:
        fcjk = fs
        fleg = fs

    for vi, (name, dep, ua, va) in enumerate(views):
        X = (P[:, ua] - lo[ua]) / span * (panel - 40) + 20
        Y = (1.0 - (P[:, va] - lo[va]) / span) * (panel - 40) + 30
        pz = (P[:, dep] - lo[dep]) / span
        zb = np.full((panel * ss, panel * ss), -1e18)
        cb = np.zeros((panel * ss, panel * ss, 3), dtype=np.uint8)
        for (a, b, c, uva, uvb, uvc, sh, isl) in tris:
            x0, x1, x2 = [v * ss for v in (X[a], X[b], X[c])]
            y0, y1, y2 = [v * ss for v in (Y[a], Y[b], Y[c])]
            z0, z1, z2 = pz[a], pz[b], pz[c]
            xmin = max(int(math.floor(min(x0, x1, x2))), 0)
            xmax = min(int(math.ceil(max(x0, x1, x2))), panel * ss - 1)
            ymin = max(int(math.floor(min(y0, y1, y2))), 0)
            ymax = min(int(math.ceil(max(y0, y1, y2))), panel * ss - 1)
            if xmax < xmin or ymax < ymin:
                continue
            xs = np.arange(xmin, xmax + 1) + 0.5
            ys = np.arange(ymin, ymax + 1) + 0.5
            XX, YY = np.meshgrid(xs, ys)
            d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(d) < 1e-12:
                continue
            w0 = ((y1 - y2) * (XX - x2) + (x2 - x1) * (YY - y2)) / d
            w1 = ((y2 - y0) * (XX - x2) + (x0 - x2) * (YY - y2)) / d
            w2 = 1.0 - w0 - w1
            inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
            if not inside.any():
                continue
            z = w0 * z0 + w1 * z1 + w2 * z2
            sub_z = zb[ymin:ymax + 1, xmin:xmax + 1]
            hit = inside & (z > sub_z)
            if not hit.any():
                continue
            nvec = np.cross(P[b] - P[a], P[c] - P[a])
            nn = float(np.linalg.norm(nvec))
            if nn > 0:
                nvec = nvec / nn
                if nvec[dep] > 0:
                    nvec = -nvec
                lam = max(0.3, float(abs(np.dot(nvec, np.array([0.4, 0.6, 0.7])))))
            else:
                lam = 0.6
            col = (255, 70, 70) if sh in frag else (palette[sh] if sh < len(palette) else (200, 200, 200))
            sub_c = cb[ymin:ymax + 1, xmin:xmax + 1]
            sub_z[hit] = z[hit]
            sub_c[hit] = [min(255, int(cc * lam)) for cc in col]
        img.paste(Image.fromarray(cb), (vi * panel * ss, 30 * ss))
        draw.text((vi * panel * ss + 10 * ss, 6 * ss), name, fill=(230, 230, 235), font=fs)
        if vi == 0:
            for sh in labels:
                pts = shells_pts.get(sh)
                if not pts:
                    continue
                arr = P[pts]
                cx = float(arr[:, ua].mean()); cy = float(arr[:, va].mean())
                sx = (cx - lo[ua]) / span * (panel - 40) * ss + 20 * ss
                sy = (1.0 - (cy - lo[va]) / span) * (panel - 40) * ss + 30 * ss
                draw.text((sx, sy), str(sh), fill=(255, 255, 255), font=font,
                          stroke_width=2 * ss, stroke_fill=(0, 0, 0))

    # 图例：面积份额色条（对数刻度） + 两行说明
    lx, ly, lw, lh = 10 * ss, (panel + 10) * ss, 300 * ss, 10 * ss
    for i in range(lw):
        t = i / max(lw - 1, 1)
        x = t * (len(_AREA_RAMP) - 1)
        k = min(int(x), len(_AREA_RAMP) - 2)
        f = x - k
        a, b = _AREA_RAMP[k], _AREA_RAMP[k + 1]
        c = tuple(int(a[j] + (b[j] - a[j]) * f) for j in range(3))
        draw.rectangle((lx + i, ly, lx + i, ly + lh), fill=c)
    draw.rectangle((lx, ly, lx + lw, ly + lh), outline=(110, 110, 120), width=ss)
    draw.text((lx + lw + 10 * ss, ly - 2 * ss),
              "壳面积份额（对数）：小 ← → 大", fill=(205, 205, 212), font=fleg)
    draw.text((10 * ss, (panel + 28) * ss),
              "颜色 = 该壳 3D 面积份额（0.1mm 焊后连通块）；编号 = 面积最大的 %d 个壳" % label_top,
              fill=(205, 205, 212), font=fcjk)
    draw.text((10 * ss, (panel + 52) * ss),
              "红 = 上部碎壳候选（几何属性，UV 改不了）；密度过/欠分配见右侧表格 flags 列",
              fill=(205, 205, 212), font=fcjk)

    img = img.resize((W, H), Image.LANCZOS)  # 缩回原尺寸 = 抗锯齿
    img.save(out_png)
    print("png →", out_png)


if __name__ == "__main__":
    sys.exit(main())
