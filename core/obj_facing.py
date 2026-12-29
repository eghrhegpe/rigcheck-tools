# AI生成
"""obj_facing.py — 无骨架白模 OBJ 的几何朝向判据（补 facing.py 覆盖不到的进门侧）

为什么存在（2026-12-01 缺口复核）：
  `facing.py` 的判据是「脚踝→脚趾**骨**的水平位移」，用法行虽写了 `<glb|blend|obj>`，
  但 `analyze_scene()` 第一行就要求场景里有 ARMATURE → 生成件 OBJ（零骨架）传进去
  只会得到「判不出」。于是白模进门侧的朝向仍然靠假定（`mesh_render.py` 注释写死
  「正面朝 +X（实测）」），而 AGENTS.md 明令「别在任何渲染/比对脚本里硬编码朝向」。

判据（纯几何，不开 Blender，不碰骨骼）：
  1. **up 轴** = 包围盒最长轴（站姿人形 = 身高轴）；打印三轴 span 供复核。
  2. **左右轴** = 镜像对称度最高的水平法向：在水平面内扫 θ，把点云体素化后与
     「沿 n(θ) 镜像」的自身求 IoU，取最高分。矢状面即垂直于该轴。
  3. **前向符号** 两条独立几何线索，一致才给 HIGH：
     C1 头部带（z ≥ 0.85H）重心沿前后轴的偏移——垂发堆在脑后 → 质心偏**后**；
     C2 躯干前后凸出峰差——以腰带（0.55–0.65H）中面为基准，比较胸带前凸与
        臀带后凸（臀 + 披发）谁更出。
     **故意不用脚部几何**（AGENTS：「朝向别靠眼睛、别靠脚部几何」），也不用手。
  4. 两条不一致 / C1 强度不足（短发或光头件）→ `verdict=AMBIGUOUS`，
     只给两个候选，让调用方去目检（`mesh_render.py` 出前后两图）或绑骨后用
     `facing.py` 的骨架读数复核。工具**不猜**。

口径边界（写死在输出里，别越界使用）：
  - 这是**网格自身坐标系**的答案。导入 Blender 若带 up 轴转换，轴标签会跟着变，
    要 Blender 场景口径就 `--in-blender`（同算法跑在导入变换之后的世界坐标上）。
  - IoU 低（<0.60）= 姿态本身不对称（抬手/侧身/单肩包），此时左右轴都不可信，
    输出 `LOW` 并保留候选，不做闸门判据。

用法：
  python _rigcheck/obj_facing.py x.obj|x.glb           # 人读（GLB 走纯 Python 读 POSITION+node 世界矩阵）
  python _rigcheck/obj_facing.py x.obj|x.glb --json    # 机读（一行 JSON）
  python _rigcheck/obj_facing.py x.obj --keep-all      # 不裁碎壳（整云口径）
  blender -b --factory-startup --python _rigcheck/obj_facing.py -- x.obj --json --in-blender
"""

import os as _os, sys as _sys
_RC_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RC_ROOT not in _sys.path:
    _sys.path.insert(0, _RC_ROOT)
from core.blender_path import blender_argv  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from proc_io import run_capture  # noqa: E402
from riglib import in_blender  # noqa: E402
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))  # core/：blender 子进程跑这里的 obj_facing.py

from rigcheck_util import ensure_utf8_stdio, load_obj_faces, uf_find  # noqa: E402

AXIS_NAME = {0: "X", 1: "Y", 2: "Z"}
IOU_OK = 0.55          # 镜像体素 IoU 峰值：轴可信度 HIGH 线（阈值来自 docs/184 实测表）
IOU_MID = 0.42         # 只到 MEDIUM
CONTRAST_OK = 2.5      # 峰值/谷值：判「这件到底有没有矢状面」，比绝对 IoU 抗采样噪声
CONTRAST_MID = 1.8
HEAD_BAND = 0.85       # C1 头部带下沿（占身高比）
CHEST_BAND = (0.66, 0.80)
WAIST_BAND = (0.55, 0.65)
HIP_BAND = (0.42, 0.60)
C1_STRENGTH_MIN = 0.30  # 头部带 |质心偏移| / 该带前后半宽 —— 低于它说明发量不主导
S1_BANDS = ((0.80, 0.88), (0.88, 1.00), (0.28, 0.42))  # 头顶/头全 + 大腿（后披发覆盖带）
S1_OK = 0.45         # 三带一致且最弱带差距 ≥45% → 符号 HIGH
S1_MID = 0.20        # 多数一致且中位差距 ≥20% → MEDIUM


def _cloud_from_topo(topo):
    """从 mesh_topology.Topology 还原 load_cloud(weld=True) 的同一份点云+面。

    不重新读 OBJ；reps 与焊后点序必须与 load_cloud 完全一致（按原始顶点序升序）。
    """
    nv = topo.nv
    coords = topo.coords
    remap = topo.remap
    ordered = [i for i in range(1, nv + 1) if remap[i] == i]
    reps = {j: i for i, j in enumerate(ordered)}
    P = np.empty((len(ordered), 3), dtype=np.float64)
    root_ids = {}
    ids = np.empty(len(ordered), dtype=np.int64)
    for i, j in enumerate(ordered):
        P[i] = coords[j - 1]
        root = uf_find(topo.wparent, j)
        ids[i] = root_ids.setdefault(root, len(root_ids))
    wf = []
    for idx in topo.faces:
        row = [reps[remap[v]] for v in idx]
        if len(set(row)) == len(row):          # 退化面（焊接后自交）不进拓扑
            wf.append(row)
    # _comp_ids 私有缓存：load_cloud 的第 3 项会并入对外 cloud 读数，analyze 会先摘掉。
    return P, wf, {"raw_nv": nv, "weld_nv": len(reps), "faces": len(wf),
                   "faces_dropped": len(topo.faces) - len(wf),
                   "_comp_ids": (ids, len(root_ids))}


def load_cloud(path, weld=True, topo=None):
    """OBJ → 点云 (n,3) + 面索引（0-based）。`weld=True` = 按 0.1mm 量化合并重合顶点。

    为什么默认焊（2026-12-01 实测）：未焊时「最大壳」只占 11–23% 顶点（丛雨 852 块、
    芳乃 929–1,073 块），拿它当本体 → 身高读成 0.64m、对称面拟合废掉。焊后本体才是主壳。
    **只是分析用的坐标去重，不改交付件拓扑**（AGENTS：已绑权重的件禁止焊）。
    """
    if topo is not None and weld:
        return _cloud_from_topo(topo)
    nv, (xs, ys, zs), faces, remap, weld_nv = load_obj_faces(path)
    if not weld:
        P = np.stack([np.asarray(xs, dtype=np.float64),
                      np.asarray(ys, dtype=np.float64),
                      np.asarray(zs, dtype=np.float64)], 1)
        return P, [[v - 1 for v in idx] for idx in faces], {"raw_nv": nv, "weld_nv": nv}
    reps = {}
    for i in range(1, nv + 1):
        if remap[i] == i:
            reps[i] = len(reps)
    P = np.empty((len(reps), 3), dtype=np.float64)
    for i, j in enumerate(sorted(reps)):
        P[i] = (xs[j - 1], ys[j - 1], zs[j - 1])
    wf = []
    for idx in faces:
        row = [reps[remap[v]] for v in idx]
        if len(set(row)) == len(row):          # 退化面（焊接后自交）不进拓扑
            wf.append(row)
    return P, wf, {"raw_nv": nv, "weld_nv": len(reps), "faces": len(wf),
                   "faces_dropped": len(faces) - len(wf)}


