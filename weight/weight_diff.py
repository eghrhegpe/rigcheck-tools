# -*- coding: utf-8 -*-
"""weight_diff.py — 四同对照：两版权重在同一姿势下的位移差 + 各自读数

    blender -b A.blend --python weight_diff.py -- --other B.blend \
        --bones DEF-spine.002,DEF-upper_arm.L --degs -70,70 --json d.json

为什么要有（ADR-009 §二十.29）：G2 覆盖率、G6 拉伸倍数都看不出「权重塌成单骨但
每个顶点和仍是 1.0」——实测把 5+ 影响截到 4 再重归一化，权重和 0.99999–1.00000 全过，
120° 姿势下 2880 个顶点位移、最大 4.79% bbox 对角线。唯一抓得住的是**同姿势位移差**。

读法：
  disp_p99_mm / disp_max_mm —— 同姿势两版顶点位置差，>1mm 就不是同一件在动
  disp_max_bbox_pct         —— 占 bbox 对角线百分比（跨资产唯一可比的绝对量）
  hot_a / hot_b             —— 两版各自 ≥2.5× 的边数（一边读数变好、位移却跑了 = 假绿）
  flip_pairs                —— 两版面朝向相反的对数（G7 口径的对照版）
同网格判据：同名件、顶点数一致、rest 坐标 max 差 ≤0.5mm，否则 TOPO_MISMATCH 退出。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import json
import sys
from pathlib import Path

HOT_RATIO = 2.5
MIN_EDGE = 0.002


def _parse(argv):
    o, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                o[k] = argv[i + 1]
                i += 2
            else:
                o[k] = True
                i += 1
        else:
            i += 1
    return o


def _range(s, default):
    if not s:
        return default
    out = []
    for part in str(s).split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            bits = part.split(":")
            if len(bits) == 3:
                out.extend(range(int(bits[0]), int(bits[1]) + 1, int(bits[2])))
            else:
                out.extend(range(int(bits[0]), int(bits[1]) + 1))
        else:
            out.append(int(float(part)))
    return out or default


def _collect(bones, degs):
    """在当前已打开的 blend 上按 bones×degs 摆姿势，收顶点世界坐标 + 拓扑。"""
    import bpy
    import numpy as np
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pose import pose_sweep as ps

    arm = None
    for ob in bpy.data.objects:
        if ob.type == "ARMATURE" and all(ob.data.bones.get(b) for b in bones):
            arm = ob
            break
    if arm is None:
        for ob in bpy.data.objects:
            if ob.type == "ARMATURE" and any(ob.data.bones.get(b) for b in bones):
                arm = ob
                break
    if arm is None:
        return None, None, "NO_ARMATURE"

    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 0]
    rest, topo, edges, faces = {}, {}, {}, {}
    for m in meshes:
        mw = m.matrix_world
        rest[m.name] = np.array([(mw @ v.co)[:] for v in m.data.vertices], dtype=np.float64)
        topo[m.name] = len(m.data.vertices)
        edges[m.name] = np.array([tuple(e.vertices) for e in m.data.edges], dtype=np.int64)
        faces[m.name] = np.array([[pp.vertices[0], pp.vertices[1], pp.vertices[2]]
                                  for pp in m.data.polygons if len(pp.vertices) >= 3],
                                 dtype=np.int64)

    allc = np.vstack(list(rest.values())) if rest else np.zeros((1, 3))
    diag = float(np.linalg.norm(allc.max(axis=0) - allc.min(axis=0)))

    posed = {}
    for bone in bones:
        for deg in degs:
            tag = "%s|%+.0f" % (bone, deg)
            ps._pose2(arm, bone, float(deg), 0.0)
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            co = {}
            for m in meshes:
                ev = m.evaluated_get(dg)
                me = ev.to_mesh()
                co[m.name] = np.array([(m.matrix_world @ v.co)[:] for v in me.vertices],
                                      dtype=np.float64)
                ev.to_mesh_clear()
            posed[tag] = co
    ps._clear(arm)
    return {"rest": rest, "posed": posed, "edges": edges, "faces": faces,
            "topo": topo, "diag": diag}, arm.name, None


def _hot(co, rest, edges):
    import numpy as np
    n = 0
    for name, c1 in co.items():
        c0 = rest.get(name)
        e = edges.get(name)
        if c0 is None or e is None or e.size == 0:
            continue
        l0 = np.linalg.norm(c0[e[:, 0]] - c0[e[:, 1]], axis=1)
        l1 = np.linalg.norm(c1[e[:, 0]] - c1[e[:, 1]], axis=1)
        ok = l0 >= MIN_EDGE
        r = np.zeros_like(l0)
        r[ok] = l1[ok] / l0[ok]
        n += int((r >= HOT_RATIO).sum())
    return n


def _flips(ca, cb, rest, faces):
    """两版面朝向相反的对数（按面法线符号）。"""
    import numpy as np
    n = 0
    for name, tri in faces.items():
        if name not in ca or tri.size == 0:
            continue
        def nrm(c):
            v = np.stack([c[tri[:, 0]], c[tri[:, 1]], c[tri[:, 2]]], axis=1)
            nn = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
            ln = np.linalg.norm(nn, axis=1)
            ln[ln < 1e-12] = 1.0
            return nn / ln[:, None]
        nr, na, nb = nrm(rest[name]), nrm(ca[name]), nrm(cb[name])
        sa = (na * nr).sum(axis=1)
        sb = (nb * nr).sum(axis=1)
        n += int(((sa > 0) & (sb < 0)).sum() + ((sa < 0) & (sb > 0)).sum())
    return n


def main(argv=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if argv is None else argv
    o = _parse(argv)
    import bpy
    import numpy as np

    other = o.get("other")
    if not other:
        print("--other 必填", file=sys.stderr)
        return 2
    bones = [b.strip() for b in str(o.get("bones", "DEF-spine.002")).split(",") if b.strip()]
    degs = _range(o.get("degs", "-70,70"), [-70, 70])

    a_path = Path(bpy.data.filepath)
    data_a, arm_a, err = _collect(bones, degs)
    if err:
        print("× A 侧 %s" % err, file=sys.stderr)
        return 2

    bpy.ops.wm.open_mainfile(filepath=str(Path(other).resolve()))
    data_b, arm_b, err = _collect(bones, degs)
    if err:
        print("× B 侧 %s" % err, file=sys.stderr)
        return 2

    rest_a, rest_b = data_a["rest"], data_b["rest"]
    edges_a = data_a["edges"]
    diag = data_a["diag"]
    common = sorted(set(rest_a) & set(rest_b))
    mismatch = []
    for n in common:
        if rest_a[n].shape != rest_b[n].shape:
            mismatch.append(n)
            continue
        d = float(np.abs(rest_a[n] - rest_b[n]).max())
        if d > 0.0005:
            mismatch.append("%s(%.2fmm)" % (n, d * 1000))

    out = {"a": a_path.name, "b": Path(other).name, "arm_a": arm_a, "arm_b": arm_b,
           "bones": bones, "degs": degs, "bbox_diag_mm": round(diag * 1000, 1),
           "parts_a": len(rest_a), "parts_b": len(rest_b),
           "only_a": sorted(set(rest_a) - set(rest_b))[:8],
           "only_b": sorted(set(rest_b) - set(rest_a))[:8],
           "topo_mismatch": mismatch[:8], "topo_ok": not mismatch, "cells": {}}

    if mismatch:
        print("TOPO_MISMATCH %d 件（%s）——不同网格，位移差无意义"
              % (len(mismatch), ", ".join(mismatch[:4])))
        if o.get("json"):
            Path(o["json"]).parent.mkdir(parents=True, exist_ok=True)
            Path(o["json"]).write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
        return 3

    for tag, ca in data_a["posed"].items():
        cb = data_b["posed"].get(tag)
        if cb is None:
            continue
        all_d = np.zeros(0)
        worst_part, worst = "", 0.0
        for n in common:
            da, db = ca[n], cb[n]
            if da.shape != db.shape:
                continue
            d = np.linalg.norm(da - db, axis=1)
            if d.size and float(d.max()) > worst:
                worst, worst_part = float(d.max()), n
            all_d = np.concatenate([all_d, d])
        row = {"part": worst_part,
               "disp_p99_mm": round(float(np.quantile(all_d, 0.99)) * 1000, 2) if all_d.size else 0.0,
               "disp_max_mm": round(float(all_d.max()) * 1000, 2) if all_d.size else 0.0,
               "disp_max_bbox_pct": round(100.0 * float(all_d.max()) / diag, 2) if all_d.size else 0.0,
               "hot_a": _hot(ca, rest_a, edges_a),
               "hot_b": _hot(cb, rest_b, edges_a),
               "flip_pairs": _flips(ca, cb, rest_a, data_a["faces"])}
        out["cells"][tag] = row
        print("%-22s disp max %.2fmm (%.2f%% bbox)  p99 %.2fmm  hot %d→%d  flip %d"
              % (tag, row["disp_max_mm"], row["disp_max_bbox_pct"], row["disp_p99_mm"],
                 row["hot_a"], row["hot_b"], row["flip_pairs"]))

    if o.get("json"):
        Path(o["json"]).parent.mkdir(parents=True, exist_ok=True)
        Path(o["json"]).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print("→ %s" % o["json"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
