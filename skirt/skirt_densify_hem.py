"""skirt_densify_hem.py — 裙摆区域按 z 带做均匀加密（对照实验，复用 densify_core）

    blender -b <in.blend> --factory-startup -P skirt/skirt_densify_hem.py -- <out.blend> [CUTS=1] [ROUNDS=1] [ZHI=0.52] [ZLO=0.0]
    blender -b <in.blend> --factory-startup -P skirt/skirt_densify_hem.py -- stats [ZHI=0.52]

与同目录的 `skirt_densify.py`（并行会话的「换手处定向细分」）分工不同：
那个按权重梯度选边、只打换手处；这个按 z 带整片均匀加密，用来回答
「把摆口这一带整体加密到 h/2、h/3、h/4，拉伸和穿透各改善多少」。

注意：细分会插值 deform layer（权重平滑继承），但**不动烘焙的骨骼动画**。
所以变形本身会变成另一个结果，必须重新量，不能假设「边长变短 → 拉伸变小」。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import addon_utils
import bpy

from tools.weight import weight_densify_core as DC  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
STATS = argv and argv[0] == "stats"
if STATS:
    argv = argv[1:]

ZHI = float(os.environ.get("ZHI", "0.52"))
ZLO = float(os.environ.get("ZLO", "0.0"))
CUTS = int(os.environ.get("CUTS", "1"))
ROUNDS = int(os.environ.get("ROUNDS", "1"))

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
TARGETS = [bpy.data.objects[n] for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]


def stats():
    tot_v = tot_f = 0
    for ob in TARGETS:
        me = ob.data
        mw = ob.matrix_world
        zs = [(mw @ v.co).z for v in me.vertices]
        area = sum(p.area for p in me.polygons)
        sel_v = [i for i, z in enumerate(zs) if ZLO <= z < ZHI]
        sel_f = [p for p in me.polygons
                 if all(ZLO <= zs[i] < ZHI for i in p.vertices)]
        area_sel = sum(p.area for p in sel_f)
        import numpy as _np
        co = _np.array([(mw @ v.co)[:] for v in me.vertices])
        ev = _np.array([list(e.vertices) for e in me.edges], dtype=_np.int64)
        el = _np.linalg.norm(co[ev[:, 0]] - co[ev[:, 1]], axis=1)
        zsel = _np.array([ZLO <= z < ZHI for z in zs])
        lens = sorted(float(x) for x in el)
        lens_sel = sorted(float(x) for x in el[zsel[ev[:, 0]] & zsel[ev[:, 1]]])

        def q(a, p):
            return a[min(len(a) - 1, int(len(a) * p))] * 1000 if a else 0.0

        print("  %-14s V=%-6d F=%-6d area=%6.1f cm2 | z[%.2f,%.2f): V=%-5d F=%-5d area=%5.1f cm2"
              % (ob.name, len(me.vertices), len(me.polygons), area * 1e4, ZLO, ZHI,
                 len(sel_v), len(sel_f), area_sel * 1e4), flush=True)
        print("      edge all p50/p90/max = %.2f/%.2f/%.2f mm | region = %.2f/%.2f/%.2f mm"
              % (q(lens, .5), q(lens, .9), q(lens, .999), q(lens_sel, .5), q(lens_sel, .9), q(lens_sel, .999)),
              flush=True)
        tot_v += len(me.vertices)
        tot_f += len(me.polygons)
    print("  TOTAL V=%d F=%d" % (tot_v, tot_f), flush=True)


if STATS:
    stats()
    raise SystemExit(0)

for ob in TARGETS:
    me = ob.data
    mw = ob.matrix_world
    v0, f0 = len(me.vertices), len(me.polygons)

    def selector(bm, mesh, _mw=mw):
        bm.verts.ensure_lookup_table()
        return [e for e in bm.edges
                if ZLO <= (_mw @ e.verts[0].co).z < ZHI and ZLO <= (_mw @ e.verts[1].co).z < ZHI]

    picked = DC.subdivide(me, selector, cuts=CUTS, rounds=ROUNDS,
                          log=lambda s, _n=ob.name: print("  %s %s" % (_n, s), flush=True))
    print("  %s V %d→%d  F %d→%d  picked=%s" % (ob.name, v0, len(me.vertices), f0, len(me.polygons), picked),
          flush=True)

bpy.ops.wm.save_as_mainfile(filepath=argv[0])
print("DENS_SAVED", argv[0], flush=True)
