# -*- coding: utf-8 -*-
"""normals_audit.py — 布片朝向体检：哪一片是「网格翻面」，哪一片是「重复」

    blender -b asset.blend --python normals_audit.py -- [--out r.json] [--fix-flip out.blend] [--quiet]

为什么要有（docs/780）：`bone_solid --walk arm` 在芳乃右臂 t=+0.8 读出 **w = −1.03**。
负的缠绕数只有一种解释：**这一片的朝向和身体相反**（flip 掉的面片），它不是「没包住」，
而是「包反了」——两者修法完全相反，必须先分开。

判据（每片独立，靠 GWN 自证，不需要人工看图）：
  `w_self` = 用**该片自己的三角形**对**该片包围盒中心**求缠绕数
      ≈ +1 ⇒ `OUTWARD`（闭合且朝向正确）
      ≈ −1 ⇒ `FLIPPED`（闭合但整片翻转）
      ≈ 0  ⇒ `OPEN`（开口薄片/不闭合，w 无意义——`docs/776` 已证这批资产全是这种）
      |w| ≈ 2 ⇒ `DOUBLE`（重复面，同一位置铺了两层）
  `dups`  = 顶点集合完全相同的三角面对数（重复面会让 w 减半或翻号）

`--fix-flip` 只翻 `FLIPPED` 的片（`bmesh.ops.reverse_faces`），另存新 blend；
`OPEN`/`DOUBLE` 不自动改——开口片翻面只会把问题挪个位置，重复面要删面，都该人看。
"""
import json
import sys
from pathlib import Path

try:
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from proc_io import write_json  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402

NORMALS_REV = 1
FLIP_W = -0.5          # w_self 低于此值 ⇒ 判翻面
OUT_W = 0.5            # 高于此值 ⇒ 朝向正确且闭合


def classify_piece(w_self, closed, dups):
    """朝向分档。`closed`=该片无边界边。开口片的 w 不参与翻面判定。"""
    if dups:
        return "DOUBLE"
    if not closed:
        return "OPEN"
    if w_self <= FLIP_W:
        return "FLIPPED"
    if w_self >= OUT_W:
        return "OUTWARD"
    return "WEAK"


def dup_pairs(tris):
    """顶点集合完全相同的三角面对数（顺序无关）。"""
    seen, dups = {}, 0
    for t in tris:
        k = tuple(sorted(int(x) for x in t))
        if k in seen:
            dups += 1
        else:
            seen[k] = 1
    return dups


def omega_sum(pts, tris, q):
    """三角形集合 tris（顶点表 pts）对 q 的有符号立体角和。纯 numpy，便于钉测试。"""
    A, B, C = pts[tris[:, 0]] - q, pts[tris[:, 1]] - q, pts[tris[:, 2]] - q
    la, lb, lc = (np.linalg.norm(x, axis=1) for x in (A, B, C))
    num = np.einsum("ij,ij->i", A, np.cross(B, C))
    den = la * lb * lc + np.einsum("ij,ij->i", A, B) * lc + \
        np.einsum("ij,ij->i", A, C) * lb + np.einsum("ij,ij->i", B, C) * la
    return float(np.sum(2.0 * np.arctan2(num, den)))


def flag(o, *names):
    """`--fix-flip` 在 parse_kv_argv 里保留连字符（key='fix-flip'），两种写法都认。"""
    return any(n in o for n in names)


