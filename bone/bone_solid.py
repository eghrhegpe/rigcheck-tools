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
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import riglib
import json
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import write_json, parse_kv_argv  # noqa: E402

SOLID_REV = 1
SAMPLE_T = (0.08, 0.22, 0.36, 0.5, 0.64, 0.78, 0.92)
SOLID_MIN = 0.5
THIN_MIN = 0.1


def sample_points(head, tail, ts=SAMPLE_T):
    return riglib.sample_bone_points(head, tail, ts)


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


def dominant_piece(piece_acc, n_samples):
    """累计贡献最大的壳：(piece_id, 平均每采样贡献)。空 → (None, 0.0)。

    2026-12-19 修：原来 best 取的是「某一次采样里单壳贡献最大」，切换采样点后可能
    被不同壳轮流拿走，归属不稳。这里按全采样累计贡献选，w_piece = 累计/采样数。
    """
    if not piece_acc or not n_samples:
        return None, 0.0
    pi = max(piece_acc, key=piece_acc.get)
    return pi, float(piece_acc[pi]) / n_samples


def confidence_of(verdict, n_out, closed_piece):
    """置信度：SOLID + 没有 OUT 采样 + 壳水密 = high；其余按证据降档。"""
    if verdict != "SOLID":
        return "low"
    if n_out > 0:
        return "low"
    return "high" if closed_piece else "mid"


def _tris_of(ob):
    """三角化后的世界坐标三角面 + 每个三角面所属壳 id。"""
    me = ob.data
    me.calc_loop_triangles()
    mw = ob.matrix_world
    co = np.array([tuple(mw @ v.co) for v in me.vertices], dtype=float)
    tris = np.array([tuple(t.vertices) for t in me.loop_triangles], dtype=np.int64)
    return co, tris


def _main(o):
    from riglib import mesh_children, pick_armature

    quiet = "quiet" in o
    arm = pick_armature()
    meshes = mesh_children(arm)
    if not meshes:
        print("NO_MESH")
        return 2

    # 全部三角面摊平成一张「三角汤」：GWN 不要求网格连通，这正是它的用处
    from bone_inside import island_of_faces

    allpts, alltris, tri_piece_parts = [], [], []
    pieces = []          # [(obj.name, island_id, n_tris)]
    piece_closed = []    # 每壳是否水密（每条无向边恰好两个面）
    off = 0
    aw = arm.matrix_world          # 三角面已是世界坐标；骨端也必须过 matrix_world
    for ob in meshes:
        co, tris = _tris_of(ob)
        polys = [tuple(p.vertices) for p in ob.data.polygons]
        isl_v = island_of_faces(len(co), polys)
        tri_isl = np.array([isl_v[t[0]] for t in tris], dtype=np.int64)
        edge_ec = {}
        for poly in polys:
            ec = edge_ec.setdefault(isl_v[poly[0]], {})
            for a in range(len(poly)):
                u, vv = poly[a], poly[(a + 1) % len(poly)]
                key = (u, vv) if u < vv else (vv, u)
                ec[key] = ec.get(key, 0) + 1
        mapping = {}
        for k in np.unique(tri_isl):
            mapping[int(k)] = len(pieces)
            pieces.append((ob.name, int(k), int((tri_isl == k).sum())))
            piece_closed.append(all(v == 2 for v in edge_ec.get(int(k), {}).values()))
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
        a, bb, c = A - q, B - q, C - q
        la, lb, lc = (np.linalg.norm(x, axis=1) for x in (a, bb, c))
        num = np.einsum("ij,ij->i", a, np.cross(bb, c))
        den = la * lb * lc + np.einsum("ij,ij->i", a, bb) * lc + \
            np.einsum("ij,ij->i", a, c) * lb + np.einsum("ij,ij->i", bb, c) * la
        return float(np.sum(2.0 * np.arctan2(num, den)) / (4 * np.pi))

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
            nodes = [np.array(aw @ p) for p in (
                ua.head_local, ua.tail_local, fo.head_local, fo.tail_local,
                hd.head_local, hd.tail_local)]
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
        ws, piece_acc = [], {}
        bh, bt = aw @ b.head_local, aw @ b.tail_local
        for q in sample_points(np.array(bh), np.array(bt)):
            a, bb, c = A - q, B - q, C - q
            la, lb, lc = (np.linalg.norm(x, axis=1) for x in (a, bb, c))
            num = np.einsum("ij,ij->i", a, np.cross(bb, c))
            den = la * lb * lc + np.einsum("ij,ij->i", a, bb) * lc + \
                np.einsum("ij,ij->i", a, c) * lb + np.einsum("ij,ij->i", bb, c) * la
            omega = 2.0 * np.arctan2(num, den)
            ws.append(winding_from_omega(omega))
            per = np.bincount(tri_piece, weights=omega, minlength=len(pieces)) / (4 * np.pi)
            for pi, wv in enumerate(per):
                piece_acc[pi] = piece_acc.get(pi, 0.0) + float(wv)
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
    return 3 if ("strict" in o and (out or thin)) else 0


if __name__ == "__main__":
    sys.exit(main())