def load_glb_cloud(path, weld=True):
    """GLB → 点云 + 面（纯 Python，含 node 世界变换；.gltf 外部 bin 不支持→抛清晰错误）。

    与 load_cloud(OBJ) 同契约（点云 + 0-based 面 + 焊读数）。之前默认路径只读 OBJ 文本，
    传 .glb 会落到「本体点太少」静默判不出（2026-12-01 复核）——这里补上二进制 GLB 读取，
    复用 glbchunk 的 accessor/node 世界矩阵（拆件各带变换，必须按世界坐标对齐）。

    2026-12-03 收口：读面逻辑单源到 glbchunk.mesh_cloud（require_tri=True）。
    ⚠️ 口径说明：旧实现**不检查 primitive mode**（只查 POSITION 存在），收窄到
    require_tri=True 后，源里若有 mode != 4 的 primitive 会被静默跳过——对拍验收可抓住，
    若真出现差异按「mode 检查口径收窄」上报、不掩盖。
    0-based 面直接用（mesh_cloud 出 0-based）。焊接仍在本文件跑（qmap/remap 内联循环，
    与 rigcheck_util.weld_remap 同口径的 round(...,4) 量化，但消费形态是 numpy 数组，
    保持原样不换——行为逐位不变）。
    """
    if path.lower().endswith(".gltf") and not path.lower().endswith(".glb"):
        raise ValueError("纯 Python 只读 .glb（.gltf + 外部 .bin 请用 --in-blender）")
    from core.glbchunk import mesh_cloud as _mesh_cloud
    raw_nv, (xs, ys, zs), faces = _mesh_cloud(path, require_tri=True)
    verts = [(xs[i], ys[i], zs[i]) for i in range(raw_nv)]
    if not verts:
        raise ValueError("GLB 里没有可读的 POSITION")
    P = np.asarray(verts, dtype=np.float64)
    raw_nv = len(P)
    if not weld:
        return P, faces, {"raw_nv": raw_nv, "weld_nv": raw_nv}
    qmap, reps = {}, []
    remap = np.empty(raw_nv, dtype=np.int64)
    for i in range(raw_nv):
        key = (round(float(P[i, 0]), 4), round(float(P[i, 1]), 4), round(float(P[i, 2]), 4))
        if key in qmap:
            remap[i] = qmap[key]
        else:
            qmap[key] = len(reps)
            remap[i] = qmap[key]
            reps.append(i)
    Pw = P[reps]
    wf = []
    for tri in faces:
        a, b, c = int(remap[tri[0]]), int(remap[tri[1]]), int(remap[tri[2]])
        if len({a, b, c}) == 3:              # 焊接后退化面不进拓扑（同 OBJ 路径）
            wf.append([a, b, c])
    return Pw, wf, {"raw_nv": raw_nv, "weld_nv": len(reps), "faces": len(wf),
                    "faces_dropped": len(faces) - len(wf)}


def _comp_ids(P, faces):
    edges = set()
    for idx in faces:
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            if a != b:
                edges.add((a, b) if a < b else (b, a))
    from rigcheck_util import components
    return components(len(P), edges)


def stray_mask(P, faces, size_pct=0.5, dist_factor=0.6, comp_ids=None):
    """返回 (keep 全长度 bool, 读数)：剔掉「又小又远」的碎屑壳，保留贴在身上的小壳。

    为什么不用最大壳（2026-12-01 实测推翻自己）：和服/长发件焊后仍只有 42 块，
    而**最大壳只占 21–29% 顶点**（躯干+头和发、袖、裙各自成壳），拿它当本体 →
    身高读成 0.54~0.64m、矢状面拟合废掉。人物件的正确口径是「整件减去飞出去的小碎片」。
    返回 mask 而不是子数组：面索引必须继续指向原始顶点表（joint_loops 靠它数环）。
    """
    ids, ncomp = comp_ids if comp_ids is not None else _comp_ids(P, faces)
    counts = np.bincount(ids, minlength=ncomp)
    cen = np.zeros((ncomp, 3))
    for d in range(3):
        cen[:, d] = np.bincount(ids, weights=P[:, d], minlength=ncomp)
    with np.errstate(invalid="ignore", divide="ignore"):
        cen /= counts[:, None]
    lo = np.percentile(P, 5, axis=0)
    hi = np.percentile(P, 95, axis=0)
    core = float((hi - lo).max()) or 1.0
    mean = P.mean(0)
    drop_comp = np.zeros(ncomp, dtype=bool)
    for c in range(ncomp):
        if counts[c] >= size_pct / 100.0 * len(P):
            continue
        if np.linalg.norm(cen[c] - mean) > dist_factor * core:
            drop_comp[c] = True
    keep = ~drop_comp[ids]
    return keep, {"comps": int(ncomp), "stray_comps": int(drop_comp.sum()),
                  "stray_pts": int((~keep).sum()),
                  "pts_kept_pct": round(100.0 * keep.sum() / len(P), 1)}


def up_frame(P):
    """up 轴 = 最长包围盒轴；返回 (up_idx, 水平两轴索引, 身高 H, extents)。"""
    ext = P.max(0) - P.min(0)
    up = int(np.argmax(ext))
    hor = [i for i in range(3) if i != up]
    return up, hor, float(ext[up]), ext


