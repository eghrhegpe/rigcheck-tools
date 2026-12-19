# -*- coding: utf-8 -*-
"""bone_solid.py — 用广义缠绕数（GWN）判「骨在皮里」，对开口/多层/自交的三角汤也成立

    blender -b asset.blend --python bone_solid.py -- [--out r.json] [--quiet] [--strict]

为什么要有（docs/778）：`bone_inside` 只能退到「到最近表面的距离」——因为这份资产
48 个壳**全带边界边**（拆件就是切开的），射线奇偶在开口曲面上没有定义；合并体上打射线
会穿 6 层，把躯干内部判成外部。

**广义缠绕数**正好治这个病（Jacobson/Kavan/Sorkine-Hornung, SIGGRAPH 2013）：
对任意**有向三角汤**，w(p) = Σ 每个三角形对 p 张开的**有符号立体角** / 4π。
闭合水体上它就是 0/1（两层嵌套壳叠成 2、完全翻面是 -1）；有洞/自交时数值不再只有 0/1，
只说明「多数方向被有向面包住」，**不证明包它的是正确组织**（骨可以整个在裙子内、却在腿外）。

  缠绕数是**可加的** —— w = Σ_piece w_piece。
  所以「隐藏其余部件、逐件算包含关系」在数学上就等价于「分件求和」，
  区别只是我们不必真的去 hide 再 render，一次遍历就能拿到**每件各贡献多少**。

读数（逐 DEF 骨，世界坐标口径）：
  `w`          骨段 7 个采样点的缠绕数中位数（1=在体内、0=在外、0.1–0.5=贴着薄片/洞）
  `w_min`      最差采样点（只看信息，不判——关节端点常落在两层皮之间，单点会飘）
  `w_samples`  7 个采样点各自的缠绕数（局部失败可查）
  `n_out`      采样点里 w < THIN_MIN 的个数（中位数 SOLID 时也可能 >0，置信度随之降）
  `piece`      7 个采样点**累计贡献最大**的那一壳（对象名#壳号），`w_piece` 为其均值贡献
  `closed_piece` 该壳是否水密（每条边恰两个面）
  `confidence` high（SOLID + n_out==0 + 水密）/ mid / low
  `verdict`    按 **w 中位数**：`SOLID`（≥0.5）/ `THIN`（0.1–0.5，贴着布片）/ `OUT`（<0.1）

已知局限（论文里写明的，必须跟着报）：GWN 对**薄到接近二维**的构件会退化
——正是「衣服贴在身上」这种情形，所以 `THIN` 这一档是**设计出来的**，不是 bug。
2026-12-19 修：骨采样从骨架局部坐标改到世界坐标（原来与世界坐标的三角面混用）；
piece 归属从「单次采样贡献最大」改「全采样累计贡献最大」。
2026-12-19 第二轮：壳拓扑/水密判/三角化/骨端世界坐标统一走 bone_geom；缠绕数按三角块批量算。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import json
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bone_geom import SAMPLE_T, mesh_topology, sample_points as _geom_sample, world_mesh, world_seg  # noqa: E402
from rigcheck_util import write_json, parse_kv_argv  # noqa: E402

SOLID_REV = 1
SOLID_MIN = 0.5
THIN_MIN = 0.1


def _tris_of(ob):
    """(世界顶点 (N,3), 三角面 (M,3) int64)。兼容别名：normals_audit 仍在 import 这个名字；
    实现统一走 bone_geom.world_mesh（第二轮收敛时误删，第三轮恢复并转发内核）。"""
    return world_mesh(ob)


def sample_points(head, tail, ts=SAMPLE_T):
    return _geom_sample(head, tail, ts)


def solid_angle(a, b, c):
    """三角形 (a,b,c) 对原点张开的**有符号**立体角（Van Oosterom–Strackee）。

    输入是「顶点相对查询点」的向量。返回标量，单位 sr。
    """
    la = np.linalg.norm(a)
    lb = np.linalg.norm(b)
    lc = np.linalg.norm(c)
    num = np.dot(a, np.cross(b, c))
    den = (la * lb * lc + np.dot(a, b) * lc + np.dot(a, c) * lb + np.dot(b, c) * la)
    return 2.0 * np.arctan2(num, den)


def winding_from_omega(omega):
    """立体角和 → 缠绕数（闭合水体上为整数）。"""
    return float(np.sum(omega)) / (4.0 * np.pi)


def classify(w):
    """SOLID / THIN / OUT。THIN 不是失败，是「贴着薄片」这一档本身（论文局限）。"""
    if w >= SOLID_MIN:
        return "SOLID"
    if w >= THIN_MIN:
        return "THIN"
    return "OUT"


def dominant_piece(piece_acc, n_samples, tie_eps=1e-9):
    """累计贡献最大的壳：(piece_id, 平均每采样贡献)。空 → (None, 0.0)。

    2026-12-19 第一轮修：原来 best 取的是「某一次采样里单壳贡献最大」，切换采样点后可能
    被不同壳轮流拿走，归属不稳。这里按全采样累计贡献选，w_piece = 累计/采样数。

    2026-12-19 第二轮修：并列壳必须确定性选——嵌套双壳（外皮 w=1 + 内衬 w=1）对骨
    的贡献按构造完全相等，只差浮点求和顺序的 1e-12；裸 max(dict, key=get) 会随
    求和顺序在 Body#0 / Inner#0 之间抖动（heavy2 基准实测三根骨归属翻转）。现在
    贡献在相对 tie_eps 内并列时取 piece_id 最小的壳。
    """
    if not piece_acc or not n_samples:
        return None, 0.0
    top = max(piece_acc.values())
    thresh = top - tie_eps * max(1.0, abs(top))
    pi = min((k for k, v in piece_acc.items() if v >= thresh), key=lambda k: k)
    return pi, float(piece_acc[pi]) / n_samples


def confidence_of(verdict, n_out, closed_piece):
    """置信度：SOLID + 没有 OUT 采样 + 壳水密 = high；其余按证据降档。"""
    if verdict != "SOLID":
        return "low"
    if n_out > 0:
        return "low"
    return "high" if closed_piece else "mid"


def winding_batch(A, B, C, Q, tri_piece=None, n_pieces=0, chunk=1024):
    """多个查询点对同一三角汤的广义缠绕数（按三角块分块、块内批量算）。

    返回 (w (S,), per_piece (S,P) 或 None)。Q 是 (S,3) 世界坐标查询点。
    2026-12-19 第二轮：原来逐查询点跑一遍全三角汤（每点 6 次 N 长数组运算 × 7 点），
    现在按三角块、块内一次算全部采样点，Python/数组调度次数降一个量级。
    2026-12-19 第四轮（实测调参）：块 16384 时工作集溢出缓存（micro-bench 0.082s/骨），
    1024 时落进缓存 0.065s；叉积/点积改显式分量乘加（省掉 np.cross 临时数组与 einsum
    调度）再降到 0.057s/骨（76k 三角×7 采样，比第二轮快 1.4×），与旧式逐位差 ~1e-14。
    """
    Q = np.asarray(Q, dtype=float)
    S = len(Q)
    tot = np.zeros(S, dtype=float)
    per = np.zeros((S, n_pieces), dtype=float) if tri_piece is not None else None
    N = len(A)
    for lo in range(0, N, chunk):
        hi = lo + chunk if lo + chunk < N else N
        a = A[lo:hi][None, :, :] - Q[:, None, :]
        bb = B[lo:hi][None, :, :] - Q[:, None, :]
        cc = C[lo:hi][None, :, :] - Q[:, None, :]
        la = np.linalg.norm(a, axis=2)
        lb = np.linalg.norm(bb, axis=2)
        lc = np.linalg.norm(cc, axis=2)
        ax, ay, az = a[..., 0], a[..., 1], a[..., 2]
        bx, by, bz = bb[..., 0], bb[..., 1], bb[..., 2]
        cx, cy, cz = cc[..., 0], cc[..., 1], cc[..., 2]
        num = ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
        den = (la * lb * lc + (ax * bx + ay * by + az * bz) * lc
               + (ax * cx + ay * cy + az * cz) * lb + (bx * cx + by * cy + bz * cz) * la)
        om = 2.0 * np.arctan2(num, den)            # (S, n) 立体角
        tot += om.sum(axis=1)
        if per is not None:
            for si in range(S):
                per[si] += np.bincount(tri_piece[lo:hi], weights=om[si], minlength=n_pieces)
    w = tot / (4 * np.pi)
    if per is None:
        return w
    return w, per / (4 * np.pi)


def _main(o):
    from bone_geom import pick_armature, skin_meshes

    quiet = "quiet" in o
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE")
        return 2
    meshes = skin_meshes(arm)          # 排除 WGT- 与隐藏件（第六轮：与 cover/align 同口径）
    if not meshes:
        print("NO_MESH")
        return 2

    # 全部三角面摊平成一张「三角汤」：GWN 不要求网格连通，这正是它的用处
    allpts, alltris, tri_piece_parts = [], [], []
    pieces = []          # [(obj.name, island_id, n_tris)]
    piece_closed = []    # 每壳是否水密（每条无向边恰好两个面）
    off = 0
    for ob in meshes:
        topo = mesh_topology(ob)          # 世界顶点 + 三角面 + 三角面→壳 + 水密（bone_geom 唯一实现）
        co, tris, tri_isl = topo["verts"], topo["tris"], topo["tri_shell"]
        mapping = {}
        for k in np.unique(tri_isl):
            kk = int(k)
            mapping[kk] = len(pieces)
            pieces.append((ob.name, kk, int((tri_isl == kk).sum())))
            piece_closed.append(bool(topo["closed"].get(kk, False)))
        tri_piece_parts.append(np.array([mapping[int(k)] for k in tri_isl], dtype=np.int64))
        allpts.append(co)
        alltris.append(tris + off)
        off += len(co)
    P = np.vstack(allpts)
    T = np.vstack(alltris)
    tri_piece = np.concatenate(tri_piece_parts)
    if not quiet:
        print(f"SOUP tris={len(T)} pieces={len(pieces)}")
    A, B, C = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]

    def w_at(q):
        return float(winding_batch(A, B, C, np.asarray([q], dtype=float))[0])

    walk = str(o.get("walk", ""))
    if walk:
        # 沿「肘 → 手尾」这条轴扫 w，找皮是从哪里断的（袖口位置）。
        # t=0 肘、t=1 手尾；>1 = 手外面还有没有袖子。
        for side in [x for x in str(o.get("side", "L,R")).split(",") if x]:
            fo = arm.data.bones.get(f"DEF-forearm.{side}")
            hd = arm.data.bones.get(f"DEF-hand.{side}")
            if not (fo and hd):
                print(f"WALK {walk}.{side} NO_BONES")
                continue
            # 必须沿**骨链折线**取点，不能拿「肘→指尖」直线插值：手臂是弯的
            # （肘在身前下方、腕收回腹前），直线中段能偏出袖子 70mm，把 w 读成 0。
            ua = arm.data.bones.get(f"DEF-upper_arm.{side}") or fo
            nodes = [np.asarray(q, float) for q in (
                *world_seg(arm, ua), *world_seg(arm, fo), *world_seg(arm, hd))]
            dedup = [nodes[0]]
            for q in nodes[1:]:
                if np.linalg.norm(q - dedup[-1]) > 1e-6:
                    dedup.append(q)
            nodes = dedup
            segs = [float(np.linalg.norm(nodes[i + 1] - nodes[i])) for i in range(len(nodes) - 1)]
            cum = np.concatenate([[0.0], np.cumsum(segs)])
            total = float(cum[-1])

            def _unit(v):
                n = float(np.linalg.norm(v))
                return v / n if n > 1e-12 else v

            def at(u):
                s = u * total
                if s <= 0:
                    return nodes[0] + _unit(nodes[1] - nodes[0]) * s
                if s >= total:
                    return nodes[-1] + _unit(nodes[-1] - nodes[-2]) * (s - total)
                i = int(np.searchsorted(cum, s) - 1)
                f = (s - cum[i]) / (segs[i] or 1.0)
                return nodes[i] + (nodes[i + 1] - nodes[i]) * f

            seq = []
            for u in (-0.2, 0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.35):
                seq.append(f"{u:+.2f}:{w_at(at(u)):+.2f}")
            print(f"WALK {walk}.{side} arm_mm={total * 1000:.1f} " + " ".join(seq))
        return [], quiet, o

    rows = []
    for b in arm.data.bones:
        if not b.use_deform:
            continue
        piece_acc = {}
        bh, bt = world_seg(arm, b)            # 骨端世界坐标（三角面已是世界坐标；bone_geom 唯一口径）
        w_arr, per_arr = winding_batch(A, B, C, sample_points(bh, bt), tri_piece, len(pieces))
        ws = [float(x) for x in w_arr]
        for pi in range(len(pieces)):
            piece_acc[pi] = float(per_arr[:, pi].sum())
        w = float(np.median(ws))
        w_min = float(np.min(ws))
        pi, w_piece = dominant_piece(piece_acc, len(ws))
        pc = pieces[pi] if pi is not None else (None, -1, 0)
        n_out = sum(1 for x in ws if x < THIN_MIN)
        closed_pc = bool(piece_closed[pi]) if pi is not None else False
        conf = confidence_of(classify(w), n_out, closed_pc)
        rows.append(dict(bone=b.name, w=round(w, 3), w_min=round(w_min, 3),
                         piece=f"{pc[0]}#{pc[1]}" if pc[0] else None,
                         w_piece=round(w_piece, 3), n_out=n_out,
                         w_samples=[round(float(x), 2) for x in ws],
                         closed_piece=closed_pc, confidence=conf,
                         verdict=classify(w)))
    return rows, quiet, o


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    _r = _main(o)
    if isinstance(_r, int):        # NO_MESH 等早退：原来直接解包会 TypeError
        return _r
    rows, quiet, o = _r
    solid = [r for r in rows if r["verdict"] == "SOLID"]
    thin = [r for r in rows if r["verdict"] == "THIN"]
    out = [r for r in rows if r["verdict"] == "OUT"]
    doc = {"tool_rev": SOLID_REV, "solid_min": SOLID_MIN, "thin_min": THIN_MIN,
           "n_deform": len(rows), "solid": len(solid), "thin": len(thin), "out": len(out),
           "bones": rows}
    if not quiet:
        for r in sorted(rows, key=lambda r: r["w_min"]):
            print(f"BONE {r['bone']:<20} w={r['w']:>5.2f} w_min={r['w_min']:>5.2f} "
                  f"piece={r['piece']} w_piece={r['w_piece']:.2f} → {r['verdict']}")
    print(f"SOLID deform={len(rows)} SOLID={len(solid)} THIN={len(thin)} OUT={len(out)}")
    if o.get("out"):
        print(f"json → {write_json(o['out'], doc, indent=1)}")
    return 1 if ("strict" in o and (out or thin)) else 0   # 1=asset_fail（第三轮对齐 core.verdict.RC）


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main()))
