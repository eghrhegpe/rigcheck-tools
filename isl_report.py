# 摘自 rigcheck-binding/千恋万花-朝武芳乃/绑定过程石山/isl_report.py（绑定区清空，2026-12-10 抽入工具仓）
"""列出交付网格的连通块（岛）画像：顶点数 / bbox / 优势骨分布。"""
import bpy, sys, json
from collections import defaultdict
import numpy as np

argv = sys.argv[sys.argv.index("--")+1:]
bpy.ops.wm.open_mainfile(filepath=argv[0])
arm = next(o for o in bpy.data.objects if o.type=="ARMATURE" and any(b.name.startswith("DEF-") for b in o.data.bones))
mesh = max((o for o in bpy.data.objects if o.type=="MESH" and any(m.type=="ARMATURE" and m.object==arm for m in o.modifiers)), key=lambda o: len(o.data.vertices))
N=len(mesh.data.vertices)
par=list(range(N))
def find(a):
    while par[a]!=a:
        par[a]=par[par[a]]; a=par[a]
    return a
for e in mesh.data.edges:
    ra,rb=find(e.vertices[0]),find(e.vertices[1])
    if ra!=rb: par[ra]=rb
lab=np.array([find(i) for i in range(N)])
co=np.empty(N*3); mesh.data.vertices.foreach_get("co",co); co=co.reshape(-1,3)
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