def _thin(P, cap):
    """按整数步长抽稀，结果可能**少于** cap；这是镜像判据的采样口径，不是精确配额。

    不改成 np.linspace(cap)：2026-12-06 在 98 件上对拍，真 cap 会让所有件的
    mirror_iou 系统性升高（20k→26k 点，体素占用更满），10 件 verdict 翻转；
    阈值是按当前抽稀密度标定的，换采样必须先重标阈值。
    """
    return P if len(P) <= cap else P[:: len(P) // cap + 1][:cap]


def _iou_mirror(Pc, n, p, upv, cell, off=0.0):
    """沿法向 n 镜像（镜像面过 Pc 原点 + off·n）后与自身的体素 IoU。

    坑（2026-12-01 首测 IoU 只有 0.019 抓到）：**不能**在量化后的索引上直接翻
    `dims[0]-1-i0`——那是绕「包围盒中点」镜像，而我们要的是绕「质心平面」镜像；
    两者差多远恰好取决于件的左右不对称程度，于是判据自己骗自己。
    正确做法：先取投影 u，再用同一 base 把 u 与 -u 各自量化（两侧都非负）。
    """
    d0, d1, d2 = np.asarray(n), np.asarray(p), np.asarray(upv)
    Q = Pc - off * d0
    u, v, w = Q @ d0, Q @ d1, Q @ d2
    base = max(float(u.max()), float(-u.min()))
    i0 = np.floor((u + base) / cell).astype(np.int64)
    i0m = np.floor((-u + base) / cell).astype(np.int64)
    i1 = np.floor((v - v.min()) / cell).astype(np.int64)
    i2 = np.floor((w - w.min()) / cell).astype(np.int64)
    n0 = int(max(i0.max(), i0m.max())) + 1
    n1 = int(i1.max()) + 1
    n2 = int(i2.max()) + 1
    keys = (i0 * n1 + i1) * n2 + i2
    mirror = (i0m * n1 + i1) * n2 + i2
    # 稠密占用与 np.unique(keys) 的集合语义完全一致，但省掉每轮排序；
    # 98 件实测体素网格最大 76x60x65（29.6 万），比点集去重快约一倍。
    # 极端长条件回退到稀疏集合，避免 n0*n1*n2 爆内存。
    size = n0 * n1 * n2
    if size <= 8_000_000:
        occ = np.zeros(size, dtype=bool)
        occ_m = np.zeros(size, dtype=bool)
        occ[keys] = True
        occ_m[mirror] = True
        na = int(np.count_nonzero(occ))
        nb = int(np.count_nonzero(occ_m))
        inter = int(np.count_nonzero(occ & occ_m))
        return float(inter) / float(na + nb - inter)
    a = np.unique(keys)
    b = np.unique(mirror)
    inter = int(np.intersect1d(a, b, assume_unique=True).size)
    return float(inter) / float(a.size + b.size - inter)


def mirror_fit(P, up, hor, H, cell_div=64):
    """扫水平角找镜像对称度最高的法向 → 左右轴；前后轴 = 与之垂直的水平方向。

    读数口径（别只盯绝对值）：白模是**表面采样**，镜像后点落进相邻体素的抖动会把
    IoU 整体压低，所以判「有没有矢状面」要看**峰值/谷值对比度** `iou_contrast`，
    而不是 IoU 本身。对比度 ≈1 = 这件东西根本没有左右对称（侧身/抬手/单肩带）。
    """
    Ps = _thin(P, 26000)
    c = Ps.mean(0)
    Pc = Ps - c
    e_a = np.zeros(3); e_a[hor[0]] = 1.0
    e_b = np.zeros(3); e_b[hor[1]] = 1.0
    e_up = np.zeros(3); e_up[up] = 1.0
    cell = H / float(cell_div)

    def score(theta, off):
        n = np.cos(theta) * e_a + np.sin(theta) * e_b
        p = -np.sin(theta) * e_a + np.cos(theta) * e_b
        return _iou_mirror(Pc, n, p, e_up, cell, off)

    deg = np.arange(0.0, 180.0, 2.0)
    curve = [score(np.deg2rad(d), 0.0) for d in deg]
    best = int(np.argmax(curve))
    fine = np.linspace(max(0.0, deg[best] - 1.9), min(179.9, deg[best] + 1.9), 10)
    curve2 = [score(np.deg2rad(d), 0.0) for d in fine]
    theta = float(np.deg2rad(fine[int(np.argmax(curve2))]))
    iou = float(max(curve2))
    # 镜像面平移：非对称姿态时质心不在中面上，扫 ±3%H
    offs = np.linspace(-0.03 * H, 0.03 * H, 7)
    sc3 = [score(theta, o) for o in offs]
    k = int(np.argmax(sc3))
    off = float(offs[k]) if sc3[k] > iou else 0.0
    iou = max(iou, float(sc3[k]))
    n_lr = np.cos(theta) * e_a + np.sin(theta) * e_b
    f_fb = -np.sin(theta) * e_a + np.cos(theta) * e_b
    return {"lr_axis": n_lr, "fb_axis": f_fb, "theta_deg": float(np.rad2deg(theta)),
            "iou": iou, "iou_worst": float(min(curve)), "iou_med": float(np.median(curve)),
            "iou_contrast": round(iou / max(min(curve), 1e-6), 2),
            "cell_mm": round(cell * 1000, 2),
            "plane_off": off, "center": c + off * n_lr}


def _snap(v, hor):
    """水平单位向量 → 最贴近的文件轴标签 + 与该轴的偏离角（这件到底正不正）。"""
    comps = {AXIS_NAME[i]: float(v[i]) for i in hor}
    name = max(comps, key=lambda k: abs(comps[k]))
    other = [k for k in comps if k != name][0]
    dev = float(np.degrees(np.arctan2(abs(comps[other]), abs(comps[name]))))
    return f"{'+' if comps[name] >= 0 else '-'}{name}", round(dev, 1)


def sign_cues(P, center, lr, fb, up, H):
    """S1「后披发」主判据 + C1/C2 参考读数。

    S1 口径（2026-12-01 六件实测选出，数字表见 docs/184）：
      取头部两带（0.80–0.88H、0.88–1.00H）与大腿带（0.28–0.42H），每带算
      「+fb 侧凸出 p98」与「−fb 侧凸出 p98」（基准 = 该带 fb 中位数），
      **凸出较小的一侧判为正面**——长发/和服件的背面被披发盖成一整块壳，
      正面露脸露腿，轮廓更平。三带投票 + 强度分档。

    被实测推翻、只留作参考的两条（不参与判定）：
      C1 头部带质心偏移——丛雨指反（刘海 + 头顶蝴蝶结把质心拉到脸侧）；
      C2 胸凸 vs 臀凸——和服前腰大蝴蝶结把它顶成反号（丛雨 0.42–0.55H 差 −52.6mm）。
    """
    u = (P - center) @ lr
    f = (P - center) @ fb
    z = P[:, up] - P[:, up].min()

    def peaks(lo, hi):
        m = (z >= lo * H) & (z < hi * H)
        if int(m.sum()) < 60:
            return None
        ref = float(np.median(f[m]))
        fp = float(np.percentile(f[m] - ref, 98)) * 1000.0
        bp = float(np.percentile(ref - f[m], 98)) * 1000.0
        d = 1 if fp < bp else -1                      # 更平的那侧 = 正面
        s = abs(fp - bp) / max(abs(fp), abs(bp), 1e-6)
        return {"band": f"{lo:.2f}-{hi:.2f}H", "n": int(m.sum()), "plus_mm": round(fp, 1),
                "minus_mm": round(bp, 1), "front": "fb+" if d > 0 else "fb-", "strength": round(s, 3),
                "dir": d}

    got = [peaks(*b) for b in S1_BANDS]
    rows = [x for x in got if x]
    miss = [f"{lo:.2f}-{hi:.2f}H" for (lo, hi), x in zip(S1_BANDS, got) if x is None]
    if len(rows) < 2:
        s1 = {"dir": 0, "strength": 0.0, "conf": "LOW", "bands": rows,
              "note": f"可用带不足（缺 {miss}）"}
    else:
        plus = sum(1 for x in rows if x["dir"] > 0)
        minus = len(rows) - plus
        d = 1 if plus > minus else (-1 if minus > plus else 0)
        agree = [x["strength"] for x in rows if x["dir"] == d] or [0.0]
        strength = min(agree) if len(agree) == len(rows) else float(np.median(agree))
        unanimous = (len(agree) == len(rows))
        conf = ("HIGH" if unanimous and strength >= S1_OK else
                "MEDIUM" if d and strength >= S1_MID else "LOW")
        s1 = {"dir": d, "strength": round(float(strength), 3), "conf": conf,
              "vote": f"{plus}+/{minus}-", "unanimous": unanimous, "bands": rows,
              "note": f"缺带 {miss}" if miss else ""}

    head = z >= HEAD_BAND * H
    m = float(f[head].mean()) if head.sum() > 50 else 0.0
    half = float((f[head].max() - f[head].min()) / 2.0) if head.sum() > 50 else 1.0
    c1 = {"band": f"z>={HEAD_BAND}H", "n": int(head.sum()),
          "fb_centroid_mm": round(m * 1000, 1), "strength": round(abs(m) / (half or 1.0), 3),
          "front": ("fb-" if m > 0 else "fb+") if head.sum() > 50 else "-",
          "role": "参考（2026-12-01 丛雨实测指反，已退出判定）"}

    torso = (z >= HIP_BAND[0] * H) & (z < CHEST_BAND[1] * H)
    chest = (z >= CHEST_BAND[0] * H) & (z < CHEST_BAND[1] * H)
    hip = (z >= HIP_BAND[0] * H) & (z < WAIST_BAND[1] * H)
    ref = float(np.median(f[torso])) if torso.sum() > 200 else 0.0
    fp = float(np.percentile(f[chest] - ref, 98)) * 1000 if chest.sum() > 50 else 0.0
    bp = float(np.percentile(ref - f[hip], 98)) * 1000 if hip.sum() > 50 else 0.0
    c2 = {"chest_peak_mm": round(fp, 1), "hip_peak_mm": round(bp, 1),
          "front": "fb+" if fp >= bp else "fb-",
          "role": "参考（和服前腰蝴蝶结会顶成反号，已退出判定）"}
    return {"s1": s1, "c1": c1, "c2": c2,
            "span_lr": float(u.max() - u.min()), "span_fb": float(f.max() - f.min())}


def decide(P, up, hor, H, fit, cues):
    """把几何读数收敛成一个不撒谎的结论：轴可信度与符号可信度分开报，不互相掩盖。"""
    s1 = cues["s1"]
    d = s1["dir"]
    fb = fit["fb_axis"] * (d if d else 1)
    fl, dev = _snap(fb, hor)
    bl, _ = _snap(-fb, hor)
    if fit["iou"] >= IOU_OK and fit["iou_contrast"] >= CONTRAST_OK:
        axis_conf, axis_note = "HIGH", ""
    elif fit["iou"] >= IOU_MID and fit["iou_contrast"] >= CONTRAST_MID:
        axis_conf, axis_note = "MEDIUM", f"IoU={fit['iou']:.2f} 对比度={fit['iou_contrast']}"
    else:
        axis_conf, axis_note = "LOW", (f"镜像 IoU={fit['iou']:.2f}（峰值/谷值对比度仅 {fit['iou_contrast']}）"
                                       "→ 矢状面不明显，左右轴不可信")
    sign_conf, sign_note = s1["conf"], ("" if s1["conf"] != "LOW" else
                                        f"S1 三带投票 {s1.get('vote', '—')} 强度 {s1['strength']}"
                                        f"{'（' + s1['note'] + '）' if s1.get('note') else ''}")
    rank = {"HIGH": 2, "MEDIUM": 1, "LOW": 0}
    confidence = ("HIGH" if axis_conf == "HIGH" and sign_conf == "HIGH" else
                  "LOW" if rank[axis_conf] == 0 or rank[sign_conf] == 0 else "MEDIUM")
    verdict = "OK" if confidence in ("HIGH", "MEDIUM") else "AMBIGUOUS"
    return {
        "ok": True, "verts": int(len(P)), "up_axis": AXIS_NAME[up], "height_m": round(H, 3),
        "extents_m": [round(float(e), 3) for e in (P.max(0) - P.min(0))],
        "lr_axis_theta_deg": round(fit["theta_deg"], 1),
        "mirror_iou": round(fit["iou"], 3), "mirror_iou_worst": round(fit["iou_worst"], 3),
        "mirror_iou_contrast": fit["iou_contrast"], "voxel_mm": fit["cell_mm"],
        "plane_offset_mm": round(fit["plane_off"] * 1000, 1),
        "front": fl, "back": bl, "front_axis_dev_deg": dev,
        "candidates": [fl] if verdict == "OK" else [fl, bl],
        "cues": {"s1_flat_side": {k: v for k, v in s1.items() if k != "bands"},
                 "s1_bands": s1["bands"], "c1_head_centroid": cues["c1"],
                 "c2_torso_peaks": cues["c2"]},
        "span_lr_mm": round(cues["span_lr"] * 1000, 1),
        "span_fb_mm": round(cues["span_fb"] * 1000, 1),
        "axis_confidence": axis_conf, "sign_confidence": sign_conf,
        "notes": [x for x in (axis_note, sign_note) if x],
        "confidence": confidence, "verdict": verdict,
        "reason": axis_note or sign_note,
    }


def _body_mask(P, faces, mode, comp_ids=None):
    """mode: strays（默认，剔离群碎屑）| main_shell（单体件）| all（整云）。返回 (keep, 读数)。"""
    if mode == "all" or not faces:
        return np.ones(len(P), dtype=bool), {"comps": 0, "mode": "all", "stray_comps": 0,
                                             "stray_pts": 0, "pts_kept_pct": 100.0, "main_pct": 100.0}
    if mode == "main_shell":
        ids, ncomp = comp_ids if comp_ids is not None else _comp_ids(P, faces)
        counts = np.bincount(ids)
        big = int(np.argmax(counts))
        return (ids == big), {"comps": int(ncomp), "mode": "main_shell", "stray_comps": 0,
                              "stray_pts": int((ids != big).sum()),
                              "pts_kept_pct": round(100.0 * counts[big] / max(1, len(P)), 1),
                              "main_pct": round(100.0 * counts[big] / max(1, len(P)), 1)}
    keep, st = stray_mask(P, faces, comp_ids=comp_ids)
    return keep, dict(st, mode="strays", main_pct=100.0)


def _body(P_all, faces, mode):
    keep, st = _body_mask(P_all, faces, mode)
    return P_all[keep], st


def analyze(path, in_blender=False, mode="strays", render_dir=None, tag=None, cloud=None,
            return_geom=False):
    """OBJ/GLB 路径 → 判据 dict（纯 Python；`--in-blender` 时跑导入后的世界坐标）。

    cloud=(P_all, faces, weld) 可复用调用方已读好的点云；None 时按路径自读。
    return_geom=True 时额外挂 `_geom`（本体点/keep/up/fit 等），供 joint_loops 复用；
    默认不挂，输出契约不变。
    """
    if in_blender:
        return _analyze_blender(path, mode, render_dir, tag)
    is_glb = path.lower().endswith((".glb", ".gltf"))
    try:
        P_all, faces, weld = cloud if cloud is not None else (
            load_glb_cloud(path) if is_glb else load_cloud(path))
        weld = dict(weld)
        _comp_ids = weld.pop("_comp_ids", None)
    except Exception as e:
        # 2026-12-06（docs/1043）：读不出 = **没判**，不是「判了但朝向不合格」。
        # 拆前统一走 ok=False → rc=1（跑过有违规），聚合层会把「文件坏了」写成「朝向往负」。
        return {"ok": False, "refused": True,
                "reason": f"读取失败（{type(e).__name__}: {e}）"
                + ("；GLB 读不出可用 --in-blender" if is_glb else "")}
    if len(P_all) == 0:
        # 「解析成功但一个顶点都没有」= 不像模型文件（空工件 / 写坏了），按没判处理。
        return {"ok": False, "refused": True,
                "reason": f"文件里没有顶点（{os.path.basename(path)}，解析出 0 点）——这不是一件模型"}
    keep, shells = _body_mask(P_all, faces, mode, comp_ids=_comp_ids)
    P = P_all[keep]
    if len(P) < 500:
        return {"ok": False, "reason": f"本体点太少（{len(P)}，剔屑后占 {shells.get('pts_kept_pct')}%）"}
    up, hor, H, _ext = up_frame(P)
    fit = mirror_fit(P, up, hor, H)
    out = decide(P, up, hor, H, fit, sign_cues(P, fit["center"], fit["lr_axis"], fit["fb_axis"], up, H))
    out["file"] = os.path.basename(path)
    out["frame"] = "glb-world" if is_glb else "file"
    out["cloud"] = {"total_pts": int(len(P_all)), "body_pts": int(len(P)), **shells, **weld}
    out["note"] = "白模网格几何判据；绑骨后用 facing.py 的骨架读数复核（AGENTS：朝向不靠眼睛）"
    if return_geom:
        out["_geom"] = {"P_all": P_all, "faces": faces, "weld": weld, "keep": keep,
                        "P": P, "up": up, "hor": hor, "H": H, "fit": fit, "shells": shells}
    return out


_AXIS_VEC = {"+X": (1, 0, 0), "-X": (-1, 0, 0),
             "+Y": (0, 1, 0), "-Y": (0, -1, 0),
             "+Z": (0, 0, 1), "-Z": (0, 0, -1)}


def facing_from_arrays(P_all, polys, mode="strays"):
    """世界坐标点云 + 面 → 朝向判据 dict（与 analyze 同算法，供场景内脚本复用）。"""
    P, shells = _body(P_all, polys, mode)
    if len(P) > 200000:
        P = P[:: len(P) // 200000 + 1][:200000]
    if len(P) < 500:
        return {"ok": False, "reason": f"本体点太少（{len(P)}）"}
    up, hor, H, _ext = up_frame(P)
    fit = mirror_fit(P, up, hor, H)
    out = decide(P, up, hor, H, fit,
                 sign_cues(P, fit["center"], fit["lr_axis"], fit["fb_axis"], up, H))
    out["up_world_axis"] = AXIS_NAME[up]
    out["frame"] = "world"
    return out


def facing_from_scene(mode="strays"):
    """从当前 bpy 场景（已导入的网格）读世界坐标点云 → 朝向判据 dict。

    给渲染脚本（mesh_render / part_color / shot_turnaround）在导入后直接复用，
    别再各自把 front 写死成「+X / -Y」——混元 3.x 实测面朝 ±Z，写死的视角对它是盲的。
    """
    import bpy
    pts, polys = [], []
    off = 0
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH":
            continue
        me = ob.data
        mw = np.array(ob.matrix_world, dtype=np.float64).ravel().reshape(4, 4)
        v = np.empty((len(me.vertices), 3), dtype=np.float64)
        me.vertices.foreach_get("co", v.ravel())
        pts.append(v @ mw[:3, :3].T + mw[:3, 3])
        polys += [[off + vi for vi in pl.vertices] for pl in me.polygons]
        off += len(me.vertices)
    if not pts:
        return {"ok": False, "reason": "场景里没有 MESH"}
    return facing_from_arrays(np.concatenate(pts, 0), polys, mode)


def view_rot_for_facing(info, views):
    """按 info 的正面朝向，把固定视角字典绕世界 up 轴旋转，使 'front' 视角正对模型正面。

    返回 (rotated_views, note)。判不出 / 低置信 / up 非垂直 → 原样返回并给 WARN note，
    不擅自改变默认视角（宁可显式提示「可能是背面」，也不静默出错图）。
    纯刚性旋转：Tripo 件 front=+X → 旋转 0°，与历史硬编码视角逐位一致（零回归）。
    """
    if not info or not info.get("ok"):
        return dict(views), "WARN 朝向判不出（%s），沿用默认 +X 假定，可能渲出背面" % (
            (info or {}).get("reason", "无读数"))
    if info.get("confidence") == "LOW":
        return dict(views), ("WARN 朝向低置信（%s）；默认视角可能非正面，"
                             "建议 run.py objface --render 复核" % info.get("reason", ""))
    label, up = info.get("front"), info.get("up_world_axis")
    vec = _AXIS_VEC.get(label)
    if vec is None or up != "Z":
        return dict(views), "WARN 朝向 %s / up=%s 非预期，沿用默认视角" % (label, up)
    import math
    th = math.atan2(vec[1], vec[0])           # 把 +X 转到该正面朝向的偏航角
    c, s = math.cos(th), math.sin(th)
    out = {}
    for k, (x, y, z) in views.items():
        out[k] = (round(x * c - y * s, 4), round(x * s + y * c, 4), z)
    return out, "朝向 %s（绕Z %.0f°｜轴 %s·符号 %s）" % (
        label, math.degrees(th), info.get("axis_confidence"), info.get("sign_confidence"))


def render_candidates(P, fb, up, outdir, tag, res=520):
    """沿拟合出的前后轴正反各渲一张（符号判据不确定时的收口手段）。

    为什么在工具里自己渲，而不是叫用户去跑 mesh_render：`mesh_render.py` 把
    front 写死成「相机在 +X」，注释里那句「OBJ 里模型正面朝 +X（实测）」是**假定**
    ——混元 3.x 的件实测面朝 ±Z，写死的四视图对它是盲的。这里相机方向直接取
    mirror_fit 的轴，零硬编码，渲出来的两张图就是两个候选答案本身。
    """
    import bpy
    from mathutils import Matrix, Vector
    import riglib

    lo, hi = P.min(0), P.max(0)
    center = (lo + hi) / 2.0
    tall = float((hi - lo)[up])
    e_up = np.zeros(3); e_up[up] = 1.0
    scene = bpy.context.scene
    cam = riglib.setup_ortho_camera(scene, Vector(center), tall * 1.25, res=res)
    dist = tall * 4.0
    os.makedirs(os.path.abspath(outdir), exist_ok=True)
    outs = []
    for sgn, name in ((1, "cand_a"), (-1, "cand_b")):
        view = -np.asarray(fb) * sgn                      # 相机 → 模型
        view = view / np.linalg.norm(view)
        right = np.cross(e_up, view)
        right = right / (np.linalg.norm(right) or 1.0)
        up_img = np.cross(view, right)
        R = Matrix((tuple(right), tuple(up_img), tuple(-view))).transposed()
        cam.matrix_world = (Matrix.Translation(Vector(center + np.asarray(fb) * sgn * dist)) @ R.to_4x4())
        out = os.path.join(os.path.abspath(outdir), f"{tag}_{name}.png")
        scene.render.filepath = out
        bpy.ops.render.render(write_still=True)
        outs.append(out)
    return outs


def _analyze_blender(path, mode="strays", render_dir=None, tag=None):
    """同算法，但点云取 Blender 导入后的世界坐标（要场景口径时用）。"""
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        bpy.ops.wm.obj_import(filepath=path)
    pts, polys = [], []
    off = 0
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH":
            continue
        me = ob.data
        mw = np.array(ob.matrix_world, dtype=np.float64).ravel().reshape(4, 4)
        v = np.empty((len(me.vertices), 3), dtype=np.float64)
        me.vertices.foreach_get("co", v.ravel())
        pts.append(v @ mw[:3, :3].T + mw[:3, 3])
        polys += [[off + vi for vi in pl.vertices] for pl in me.polygons]
        off += len(me.vertices)
    if not pts:
        return {"ok": False, "reason": "场景里没有 MESH"}
    P_all = np.concatenate(pts, 0)
    P, shells = _body(P_all, polys, mode)
    if len(P) > 200000:
        P = P[:: len(P) // 200000 + 1][:200000]
    if len(P) < 500:
        return {"ok": False, "reason": f"本体点太少（{len(P)}）"}
    up, hor, H, _ext = up_frame(P)
    fit = mirror_fit(P, up, hor, H)
    out = decide(P, up, hor, H, fit, sign_cues(P, fit["center"], fit["lr_axis"], fit["fb_axis"], up, H))
    out["file"] = os.path.basename(path)
    out["frame"] = "blender-world"
    out["cloud"] = {"total_pts": int(len(P_all)), "body_pts": int(len(P)), **shells}
    out["note"] = "Blender 导入后世界坐标口径（含导入器轴变换）"
    if render_dir:
        # 传「已带方向的正面外向轴」而非未乘 d 的 fit["fb_axis"]：保证 cand_a 相机固定
        # 站在 front 标签那一侧、cand_b 站在 back 一侧，文件名与文字说明永远对得上。
        out["renders"] = render_candidates(P, np.array(_AXIS_VEC[out["front"]], dtype=float), up,
                                           render_dir, tag or os.path.splitext(out["file"])[0])
        out["render_notes"] = render_candidate_notes(out)
    return out


def _human_axis(lbl):
    """'-X' → 'X-'、'+X' → 'X+'，贴近口语读法（仅展示层用，JSON 原字段格式不变）。"""
    lbl = str(lbl).upper()
    return f"{lbl[1:]}{lbl[0]}" if lbl[:1] in ("+", "-") and len(lbl) == 2 else lbl


def _frame_zh(r):
    return {
        "blender-world": "Blender 世界坐标（Z 轴向上）",
        "glb-world": "GLB 世界坐标（导入后口径）",
        "world": "场景世界坐标",
        "file": "文件本地坐标（OBJ 本地 Y 轴向上）",
    }.get(r.get("frame"), f"坐标口径 {r.get('frame')}")


def _back_label(r):
    return r.get("back") or (("+" if r["front"][0] == "-" else "-") + r["front"][1])


def _conf_zh(v):
    return {"HIGH": "高", "MEDIUM": "中（有倾向但别全信）",
            "LOW": "低（拿不准）"}.get(v, str(v))


def plain_facing_line(r):
    """一句人话说清脚本判的「角色正面外法线」指向，并标出坐标系，不与相机视线混淆。"""
    fl = _human_axis(r["front"])
    bl = _human_axis(_back_label(r))
    if r.get("verdict") == "AMBIGUOUS":
        return (f"本朝向脚本拿不准：首选角色正面朝 {fl}、备选朝 {bl}（{_frame_zh(r)}）；"
                "正反符号是反的，下面两张图以哪张拍到正脸为准。")
    return (f"本朝向脚本认为：角色正面朝 {fl}（{_frame_zh(r)}下正脸向外的方向），"
            f"背面朝 {bl}；下面说的「相机放在哪侧 / 镜头朝哪看」是相机动作，不等于角色朝向。")


def plain_explanation_lines(r):
    """把矢状面/IoU、S1 投票、C1/C2 参考与置信度逐条翻成不带黑话的解释。"""
    out = []
    ext = r.get("extents_m") or []
    ext_s = f"（三轴跨度 X={ext[0]}m、Y={ext[1]}m、Z={ext[2]}m）" if len(ext) == 3 else ""
    out.append(
        f"· 读轴提示：X+ 就是 X 轴正方向、X- 就是 X 轴负方向（坐标口径见上）。模型高度沿 {r.get('up_axis')} 轴，"
        f"高约 {r.get('height_m')}m{ext_s}。")
    conf = r.get("axis_confidence", "?")
    iou = float(r.get("mirror_iou") or 0.0)
    out.append(
        f"· 左右轴找得准不准（把握{_conf_zh(conf)}）：沿身体中线把模型左右镜像翻转后，重合度约 {iou * 100:.1f}%"
        f"（越接近 100% 说明左右越对称、对称面找得越正）；这个方向相对其他斜方向的区分倍数是 "
        f"{r.get('mirror_iou_contrast')} 倍（越大于 1 越清楚，接近 1 就是分不清前后轴）。")

    cues = r.get("cues") or {}
    s1 = cues.get("s1_flat_side") or {}
    d = s1.get("dir", 0)
    fl_s, bl_s = r["front"], _back_label(r)
    fl, bl = _human_axis(fl_s), _human_axis(bl_s)
    out.append(
        f"· 正脸 vs 后脑勺怎么猜的（把握{_conf_zh(s1.get('conf', r.get('sign_confidence')))}）：判法不是看五官，"
        f"而是比「哪边轮廓更平、凸出更小」——长发披壳通常把背面撑得更厚，正面露脸露腿相对薄，"
        f"所以更平的一侧就是脚本猜的正面。")
    if d:
        plus_axis, minus_axis = (fl, bl) if d > 0 else (bl, fl)
        out.append(
            f"· 投票汇总 {s1.get('vote', '—')}（沿原始 fb 轴计票：其中 fb+ 对应坐标轴 {plus_axis} 侧、"
            f"fb- 对应 {minus_axis} 侧），一致性强度 {s1.get('strength')}（两边凸出差值的比例，越接近 1 越一边倒，"
            f"0.2 左右偏弱、容易被个别配饰带跑）。")
    else:
        plus_axis, minus_axis = None, None
        out.append(f"· 投票汇总 {s1.get('vote', '—')}：赞成与反对票打平，平侧投票没能分出正反。")

    for b in (cues.get("s1_bands") or []):
        try:
            lo_s, hi_s = str(b["band"]).replace("H", "").split("-")[:2]
            seg = f"身高 {float(lo_s) * 100:.0f}%–{float(hi_s) * 100:.0f}% 这一段"
        except Exception:
            seg = f"区段 {b.get('band')}"
        pm, bm = b.get("plus_mm"), b.get("minus_mm")
        if plus_axis and minus_axis:
            plus_lbl, minus_lbl = f"{plus_axis} 侧（fb+）", f"{minus_axis} 侧（fb-）"
        else:
            plus_lbl, minus_lbl = "fb+ 侧", "fb- 侧"
        target = (plus_lbl.split(" ")[0] if b.get("front") == "fb+" else minus_lbl.split(" ")[0])
        winner = plus_lbl if (b.get("front") == "fb+") else minus_lbl
        out.append(f"    - {seg}：{plus_lbl}凸出 {pm}mm，{minus_lbl}凸出 {bm}mm → {winner}更平，这一票投给 {target}。")

    c1 = cues.get("c1_head_centroid")
    if isinstance(c1, dict) and c1.get("fb_centroid_mm") is not None:
        m = float(c1["fb_centroid_mm"])
        mside = plus_axis if (m >= 0) else minus_axis
        mside_s = f"{mside} 侧" if mside else ("fb+ 侧" if m >= 0 else "fb- 侧")
        out.append(f"· 头部重心线索（仅参考，不参与判定）：头顶点云中心偏向 {mside_s}约 {abs(m):.1f}mm。"
                   "刘海或头顶大蝴蝶结会把它拉偏，以前实测指反过，所以只看不投票。")
    c2 = cues.get("c2_torso_peaks")
    if isinstance(c2, dict) and c2.get("chest_peak_mm") is not None:
        cp, hp = c2.get("chest_peak_mm"), c2.get("hip_peak_mm")
        cmp_s = "胸部更凸" if (cp or 0) >= (hp or 0) else "臀部更凸"
        out.append(f"· 胸臀凸出线索（仅参考，不参与判定）：胸侧凸出 {cp}mm、臀侧凸出 {hp}mm（{cmp_s}）。"
                   "腰间大结、厚裙摆或披风类配饰很容易骗过它，所以也只参考。")

    conf_all = r.get("confidence", "?")
    out.append(f"· 总体把握：{_conf_zh(conf_all)}；其中左右轴方向读数可信度 {r.get('axis_confidence')}，"
               f"正/反方向可信度 {r.get('sign_confidence')}。")
    has_render = bool(r.get("renders"))
    if r.get("verdict") == "AMBIGUOUS" or len(r.get("candidates") or []) > 1:
        cands = "、".join(_human_axis(x) for x in (r.get("candidates") or [r["front"], _back_label(r)]))
        if has_render:
            out.append(f"· 下一步：脚本在 {cands} 之间拿不准。直接打开上面 cand_a / cand_b 两张图看脸 —— "
                       "哪张拍到正脸，角色正面就在那一侧，以图为准，别管标签。")
        else:
            out.append(f"· 下一步：脚本在 {cands} 之间拿不准。建议重跑并加 --render <目录> 出正反两张图，"
                       "哪张拍到正脸就认哪侧（退出码/JSON 也会把候选列出来）。")
    elif has_render:
        out.append(f"· 最稳的核对法：别只看标签，看「图注里的相机站位」再打开图 —— cand_a 是相机放在 {fl} 侧拍的，"
                   f"cand_b 是相机放在 {bl} 侧拍的。哪张有正脸，角色正面就朝哪边。")
    else:
        out.append("· 眼见为实：想确认正反可重跑加上 --render <输出目录>，约一两分钟出两张正反图，看图认脸即可拍板。")
    return out


def plain_refusal_text(r):
    """ok=False 时的直白解释：为什么没判、退出码代表什么、下一步怎么办。"""
    reason = str(r.get("reason") or "未知原因")
    if "没有顶点" in reason or "0 点" in reason:
        tip = ("怎么办：文件里没读到顶点，常见是导出成了空文件、格式选错或后缀与实际内容不符。"
               "先确认文件大小正常且是网格模型，再从导出端重新导出 OBJ/FBX。")
    elif "本体点太少" in reason:
        tip = ("怎么办：文件能读，但有效点数太少，不像一个完整角色（可能只导了零件或碎屑）。"
               "先核对是不是整模文件；若怀疑是离群点被剔多了，可加 --mode all 复核。")
    elif "读取失败" in reason or "解析" in reason:
        tip = ("怎么办：脚本没把这个文件成功读成网格（这不代表模型「朝向不合格」，所以走拒绝退出码 2，不是违规 1）。"
               "先检查文件是否损坏；GLB 可试加 --in-blender 改由 Blender 导入读取。")
    elif "blender" in reason.lower():
        tip = "怎么办：工具拉起的 Blender 没跑出结果（环境/导入问题）。可去掉 --in-blender 用纯 Python 口径重试，或检查 blender.exe 路径。"
    else:
        tip = "怎么办：这次属于「没形成判断」（退出码 2），不是「判了但朝向不合格」。保留原始原因与文件路径交维护者排查。"
    return f"判不出: {reason}\n{tip}"


def render_candidate_notes(r):
    """与 r['renders'] 一一对应的图注：明确相机站位侧、镜头朝向、按脚本预期拍到正脸还是后脑。"""
    fl_s = r["front"]
    fl = _human_axis(fl_s)
    bl_s = r.get("back") or ("+" if fl_s[0] == "-" else "-") + fl_s[1]
    bl = _human_axis(bl_s)
    notes = []
    for i, p in enumerate(r.get("renders", [])):
        stem = os.path.splitext(os.path.basename(p))[0]
        short = "cand_a" if i == 0 else ("cand_b" if i == 1 else stem)
        if i == 0:
            notes.append(
                f"{short}（{stem}）：按脚本判断（角色正面朝 {fl}），相机放在 {fl} 侧（角色前方一侧），"
                f"镜头朝 {bl} 看 —— 这张预期拍正脸；若图里是后脑勺，说明脚本方向判反了，真实正面朝 {bl}。")
        else:
            notes.append(
                f"{short}（{stem}）：按脚本判断（角色正面朝 {fl}），相机放在 {bl} 侧（角色后方一侧），"
                f"镜头朝 {fl} 看 —— 这张预期拍后脑/背面；若图里是正脸，说明脚本方向判反了，真实正面朝 {bl}。")
    return notes


def render(r):
    if not r.get("ok"):
        return plain_refusal_text(r)
    c = r.get("cloud", {})
    s1 = r["cues"]["s1_flat_side"]
    ln = [
        f"文件      : {r['file']}（点 {r['verts']:,}，口径 {r['frame']}）",
        f"取点      : 焊 {c.get('raw_nv', 0):,}→{c.get('weld_nv', 0):,} 点"
        f"｜连通块 {c.get('comps')}（剔离群 {c.get('stray_comps', 0)} 块 {c.get('stray_pts', 0):,} 点）"
        f"→ 用 {c.get('pts_kept_pct')}% [{c.get('mode')}]",
        f"尺寸      : up={r['up_axis']} 身高={r['height_m']}m span={r['extents_m']}",
        f"矢状面    : θ={r['lr_axis_theta_deg']}° IoU {r['mirror_iou']}（谷 {r['mirror_iou_worst']}，"
        f"对比度 {r['mirror_iou_contrast']}，体素 {r['voxel_mm']}mm）｜宽 {r['span_lr_mm']}mm / 深 {r['span_fb_mm']}mm",
        f"结论      : 面朝 {r['front']}"
        + (f"（离轴 {r['front_axis_dev_deg']}°）" if r['front_axis_dev_deg'] > 8 else "")
        + f"  ｜轴 {r['axis_confidence']} · 符号 {r['sign_confidence']} → 总 {r['confidence']}",
        f"  S1 前后平侧投票: {s1.get('vote', '—')} 强度 {s1['strength']} → "
        f"{('fb+' if s1['dir'] > 0 else 'fb-') if s1['dir'] else '未定'}",
    ]
    for b in r["cues"]["s1_bands"]:
        ln.append(f"    {b['band']:<12} +fb {b['plus_mm']:>7.1f}mm  -fb {b['minus_mm']:>7.1f}mm  "
                  f"差 {abs(b['plus_mm'] - b['minus_mm']):>6.1f}mm → {b['front']}")
    ln.append(f"  参考 C1 头部质心: {r['cues']['c1_head_centroid']}")
    ln.append(f"  参考 C2 胸臀凸出: {r['cues']['c2_torso_peaks']}")
    for nt in r.get("notes", []):
        ln.append(f"  ↳ {nt}")
    if r["verdict"] == "AMBIGUOUS":
        ln.append(f"⚠ 待定   : 候选 {r['candidates']} → 加 --render 出两图，或绑骨后 facing.py 复核")
    else:
        ln.append(f"复核      : {r['note']}")
    out = [
        ln[0],
        "========== 人话说明（日常看这一段就够） ==========",
        plain_facing_line(r),
        *plain_explanation_lines(r),
    ]
    for p, nt in zip(r.get("renders", []), render_candidate_notes(r)):
        out.append(f"图        : {p}")
        out.append(f"图说明    : {nt}")
    out.append("========== 原始技术读数（机器解析/排查用，可忽略） ==========")
    out.extend(ln[1:])
    return "\n".join(out)


def _via_blender(src, extra):
    """纯 Python 侧要 Blender 口径/渲图时，自己拉一次子进程（同 facing.py 的路数）。"""
    from core.blender_path import try_find
    bl = try_find()
    if not bl:
        return {"ok": False, "reason": "找不到 blender.exe（设 RIGCHECK_BLENDER 环境变量）"}
    cmd = blender_argv(bl, os.path.join(HERE, "obj_facing.py"), src, "--json", "--in-blender",
                       *extra, factory_startup=True, exit_code="1", python_flag="--python")
    p = run_capture(cmd, timeout=900)
    for ln in (p.stdout or "").splitlines():
        if ln.strip().startswith("{"):
            return json.loads(ln.strip())
    tail = "\n".join((p.stdout or "").splitlines()[-8:])
    # blender 没产出结果同样是「没判」，不是「判不合格」——rc 交给 2，别混进违规桶。
    return {"ok": False, "refused": True,
            "reason": f"blender 未产出结果（rc={p.returncode}）\n{tail}"}


def main(argv=None):
    argv = _argv() if ("--" in sys.argv and in_blender()) else (argv or [])
    if not argv:
        print("用法: python _rigcheck/obj_facing.py <obj|glb> [--json] [--in-blender]"
              " [--mode strays|main_shell|all] [--render 输出目录]")
        return 2
    src = os.path.abspath(argv[0])
    if not os.path.isfile(src):
        print(f"文件不存在: {src}")
        return 2
    mode = "strays"
    if "--keep-all" in argv:
        mode = "all"
    if "--main-shell" in argv:
        mode = "main_shell"
    if "--mode" in argv:
        mode = argv[argv.index("--mode") + 1]
    rdir = argv[argv.index("--render") + 1] if "--render" in argv else None
    as_json = "--json" in argv
    if in_blender():
        r = analyze(src, in_blender=True, mode=mode, render_dir=rdir)
    elif rdir or "--in-blender" in argv:
        extra = ["--mode", mode] + (["--render", rdir] if rdir else [])
        r = _via_blender(src, extra)
    else:
        r = analyze(src, mode=mode)
    if as_json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print(render(r))
    if r.get("refused"):
        return 2                       # 拒绝执行：输入读不出/工具没产出，没形成判据
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(main(sys.argv[1:]))
