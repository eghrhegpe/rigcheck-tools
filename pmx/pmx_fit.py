# -*- coding: utf-8 -*-
"""pmx_fit.py — 拿 PMX 骨架当**参照模板**，量它落到别的网格上还差多少

    blender -b --factory-startup --python _rigcheck/pmx_fit.py -- <ref.pmx> <target.obj|blend>
        [--roles auto] [--json out.json] [--yaw auto|0|90|180|270] [--no-scale]

回答的问题（2026-12-11，医学生物阶段）：
  「PMX 能不能当参考骨架、直接套到别的角色的生成网格上？」
  不能靠印象答。这里把 PMX 骨位按**身高归一 + 底面贴齐 + 朝向择优**投到目标网格，
  再逐骨量到网格表面的最近距离与内外，给出「哪些骨能当模板、哪些必须逐件重定」。

口径：
  · PMX 是左手 Y-up、单位非米；转到 Blender 右手 Z-up：x→x, y→-z, z→y。
  · 尺度只用**身高比**（PMX 网格 z 跨度 → 目标网格稳健 z 跨度），不猜 cm。
  · 朝向：0/90/180/270 四档各跑一遍，取关键骨到表面距离之和最小那档，并**报出来**。
  · 对齐：横向按包围盒中心对齐，纵向底面贴齐。不做非刚性变形 —— 一旦要变形才能贴，
    这套模板就不能直接复用。
  · 内外：射线 +X 命中次数奇偶判内外（网格不闭合时该项不可信，会标 OPEN_SHELL）。

判定（只描述，不设门禁）：
  dist_pctH ≤ 2%  → FIT   骨贴着网格表面，位置可用
  2–5%            → NEAR  近似可用，摆姿时会带偏
  > 5%            → OFF   模板不能用，必须按该件重定
  inside 只作参考列：开壳/薄片/自交网格上射线奇偶会假阴（蕾娜那件闭合网格也给出一片 False）
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # 族目录：仓库根（_rigcheck/）
sys.path.insert(0, HERE)                  # 族目录：族内互引（pmx_peek）
import pmx_peek  # noqa: E402
from pathlib import Path  # noqa: E402

# 参照骨（角色无关的那批）：MMD 标准名，腿优先 D 变体（承重）再退回普通名
ROLES = {
    "hips": ("下半身",),
    "spine": ("上半身",),
    "chest": ("上半身2", "上半身"),
    "neck": ("首",),
    "head": ("頭",),
    "shoulder.L": ("左肩",), "shoulder.R": ("右肩",),
    "upper_arm.L": ("左腕",), "upper_arm.R": ("右腕",),
    "forearm.L": ("左ひじ",), "forearm.R": ("右ひじ",),
    "hand.L": ("左手首",), "hand.R": ("右手首",),
    "thigh.L": ("左足D", "左足"), "thigh.R": ("右足D", "右足"),
    "shin.L": ("左ひざD", "左ひざ"), "shin.R": ("右ひざD", "右ひざ"),
    "foot.L": ("左足首D", "左足首"), "foot.R": ("右足首D", "右足首"),
}


def load_pmx(path):
    d = pmx_peek.parse(Path(os.path.abspath(path)), detail=True)   # parse 要 Path，str 会炸在 read_bytes
    if not d.get("bones_detail"):
        raise SystemExit("PMXFIT-NO-BONES %s" % path)
    return d


def pmx_to_blender(p):
    """PMX 左手 Y-up → Blender 右手 Z-up。"""
    return Vector((p[0], -p[2], p[1]))


def pick_joints(bd):
    by_name = {}
    for b in bd:
        by_name.setdefault(b["name"], b)
    out = {}
    for role, cands in ROLES.items():
        for nm in cands:
            if nm in by_name:
                out[role] = (nm, pmx_to_blender(by_name[nm]["pos"]))
                break
    return out


def load_target(path):
    if path.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=path)
        obs = [o for o in bpy.data.objects if o.type == 'MESH']
    else:
        bpy.ops.wm.obj_import(filepath=path)
        obs = [o for o in bpy.data.objects if o.type == 'MESH']
    if not obs:
        raise SystemExit("PMXFIT-NO-MESH %s" % path)
    _TC.clear()
    for o in bpy.data.objects:
        o.select_set(o.type == 'MESH')
    bpy.context.view_layer.objects.active = obs[0]
    if len(obs) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    verts = [ob.matrix_world @ v.co for v in ob.data.vertices]
    faces = [tuple(p.vertices) for p in ob.data.polygons]
    bvh = BVHTree.FromPolygons(verts, faces, all_triangles=False)
    # 闭合性：只用一次的面边 = 边界边。不闭合时射线奇偶判内外是**不可信**的，
    # 这一项必须报出来，否则 1mm 的"inside=False"会被读成"骨在网格外"。
    use = {}
    for f in faces:
        k = len(f)
        for i in range(k):
            e = tuple(sorted((f[i], f[(i + 1) % k])))
            use[e] = use.get(e, 0) + 1
    open_edges = sum(1 for c in use.values() if c == 1)
    return ob, verts, bvh, open_edges


_TC = {}   # 目标网格的统计量缓存：40k 顶点每次 fit 都重排一遍，搜索阶段会被放大成千倍


def tstats(tverts):
    if "z" in _TC:
        return _TC
    z0, z1 = robust_range([v.z for v in tverts])
    x0, x1 = robust_range([v.x for v in tverts])
    y0, y1 = robust_range([v.y for v in tverts])

    def core_xy(vs, z_lo, z_hi, band=(0.35, 0.65)):
        lo, hi = z_lo + band[0] * (z_hi - z_lo), z_lo + band[1] * (z_hi - z_lo)
        sel = [v for v in vs if lo <= v.z <= hi] or vs
        xs = sorted(v.x for v in sel)
        ys = sorted(v.y for v in sel)
        return xs[len(xs) // 2], ys[len(ys) // 2]

    mx, my = core_xy(tverts, z0, z1)
    _TC.update(dict(z=(z0, z1), x=(x0, x1), y=(y0, y1), med=(mx, my), ver=len(tverts)))
    return _TC


def robust_range(vals, lo=0.002, hi=0.998):
    vs = sorted(vals)
    return vs[int(lo * (len(vs) - 1))], vs[int(hi * (len(vs) - 1))]


def lateral_angle(vs, z_lo, z_hi, band=(0.60, 0.85), step=1.0):
    """最宽水平方向（= 手臂轴）的角度，[0,180)。

    tripo 的网格朝向不固定（实测 0/90/180/270 都出现过），而 `yaw` 只允许 90° 整数倍时，
    一个随手转了 37° 的导出件就会被贴到最近的 90° 上，误差瞬间 20%H。
    这里直接从几何求方向，不再赌朝向。
    """
    lo = z_lo + band[0] * (z_hi - z_lo)
    hi = z_lo + band[1] * (z_hi - z_lo)
    sel = [v for v in vs if lo <= v.z <= hi] or list(vs)
    best = (0.0, 0.0)
    th = 0.0
    while th < 180.0:
        r = math.radians(th)
        c, s_ = math.cos(r), math.sin(r)
        pr = [v.x * c + v.y * s_ for v in sel]
        span = max(pr) - min(pr)
        if span > best[1]:
            best = (th, span)
        th += step
    return best[0]


def ref_forward(bd):
    """参照骨架的朝前方向（Blender 空间、单位向量）：足首 → 足先 的水平分量。

    骨位左右对称，所以把映射后的骨位拿去比距离时，yaw 与其 +180° 的残差几乎一样
    （实测 130°/310° 两档都是 0.0013）。这一项只用来判定"人是朝这边的"。
    """
    def find(pred):
        for b in bd:
            if pred(b["name"]):
                return b
        return None
    acc = Vector((0, 0, 0))
    n = 0
    for side in ("左", "右"):
        ank = find(lambda nm, sd=side: nm.startswith(sd) and "足首" in nm and "先" not in nm)
        toe = find(lambda nm, sd=side: nm.startswith(sd) and "足先" in nm)
        if ank and toe and ank.get("pos") and toe.get("pos"):
            a = pmx_to_blender(ank["pos"])
            t = pmx_to_blender(toe["pos"])
            d = Vector((t.x - a.x, t.y - a.y, 0.0))
            if d.length > 1e-6:
                acc += d.normalized()
                n += 1
    if n == 0:
        return None
    return acc.normalized() if acc.length > 1e-6 else None


def arm_axis(vs, z0, z1, band=(0.70, 0.86)):
    """水平面内的主方向角（度，[0,180)）：有手臂时就是肩线/臂轴。

    解析估计朝向，替代 36 档 × 146 次偏移搜索的硬扫。Covariance 主方向比"投影跨度取最大"
    稳得多——跨度会被一根长发/一把刀的单点拉爆（实测跨度法给出 126°，真值 37°）。
    """
    lo, hi = z0 + band[0] * (z1 - z0), z0 + band[1] * (z1 - z0)
    sel = [v for v in vs if lo <= v.z <= hi]
    if len(sel) < 50:
        sel = list(vs)
    mx = sum(v.x for v in sel) / len(sel)
    my = sum(v.y for v in sel) / len(sel)
    sxx = sxy = syy = 0.0
    for v in sel:
        dx, dy = v.x - mx, v.y - my
        sxx += dx * dx; sxy += dx * dy; syy += dy * dy
    ang = 0.5 * math.atan2(2 * sxy, sxx - syy)
    d = math.degrees(ang)
    while d < 0:
        d += 180.0
    while d >= 180.0:
        d -= 180.0
    return d


def depth_profile(vs, z0, z1, fwd, band=(0.50, 0.75), nb=17):
    """躯干带沿"朝前"方向的有符号深度分布（归一化直方图）。

    正反两档的骨位残差必然一样（左右对称），但躯干的**前后形状**不一样：胸、面部朝前，
    背与长发朝后。拿参照自己的分布做 L1 对比，比脚掌质心可靠得多。
    """
    lo, hi = z0 + band[0] * (z1 - z0), z0 + band[1] * (z1 - z0)
    sel = [v for v in vs if lo <= v.z <= hi] or list(vs)
    H = (z1 - z0) or 1.0
    pr = sorted(100.0 * (v.x * fwd.x + v.y * fwd.y) / H for v in sel)
    med = pr[len(pr) // 2]
    pr = [x - med for x in pr]      # 中位归零：两件网格的原点不同，不归零 L1 比的是偏移不是形状
    a, b = pr[int(0.02 * (len(pr) - 1))], pr[int(0.98 * (len(pr) - 1))]
    if b - a < 1e-6:
        return [0.0] * nb
    bins = [0] * nb
    for x in pr:
        k = int((x - a) / (b - a) * nb)
        bins[min(nb - 1, max(0, k))] += 1
    tot = float(sum(bins)) or 1.0
    return [c / tot for c in bins]


def prof_dist(p1, p2):
    return sum(abs(x - y) for x, y in zip(p1, p2))


def toe_cue(tverts, mapped, tz0, Ht, fwd):
    """脚尖证据：脚掌沿候选朝前方向「前伸 - 后伸」的差（单位 H）。

    脚踝在脚掌后 1/3 处，所以前伸必然大于后伸；换成候选的反向就反过来。
    用质心方向会被鞋跟体积抵消（实测两档都给负值，判据等于没有），所以用极值差。
    """
    sel = [v for v in tverts if v.z <= tz0 + 0.06 * Ht]
    if not sel:
        return 0.0
    tot, n = 0.0, 0
    for role in ("foot.L", "foot.R"):
        a = mapped.get(role)
        if a is None:
            continue
        near = [v for v in sel if Vector((v.x - a.x, v.y - a.y, 0.0)).length <= 0.15 * Ht]
        if len(near) < 20:
            continue
        pr = [(v.x - a.x) * fwd.x + (v.y - a.y) * fwd.y for v in near]
        tot += max(pr) + min(pr)          # 前伸量 - 后伸量
        n += 1
    return tot / n / Ht if n else 0.0


def make_xf(ref_verts, tverts, yaw, off):
    """与 fit 完全同一个变换，供立面残差复用（避免两处各写一遍旋转/缩放）。"""
    rx = [v[0] for v in ref_verts]
    ry = [v[1] for v in ref_verts]
    rz = [v[2] for v in ref_verts]
    st = tstats(tverts)
    tz0 = st["z"][0]
    Ht = st["z"][1] - tz0
    Hp = max(rz) - min(rz)

    def core_xy(vs, z_lo, z_hi, band=(0.35, 0.65)):
        lo, hi = z_lo + band[0] * (z_hi - z_lo), z_lo + band[1] * (z_hi - z_lo)
        sel = [v for v in vs if lo <= v.z <= hi] or vs
        xs = sorted(v.x for v in sel)
        ys = sorted(v.y for v in sel)
        return xs[len(xs) // 2], ys[len(ys) // 2]

    rxm, rym = core_xy([Vector(v) for v in ref_verts], min(rz), max(rz))
    R = Vector((rxm, rym, min(rz)))
    sc = Ht / Hp if Hp > 1e-9 else 1.0
    T = Vector((st["med"][0] + off[0] * Ht, st["med"][1] + off[1] * Ht, tz0))
    th = math.radians(yaw)
    ca, sa = math.cos(th), math.sin(th)

    def xf(p):
        q = p - R
        q = Vector((q.x * ca - q.y * sa, q.x * sa + q.y * ca, q.z))
        return Vector((q.x * sc, q.y * sc, q.z * sc)) + T
    return xf, sc, Ht


def silhouette_resid(ref_verts, tverts, bvh, yaw, off, n=2500):
    """名义半径：把参照顶点投到目标上，取最近表面距离的截断均值。

    骨位左右对称，180° 两档残差必然相等；但**躯干前后**不对称（胸/面部 vs 背与长发），
    所以拿整件参照网格的立面比骨点更有判别力——这是"同一角色"才有的免费信息。
    """
    xf, sc, Ht = make_xf(ref_verts, tverts, yaw, off)
    step = max(1, len(ref_verts) // n)
    tot, cnt = 0.0, 0
    cap = 0.06 * Ht
    for i in range(0, len(ref_verts), step):
        w = xf(ref_verts[i])
        loc, nrm, idx, dist = bvh.find_nearest(w)
        if dist is None:
            continue
        tot += min(dist, cap) / Ht
        cnt += 1
    return tot / cnt if cnt else 9.9


def _would_cycle(tab, child, par):
    """补父骨时防环：hips↔spine 互相当父的骨架比没有父骨更糟（摆骨会互相拖动）。"""
    seen = set()
    cur = par
    while cur and cur not in seen:
        if cur == child:
            return True
        seen.add(cur)
        cur = (tab.get(cur) or {}).get("parent")
    return False


def side_profile_dist(ref_verts, rz, tverts, tz, fwd_ref, yaw):
    """参照 vs 目标 在躯干带的深度剖面 L1 距离（fwd 取 yaw 旋转后的参照朝前向量）。"""
    th = math.radians(yaw)
    c, s_ = math.cos(th), math.sin(th)
    f = Vector((fwd_ref.x * c - fwd_ref.y * s_, fwd_ref.x * s_ + fwd_ref.y * c, 0.0))
    pr = depth_profile(ref_verts, rz[0], rz[1], fwd_ref)
    pt = depth_profile(tverts, tz[0], tz[1], f)
    return prof_dist(pr, pt)


def tilt_deg(vs):
    """主成分轴与 Z 的夹角：人整体被侧倾导出时这个角会很大，骨位贴合不可信，必须先报。"""
    n = len(vs)
    if n < 100:
        return 0.0
    mx = sum(v.x for v in vs) / n
    my = sum(v.y for v in vs) / n
    mz = sum(v.z for v in vs) / n
    xx = xy = xz = yy = yz = zz = 0.0
    for v in vs:
        dx, dy, dz = v.x - mx, v.y - my, v.z - mz
        xx += dx * dx; xy += dx * dy; xz += dx * dz
        yy += dy * dy; yz += dy * dz; zz += dz * dz
    # 幂迭代求最大特征向量
    vx, vy, vz = 0.0, 0.0, 1.0
    for _ in range(40):
        nx = xx * vx + xy * vy + xz * vz
        ny = xy * vx + yy * vy + yz * vz
        nz = xz * vx + yz * vy + zz * vz
        L = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        vx, vy, vz = nx / L, ny / L, nz / L
    if vz < 0:
        vz = -vz
    return math.degrees(math.acos(max(-1.0, min(1.0, vz))))


def fit(ref_verts, joints, tverts, bvh, yaw, closed=True, off=(0.0, 0.0)):
    rx = [v[0] for v in ref_verts]
    ry = [v[1] for v in ref_verts]
    rz = [v[2] for v in ref_verts]
    st = tstats(tverts)
    tz0, tz1 = st["z"]
    Hp = max(rz) - min(rz)
    Ht = tz1 - tz0

    def core_xy(vs, z_lo, z_hi, band=(0.35, 0.65)):
        lo = z_lo + band[0] * (z_hi - z_lo)
        hi = z_lo + band[1] * (z_hi - z_lo)
        sel = [v for v in vs if lo <= v.z <= hi]
        if len(sel) < 50:
            sel = vs
        xs = sorted(v.x for v in sel)
        ys = sorted(v.y for v in sel)
        return xs[len(xs) // 2], ys[len(ys) // 2]

    rx_med, ry_med = core_xy([Vector(v) for v in ref_verts], min(rz), max(rz))
    R = Vector((rx_med, ry_med, min(rz)))
    s = Ht / Hp if Hp > 1e-9 else 1.0
    tx_med, ty_med = st["med"]
    # off 以「目标身高」为单位：0.1 = 横向挪 10%H。用于在躯干带中位对不齐时（角色偏在角落、
    # 手持道具、长发偏向一侧）做一次刚性平移搜索，不改变缩放与姿态。
    T = Vector((tx_med + off[0] * Ht, ty_med + off[1] * Ht, tz0))
    th = math.radians(yaw)
    ca, sa = math.cos(th), math.sin(th)

    def xf(p):
        q = p - R
        q = Vector((q.x * ca - q.y * sa, q.x * sa + q.y * ca, q.z))
        return Vector((q.x * s, q.y * s, q.z * s)) + T

    mapped, rows = {}, []
    for role, (nm, p) in joints.items():
        w = xf(p)
        loc, nrm, idx, dist = bvh.find_nearest(w)
        # 内外：射线命中奇偶
        hits, org = 0, w.copy()
        for _ in range(32):
            r = bvh.ray_cast(org + Vector((1e-5, 0, 0)), Vector((1, 0, 0)))
            if r[0] is None:
                break
            hits += 1
            org = r[0]
        inside = (hits % 2 == 1) if closed else None
        d = dist if dist is not None else 9.9
        rows.append(dict(role=role, pmx_bone=nm, world_mm=[round(c * 1000, 1) for c in w],
                         dist_mm=round(d * 1000, 2), dist_pctH=round(100.0 * d / Ht, 2),
                         inside=inside))
        mapped[role] = w
    return s, Ht, rows, mapped


def score_rows(rows, cap=0.10):
    """评分：截断平方和（单位 %H）。截断防止一根烂骨（长袖/道具）主导对齐。"""
    tot = 0.0
    for r in rows:
        v = min(r["dist_pctH"] / 100.0, cap)
        tot += v * v
    return tot


def search_shift(ref_verts, joints, tverts, bvh, yaw, closed, span=0.12, step=0.04, fine=True):
    """粗→细两轮平移搜索。fine=False 时只跑粗网格（给全局扫朝向用）。"""
    best = None
    cands = []
    k = -span
    while k <= span + 1e-9:
        cands.append(round(k, 3)); k += step
    for dx in cands:
        for dy in cands:
            s, Ht, rows, mapped = fit(ref_verts, joints, tverts, bvh, yaw, closed, (dx, dy))
            sc = score_rows(rows)
            if best is None or sc < best[0]:
                best = (sc, (dx, dy), s, Ht, rows, mapped)
    if not fine:
        sc0, (bx, by), s_, H_, rows_, map_ = best
        return sc0, (bx, by), s_, H_, rows_, map_
    # 细搜：在粗解附近 ±step/2，步长 step/5
    sc0, (bx, by), *_ = best
    fine = step / 5.0
    for dx in [bx - step / 4 + i * fine for i in range(11)]:
        for dy in [by - step / 4 + i * fine for i in range(11)]:
            s, Ht, rows, mapped = fit(ref_verts, joints, tverts, bvh, yaw, closed, (dx, dy))
            sc = score_rows(rows)
            if sc < best[0]:
                best = (sc, (round(dx, 4), round(dy, 4)), s, Ht, rows, mapped)
    return best


def verdict(rows):
    for r in rows:
        # 定档只看距离：inside 在开壳/薄片/自交网格上不可信（射线奇偶会假阴），只作参考列
        r["verdict"] = ("FIT" if r["dist_pctH"] <= 2.0
                        else ("NEAR" if r["dist_pctH"] <= 5.0 else "OFF"))
    bad = [r["role"] for r in rows if r["verdict"] == "OFF"]
    return bad


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    ref, target = argv[0], argv[1]
    js = None
    ej = None
    fmt = "joints"          # joints | riguj（rig_from_joints 的 {bones:[{name,head,tail,parent}]} 米制规范系）
    search = True
    explicit_yaw = False
    yaws = [0, 90, 180, 270]
    i = 2
    while i < len(argv):
        if argv[i] == "--json":
            js = argv[i + 1]; i += 2; continue
        if argv[i] == "--format":
            fmt = argv[i + 1]; i += 2; continue
        if argv[i] == "--emit-joints":
            ej = argv[i + 1]; i += 2; continue
        if argv[i] == "--no-search":
            search = False; i += 1; continue
        if argv[i] == "--yaw":
            v = argv[i + 1]
            yaws = [0, 90, 180, 270] if v == "auto" else [int(v)]
            explicit_yaw = (v != "auto")
            i += 2; continue
        i += 1

    pmx = load_pmx(ref)
    joints = pick_joints(pmx["bones_detail"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ob, tverts, bvh, open_edges = load_target(target)
    closed = open_edges == 0
    if not closed:
        print("PMXFIT target OPEN_SHELL 边界边=%d → inside 列不可信（只按距离判）" % open_edges)

    best = None
    off = (0.0, 0.0)
    BEST_MAP = {}
    ref_verts = [pmx_to_blender(v) for v in pmx["verts_xyz"]]
    rz0, rz1 = min(v.z for v in ref_verts), max(v.z for v in ref_verts)
    st = tstats(tverts)
    analytic = None
    if search and not explicit_yaw:
        ref_ang = arm_axis(ref_verts, rz0, rz1)
        tgt_ang = arm_axis(tverts, st["z"][0], st["z"][1])
        base = (tgt_ang - ref_ang) % 180.0   # 把参照转到目标上：+目标的轴角（写反就差 126°，实测 19.2%H）
        analytic = base
        # 解析解只给"半圈"内的方向；正反由躯干前后剖面定，不靠硬扫
        yaws = [(base + d) % 360 for d in (-8, -6, -4, -2, 0, 2, 4, 6, 8)] + \
               [(base + 180 + d) % 360 for d in (-8, -6, -4, -2, 0, 2, 4, 6, 8)]
        print("PMXFIT 水平主方向 ref=%.1f° target=%.1f° → 基准 yaw=%.1f°（正反待剖面判定）" % (
            ref_ang, tgt_ang, base))
    for yaw in yaws:
        # 顶点也要换轴：PMX 的 Y 才是"上"，直接用原数组会让身高取成深度跨度
        if search:
            sc, off_y, s, Ht, rows, mapped = search_shift(ref_verts, joints, tverts, bvh, yaw, False)
            score = sum(r["dist_pctH"] for r in rows)
        else:
            s, Ht, rows, mapped = fit(ref_verts, joints, tverts, bvh, yaw, closed)
            off_y = (0.0, 0.0)
            score = sum(r["dist_pctH"] for r in rows)
        if best is None or score < best[0]:
            best = (score, yaw, s, Ht, rows, off_y)
            BEST_MAP = mapped
    _sc0, yaw, s, Ht, rows_best, off = best
    score = score_rows(rows_best)
    if search and analytic is not None and score > 0.004:
        print("PMXFIT 解析解残差 %.4f > 0.004，退回全局粗扫（20° 一档）" % score)
        graded = []
        for yw in range(0, 360, 20):
            sc0, off0, s0, H0, rows0, _m0 = search_shift(
                ref_verts, joints, tverts, bvh, yw, False, span=0.08, step=0.04, fine=False)
            graded.append((sc0, yw))
        graded.sort()
        for _c, yw in graded[:2]:
            for d in (-8, -4, 0, 4, 8):
                y = (yw + d) % 360
                sc1, off1, s1, H1, rows1, m1 = search_shift(ref_verts, joints, tverts, bvh, y, closed)
                if score_rows(rows1) < score:
                    score, yaw, s, Ht, rows_best, off = score_rows(rows1), y, s1, H1, rows1, off1
                    BEST_MAP = m1
    s, Ht, rows, mapped = fit(ref_verts, joints, tverts, bvh, yaw, closed, off)
    BEST_MAP = mapped

    # ---- 180° 歧义消解：骨位左右对称，正反两档残差几乎相同 ----
    fwd_ref = ref_forward(pmx["bones_detail"])
    tz0, _tz1 = robust_range([v.z for v in tverts])

    def rot_h(v, deg):
        th = math.radians(deg)
        c, s_ = math.cos(th), math.sin(th)
        return Vector((v.x * c - v.y * s_, v.x * s_ + v.y * c, 0.0))

    if fwd_ref is not None and search:
        sa = silhouette_resid(ref_verts, tverts, bvh, yaw, off)
        opp = (yaw + 180) % 360
        sc_b, off_b, s_b, H_b, rows_b, _m_b = search_shift(
            ref_verts, joints, tverts, bvh, opp, closed)
        s_b, H_b, rows_b, mapped_b = fit(ref_verts, joints, tverts, bvh, opp, closed, off_b)
        sb = silhouette_resid(ref_verts, tverts, bvh, opp, off_b)
        print("PMXFIT 正反判定 yaw=%d score=%.4f | 立面=%.4fH || yaw=%d score=%.4f | 立面=%.4fH" % (
            yaw, score, sa, opp, sc_b, sb))
        gain = abs(sa - sb)
        if sb < sa - 0.002 and sc_b <= max(score * 3.0, 0.002):
            yaw, s, Ht, rows, mapped, off = opp, s_b, H_b, rows_b, mapped_b, off_b
            score = sc_b
            BEST_MAP = mapped
            print("PMXFIT 采用 yaw=%d（躯干前后剖面更接近参照，反档被否）" % yaw)
        if gain < 0.004:
            print("PMXFIT YAW-AMBIGUOUS 立面证据弱（Δ=%.4fH），朝向需人工确认" % gain)
    td = tilt_deg(tverts)
    if td > 10.0:
        print("PMXFIT TILTED %.1f° 主成分轴与竖直偏离过大：这份网格是侧倾导出的，骨位贴合不可信，先拉直再谈对齐" % td)
    bad = verdict(rows)
    ok = sum(1 for r in rows if r["verdict"] == "FIT")
    print("PMXFIT ref=%s target=%s scale=%.4f yaw=%d shift=(%+.3f,%+.3f)H H=%.1fmm" % (
        os.path.basename(ref)[:26], os.path.basename(target)[:26], s, yaw, off[0], off[1], Ht * 1000))
    for r in rows:
        print("PMXFIT %-12s %-14s d=%6.1fmm %5.2f%%H inside=%-5s %s" % (
            r["role"], r["pmx_bone"], r["dist_mm"], r["dist_pctH"], r["inside"], r["verdict"]))
    print("PMXFIT verdict FIT=%d/%d mean=%.2f%%H worst=%.2f%%H bad=%s" % (
        ok, len(rows), score / len(rows), max(r["dist_pctH"] for r in rows), ",".join(bad) or "-"))
    if js:
        open(js, "w", encoding="utf-8").write(json.dumps(dict(ref=ref, target=target, yaw=yaw, scale=s, shift=off,
                                            H_mm=round(Ht * 1000, 2), rows=rows,
                                            fit=ok, total=len(rows), bad=bad,
                                            open_edges=open_edges),
                                       ensure_ascii=False, indent=1))
        print("PMXFIT json -> " + js)
    if ej:
        # 输出给 rig_stub 的关节表：位置取映射后的世界坐标(mm)，尾巴取 PMX 的 tail（索引优先）
        by_name = {}
        for b in pmx["bones_detail"]:
            by_name.setdefault(b["name"], b)
        names = sorted(by_name)
        idx_of = {}
        for i_, bb in enumerate(pmx["bones_detail"]):
            idx_of.setdefault(bb["name"], i_)
        out = {"source": ref, "target": target, "yaw": yaw, "scale": s, "shift": list(off),
               "H_mm": round(Ht * 1000, 2), "joints": {}}
        for role, (nm, _p) in joints.items():
            b = by_name[nm]
            head = BEST_MAP[role]
            if b.get("tail_index") is not None and 0 <= b["tail_index"] < len(pmx["bones_detail"]):
                tp = pmx_to_blender(pmx["bones_detail"][b["tail_index"]]["pos"])
            elif b.get("tail_offset"):
                tp = pmx_to_blender([b["pos"][i] + b["tail_offset"][i] for i in range(3)])
            else:
                tp = None
            # 与 fit 内部同一个变换（缩放/旋转/平移），这里按 head→tail 的相对方向复用
            if tp is not None:
                cur = pmx_to_blender(b["pos"])
                d = Vector(((tp - cur).x, (tp - cur).y, 0.0))
                th2 = math.radians(yaw)
                ca2, sa2 = math.cos(th2), math.sin(th2)
                dd = Vector((d.x * ca2 - d.y * sa2, d.x * sa2 + d.y * ca2, 0.0)) * s
                tail = head + dd
            else:
                tail = head + Vector((0, 0, 0.04 * Ht))
            par = None
            pid = b.get("parent")
            if pid is not None and 0 <= pid < len(pmx["bones_detail"]):
                pnm = pmx["bones_detail"][pid]["name"]
                for role2, (nm2, _p2) in joints.items():
                    if role2 != role and nm2 == pnm:
                        par = role2
                        break
            _heads_tails = out["joints"]
            out["joints"][role] = {"head_mm": [round(c * 1000, 2) for c in head],
                                   "tail_mm": [round(c * 1000, 2) for c in tail],
                                   "pmx_bone": nm, "parent": par}
        # 19 个角色骨的父子关系本来就是固定的。PMX 的 parent 常指到 ROLES 之外的中继骨
        # （腕捩 / 下半身D / 足D 中间节），拿几何去全局猜会产出手臂挂到对侧、hips 挂到 chest
        # 这种环/错挂。所以：PMX 能解到角色骨就用它，解不到就用这张固定表兜底。
        CANON = {"spine": "hips", "chest": "spine", "neck": "chest", "head": "neck",
                 "shoulder.L": "chest", "shoulder.R": "chest",
                 "upper_arm.L": "shoulder.L", "upper_arm.R": "shoulder.R",
                 "forearm.L": "upper_arm.L", "forearm.R": "upper_arm.R",
                 "hand.L": "forearm.L", "hand.R": "forearm.R",
                 "thigh.L": "hips", "thigh.R": "hips",
                 "shin.L": "thigh.L", "shin.R": "thigh.R",
                 "foot.L": "shin.L", "foot.R": "shin.R"}
        for role in out["joints"]:
            j = out["joints"][role]
            if j["parent"]:
                continue
            if CANON.get(role):
                j["parent"] = CANON[role]
                j["parent_src"] = "canonical"
        # 骨长必须由结构派生：MMD 的 下半身/頭 尾巴只是方向短桩（hips 15.9mm、head 5.1mm），
        # 按 0.6×段长 算影响半径会整段失效。规则：单子取子头；多子取子头均值；叶骨按方向延到 5%H。
        Hm = Ht * 1000.0
        kids = {}
        for role, j in out["joints"].items():
            if j["parent"]:
                kids.setdefault(j["parent"], []).append(role)
        for role, j in out["joints"].items():
            h = Vector(j["head_mm"])
            ch = kids.get(role, [])
            newt = None
            if len(ch) == 1:
                newt = Vector(out["joints"][ch[0]]["head_mm"])
            elif len(ch) > 1:
                v = Vector((0, 0, 0))
                for c in ch:
                    v += Vector(out["joints"][c]["head_mm"])
                newt = v / len(ch)
            if newt is not None and (newt - h).length > 2.0:
                j["tail_mm"] = [round(c, 2) for c in newt]
                j["tail_src"] = "child(" + "|".join(ch) + ")"
                continue
            t = Vector(j["tail_mm"])
            if (t - h).length < 0.04 * Hm:
                d = t - h
                if d.length < 1e-6:
                    d = Vector((0, 0, 1))
                d.normalize()
                j["tail_mm"] = [round(c, 2) for c in (h + d * 0.05 * Hm)]
                j["tail_src"] = "extend_leaf"
        # 轴与左右符号必须写进产物：只给坐标不给轴声明，跨工具落地会整体错 90°
        # （本轮实测：L 落到 -x，对方的 bindlab 报 97.33% 未加权、bone_cover 报 8 根 EXPOSED）
        t_ang = arm_axis(tverts, st["z"][0], st["z"][1])
        lat_ax = "y" if 45.0 < t_ang < 135.0 else "x"
        dep_ax = "x" if lat_ax == "y" else "y"
        jl, jr = out["joints"].get("shoulder.L"), out["joints"].get("shoulder.R")
        hL = jl["head_mm"] if jl else None
        hR = jr["head_mm"] if jr else None
        li = 1 if lat_ax == "y" else 0
        lsign = "+" if (hL and hR and hL[li] >= hR[li]) else "-"
        out["axes"] = {"up": "z", "lat": lat_ax, "dep": dep_ax,
                       "l_axis_sign": lsign + lat_ax,
                       "note": "本件世界系（未旋转）；riguj 格式会自动转到规范系（lat=+X、L=+X）"}
        out["H_mm"] = round(Ht * 1000, 2)
        if fmt == "riguj":
            DEF = {"hips": "DEF-spine", "spine": "DEF-spine.001", "chest": "DEF-spine.002",
                   "neck": "DEF-spine.003", "head": "DEF-spine.004",
                   "shoulder.L": "DEF-shoulder.L", "shoulder.R": "DEF-shoulder.R",
                   "upper_arm.L": "DEF-upper_arm.L", "upper_arm.R": "DEF-upper_arm.R",
                   "forearm.L": "DEF-forearm.L", "forearm.R": "DEF-forearm.R",
                   "hand.L": "DEF-hand.L", "hand.R": "DEF-hand.R",
                   "thigh.L": "DEF-thigh.L", "thigh.R": "DEF-thigh.R",
                   "shin.L": "DEF-shin.L", "shin.R": "DEF-shin.R",
                   "foot.L": "DEF-foot.L", "foot.R": "DEF-foot.R"}
            base = 0.0 if lat_ax == "x" else 90.0
            th0 = -base if lsign == "+" else -base + 180.0
            cc, ss = math.cos(math.radians(th0)), math.sin(math.radians(th0))

            def to_canon(p):
                x, y, z = p[0] / 1000.0, p[1] / 1000.0, p[2] / 1000.0
                return [round(x * cc - y * ss, 6), round(x * ss + y * cc, 6), round(z, 6)]

            order, seen = [], set()

            def walk(r):
                if r in seen or r not in out["joints"]:
                    return
                par = out["joints"][r].get("parent")
                if par:
                    walk(par)
                seen.add(r)
                order.append(r)
            for r in out["joints"]:
                walk(r)
            bones = [{"name": DEF[r], "head": to_canon(out["joints"][r]["head_mm"]),
                      "tail": to_canon(out["joints"][r]["tail_mm"]),
                      "parent": DEF[out["joints"][r]["parent"]] if out["joints"][r].get("parent") else None}
                     for r in order]
            payload = {"rev": 1, "src": os.path.basename(ref),
                       "note": "规范系 up=+Z lat=+X 朝前=-Y，单位米，父先于子（rig_from_joints 契约）",
                       "axes": {"up": "z", "lat": "x", "dep": "y", "l_axis_sign": "+x"},
                       "bones": bones}
            open(ej, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=1))
            print("PMXFIT emit-joints(riguj) -> %s (%d bones, 规范系)" % (ej, len(bones)))
        else:
            open(ej, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1))
            print("PMXFIT emit-joints -> %s (%d joints, 本件世界系)" % (ej, len(out["joints"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
