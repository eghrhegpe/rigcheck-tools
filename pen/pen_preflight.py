"""穿透测量前的"尺子体检"：在跑 pen_ruler 之前先判这个网格配不配被量。

    blender -b <file.blend> --python-exit-code 1 -P pen_preflight.py -- <obj1> [obj2 ...]

为什么要它：pen_ruler 的"射线奇偶 + 补洞"前提是**壳闭合、单一连通体**。
历史上两次假读数都是这个前提破了没报错：part_4 碎成 437 个连通体（3182 个重合点没焊），
腿件自带骨盆桩导致裙腰恒报 76 处。前置体检把这两类问题挡在数字之前。

度量本身不重写：直接 import quad-retopology 技能的 `retopo_core`（纯 numpy）。
只取拓扑子集（components / boundary_loops / duplicate_verts / nonmanifold_*），
四边面、极点、边流那套对 Tripo 三角汤没有意义，不纳入门槛。
"""
from __future__ import annotations

import os
import sys

import bpy
import numpy as np

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from paths_hash import REPO_ROOT  # noqa: E402  仓库根唯一事实源
SKILL = os.environ.get("QUAD_SKILL") or str(REPO_ROOT.parent / "_ref" / "quad-retopology")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from core.cli import payload as _argv  # noqa: E402
import retopo_core as rc  # noqa: E402

GATES = {
    "topology.components": ("<=", int(os.environ.get("MAX_COMPONENTS", "1"))),
    "topology.duplicate_verts": ("<=", 0),
    "topology.nonmanifold_edges": ("<=", 0),
    "topology.nonmanifold_verts": ("<=", 0),
    # 开口数不是 0：裙腰/袖口本来就有洞，pen_ruler 会补。只要求少到能一眼核对。
    "topology.boundary_loops": ("<=", int(os.environ.get("MAX_LOOPS", "8"))),
}


WELD = float(os.environ.get("WELD", "0.00005"))   # 与 pen_ruler.closed() 的 remove_doubles 同口径


def mesh_arrays(ob, weld=None):
    """取世界系顶点/面。默认按 0.05mm 焊一遍——尺子 closed() 就是这么干的，
    体检必须验"焊完之后"的壳，否则会拿碎片数去否决一把本来会自愈的尺子。"""
    import bmesh
    weld = WELD if weld is None else weld
    mw = ob.matrix_world
    bm = bmesh.new()
    bm.from_object(ob, bpy.context.evaluated_depsgraph_get())
    bm.transform(mw)
    if weld > 0:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    bm.verts.ensure_lookup_table()
    V = np.array([v.co[:] for v in bm.verts], dtype=np.float64)
    F = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    return V, F


def check(names, quiet=False):
    """给别的脚本当库用：返回 True/False，不退出进程。"""
    ok = True
    for nm in names:
        ob = bpy.data.objects.get(nm)
        if ob is None or ob.type != "MESH":
            if not quiet:
                print("PREFLIGHT %s MISSING" % nm)
            ok = False
            continue
        try:
            V, F = mesh_arrays(ob)
            rep = rc.analyze(V, np.array(F), gates=dict(GATES), return_fields=False)
            t = rep.get("topology", {})
            rows = rc.evaluate_gates(rep, dict(GATES), defaults={})
            bad = [r for r in rows if r["gate"] in GATES and r.get("pass") is False]
        except Exception as e:                                   # 度量本身崩了也不能放行
            if not quiet:
                print("PREFLIGHT %s ERROR %s" % (nm, e))
            ok = False
            continue
        if not quiet:
            print("PREFLIGHT %-14s components=%3d boundary_loops=%3d dup=%4d nm_v=%d %s"
                  % (nm, t.get("components", -1), t.get("boundary_loops", -1),
                     t.get("duplicate_verts", -1), t.get("nonmanifold_verts", -1),
                     "PASS" if not bad else "FAIL " + ",".join(r["gate"].split(".")[-1] for r in bad)))
        if bad:
            ok = False
    return ok


def main(names):
    rc_ok = True
    for nm in names:
        ob = bpy.data.objects.get(nm)
        if ob is None or ob.type != "MESH":
            print("PREFLIGHT %s MISSING" % nm)
            rc_ok = False
            continue
        V, F = mesh_arrays(ob)
        rep = rc.analyze(V, np.array(F), gates=dict(GATES), return_fields=False)
        t = rep.get("topology", {})
        rows = rc.evaluate_gates(rep, dict(GATES), defaults={})
        bad = ["%s=%s(<=%s)" % (r["gate"].split(".")[-1], r.get("value"), r["limit"])
               for r in rows if r["gate"] in GATES and r.get("pass") is False]
        print("PREFLIGHT %-14s verts=%4d faces=%4d components=%3d boundary_loops=%3d dup=%4d nonmanifold_e/v=%d/%d %s"
              % (nm, t.get("verts", -1), t.get("faces", -1), t.get("components", -1),
                 t.get("boundary_loops", -1), t.get("duplicate_verts", -1),
                 t.get("nonmanifold_edges", -1), t.get("nonmanifold_verts", -1),
                 "PASS" if not bad else "FAIL " + ",".join(bad)))
        if bad:
            print("PREFLIGHT_HINT %s 数据不可信：先焊点只保留闭合单壳，再跑 pen_ruler" % nm)
            rc_ok = False
    return 0 if rc_ok else 1      # 库模块不 sys.exit：有调用方拿它当 checker 用


if __name__ == "__main__":
    a = _argv()
    raise SystemExit(main(a or ["tripo_part_4", "tripo_part_7", "tripo_part_1", "tripo_part_2"]))
