# 摘自 rigcheck-binding/千恋万花-朝武芳乃/绑定过程石山/isl_report.py（绑定区清空，2026-12-10 抽入工具仓）
"""列出交付网格的连通块（壳）画像：顶点数 / bbox / 优势骨分布。"""
import bpy, sys, json
from collections import defaultdict
import numpy as np
import os as _o
sys.path.insert(0, _o.path.dirname(_o.path.dirname(_o.path.abspath(__file__))))
sys.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402
from core.cli import payload as _argv  # noqa: E402

argv = _argv()
bpy.ops.wm.open_mainfile(filepath=argv[0])
arm = next(o for o in bpy.data.objects if o.type=="ARMATURE" and any(b.name.startswith("DEF-") for b in o.data.bones))
mesh = pick_largest_skinned_mesh(arm)
N=len(mesh.data.vertices)
from core.topo import components  # 唯一实现：core/topo.py（并查集）
from riglib import rest_coords  # noqa: E402
lab, _isl_sizes = components(N, [(e.vertices[0], e.vertices[1]) for e in mesh.data.edges])
co=rest_coords(mesh)
mw=np.array(mesh.matrix_world); wpos=co@mw[:3,:3].T+mw[:3,3]
dom=[]
for v in mesh.data.vertices:
    best,bw="",0.0
    for g in v.groups:
        nm=mesh.vertex_groups[g.group].name
        if g.weight>bw: best,bw=nm,g.weight
    dom.append(best)
dom=np.array(dom,dtype=object)
ids,cnts=np.unique(lab,return_counts=True)
order=np.argsort(-cnts)
print("总顶点数",N,"块数",len(ids))
for k in order[:12]:
    i=int(ids[k]); sel=np.where(lab==i)[0]
    bb=wpos[sel]
    bc=defaultdict(int)
    for v in sel: bc[dom[v]]+=1
    top=", ".join(f"{b}:{c}" for b,c in sorted(bc.items(),key=lambda kv:-kv[1])[:4])
    print(f"  island {i}: n={cnts[k]:6d} bbox x[{bb[:,0].min():+.3f},{bb[:,0].max():+.3f}] "
          f"y[{bb[:,1].min():+.3f},{bb[:,1].max():+.3f}] z[{bb[:,2].min():+.3f},{bb[:,2].max():+.3f}]  {top}")