def _main(o):
    from bone.bone_inside import island_of_faces
    from bone.bone_solid import _tris_of
    from riglib import mesh_children, pick_armature

    quiet = "quiet" in o
    arm = pick_armature()
    meshes = mesh_children(arm)
    rows, fixes = [], []
    for ob in meshes:
        co, tris = _tris_of(ob)
        isl_v = island_of_faces(len(co), [tuple(p.vertices) for p in ob.data.polygons])
        tri_isl = np.array([isl_v[t[0]] for t in tris], dtype=np.int64)
        # 边界边：每条边被几个三角面用
        ec = {}
        for t in tris:
            for a in range(3):
                e = (min(int(t[a]), int(t[(a + 1) % 3])), max(int(t[a]), int(t[(a + 1) % 3])))
                ec[e] = ec.get(e, 0) + 1
        for k in np.unique(tri_isl):
            idx = np.nonzero(tri_isl == k)[0]
            sub = tris[idx]
            verts = np.unique(sub)
            ctr = co[verts].mean(axis=0)
            w_self = omega_sum(co, sub, ctr) / (4 * np.pi)
            edges = {}
            for t in sub:
                for a in range(3):
                    e = (min(int(t[a]), int(t[(a + 1) % 3])), max(int(t[a]), int(t[(a + 1) % 3])))
                    edges[e] = edges.get(e, 0) + 1
            closed = all(v == 2 for v in edges.values())
            dups = dup_pairs(sub)
            rows.append(dict(obj=ob.name, piece=int(k), tris=int(len(sub)),
                             verts=int(len(verts)), w_self=round(float(w_self), 3),
                             closed=bool(closed), dups=int(dups),
                             verdict=classify_piece(w_self, closed, dups)))
            if classify_piece(w_self, closed, dups) == "FLIPPED":
                fixes.append((ob, idx))
    return rows, fixes, quiet, o


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    rows, fixes, quiet, o = _main(o)
    from riglib import pick_armature
    arm = pick_armature()
    bad = [r for r in rows if r["verdict"] in ("FLIPPED", "DOUBLE")]
    if not quiet:
        for r in sorted(rows, key=lambda r: (r["verdict"] not in ("FLIPPED", "DOUBLE"),
                                             r["w_self"])):
            print(f"PIECE {r['obj']}#{r['piece']:<3} tris={r['tris']:<6} closed={int(r['closed'])} "
                  f"w_self={r['w_self']:>6.2f} dups={r['dups']:<3} → {r['verdict']}")
    print(f"NORMALS pieces={len(rows)} FLIPPED={sum(r['verdict'] == 'FLIPPED' for r in rows)} "
          f"DOUBLE={sum(r['verdict'] == 'DOUBLE' for r in rows)} "
          f"OPEN={sum(r['verdict'] == 'OPEN' for r in rows)}")

    # 朝向一致性：用 recalc_face_normals 让「共享边两侧绕序相反」成立。
    # 为什么不用「背离质心」投票：四肢离身体中心很远，外侧面的法线朝哪边全看它在
    # 哪一侧，实测一口气翻掉 19,641 个面（40%），比不修还糟——这条是踩过的坑。
    # 对开口薄片，全局符号是任意的，但**片内一致**才是 w 有意义的前提。
    if flag(o, "fix-consistency", "fix_consistency"):
        import bmesh
        from riglib import mesh_children as _mc

        for ob in _mc(arm):
            me = ob.data
            if not me.polygons:
                continue
            before = np.array([tuple(p.normal) for p in me.polygons])
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            bm.to_mesh(me)
            bm.free()
            me.update()
            after = np.array([tuple(p.normal) for p in me.polygons])
            flipped = int((np.einsum("ij,ij->i", before, after) < 0).sum())
            print(f"FIXED {ob.name} flipped_faces={flipped}/{len(me.polygons)}")
        if flag(o, "fix-flip", "fix_flip"):
            tgt = o.get("fix-flip") or o.get("fix_flip")
            bpy.ops.wm.save_as_mainfile(filepath=str(Path(tgt).resolve()))
            print(f"WROTE {tgt}")

    # 整片翻（只在明确判出 FLIPPED 时用）
    if flag(o, "fix-flip", "fix_flip") and fixes and not flag(o, "fix-consistency", "fix_consistency"):
        import bmesh
        for ob, idx in fixes:
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bm.faces.ensure_lookup_table()
            bmesh.ops.reverse_faces(bm, faces=[bm.faces[i] for i in idx if i < len(bm.faces)])
            bm.to_mesh(ob.data)
            bm.free()
        print(f"FIXED flipped_pieces={len(fixes)}")
        tgt = o.get("fix-flip") or o.get("fix_flip")
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(tgt).resolve()))
        print(f"WROTE {tgt}")

    if o.get("out"):
        p = Path(o["out"])
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json(p, {"tool_rev": NORMALS_REV, "pieces": rows}, indent=1)
        print(f"json → {p}")
    return 3 if ("strict" in o and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
