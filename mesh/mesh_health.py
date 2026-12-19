"""入口网格健康检查：只读报告，不改网格。建议 weld 但不自动执行。
用法: blender -b --factory-startup -P mesh_health.py -- <blend|glb> [--json out] [--dup 1e-4]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy,sys,json,os,math
from infrastructure.registry import limits as LIM
from core.topo import components as _components   # 并查集唯一实现（2026-12-14 收编）
from proc_io import write_json  # noqa: E402

def _argv():
    a=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    src=a[0]; out=None; dup=1e-4; i=1
    while i<len(a):
        if a[i]=="--json": out=a[i+1]; i+=2
        elif a[i]=="--dup": dup=float(a[i+1]); i+=2
        else: i+=1
    return src,out,dup

def load(src):
    if src.lower().endswith((".glb",".gltf")):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=src)
    else:
        bpy.ops.wm.open_mainfile(filepath=src)

def main():
    src,out_path,dup_th= _argv()
    load(src)
    meshes=[o for o in bpy.data.objects if o.type=='MESH' and len(o.data.vertices)>0]
    arm=[o for o in bpy.data.objects if o.type=='ARMATURE']
    V=sum(len(o.data.vertices) for o in meshes)
    F=sum(len(o.data.polygons) for o in meshes)
    tris=sum(1 for o in meshes for p in o.data.polygons if len(p.vertices)==3)
    # 重复顶点（按世界坐标，1e-4 网格哈希近似）
    dup_v=0; dup_pairs=0; grid={}
    cell=max(dup_th,1e-6)
    for o in meshes:
        mw=o.matrix_world
        for v in o.data.vertices:
            c=mw@v.co
            k=(round(c.x/cell),round(c.y/cell),round(c.z/cell))
            if k in grid: dup_pairs+=1
            else: grid[k]=1
            grid[k]+=0
    dup_v=dup_pairs
    # 连通岛（边并查集，跨对象不合并）——2026-12-14 改走 core.topo.components（唯一实现）。
    # 旧实现自写 find/union；这里只用「壳数 / 各壳顶点数」，两种根编号（旧=顶点下标、
    # 新=按体积重编号）互不可比，但计数与大小逐位相同（tests/test_uf_migrations.py 帧住）。
    isl_counts=[]; isl_sizes=[]
    for o in meshes:
        me=o.data; n=len(me.vertices)
        _lab, _sizes = _components(n, [(e.vertices[0], e.vertices[1]) for e in me.edges])
        isl_counts.append(len(_sizes)); isl_sizes.extend(int(x) for x in _sizes)
    isl_counts_total=sum(isl_counts)
    isl_sizes.sort()
    med=isl_sizes[len(isl_sizes)//2] if isl_sizes else 0
    mx=isl_sizes[-1] if isl_sizes else 0
    fv=tris/V if V else 0
    dup_rate=dup_v/V if V else 0
    r={"asset":os.path.basename(src),"meshes":len(meshes),"armatures":len(arm),
       "verts":V,"faces":F,"tri_ratio":round(tris/F,4) if F else 0,"fv_ratio":round(fv,3),
       "dup_vert_rate":round(dup_rate,4),"islands":isl_counts_total,
       "island_median":med,"island_max":mx,"weld_thresh":dup_th}
    reasons=[]; weld=False; hint=None
    if med and med<8:
        reasons.append("连通岛中位 %d <8 顶点（面片汤）"%med); weld=True
    if LIM.over("mesh_health", "fv", fv):
        reasons.append("三角面/顶点 %.2f <1（顶点冗余）"%fv); weld=True
    if LIM.over("mesh_health", "dup_rate", dup_rate):
        reasons.append("重复顶点率 %.1f%% ≥50%%"%(dup_rate*100)); weld=True
    elif not LIM.over("mesh_health", "dup_hint", dup_rate) and not weld:
        hint="重复率 %.0f%% 但岛中位 %d 正常，多为 UV seam，建议按材质/UV 分组焊或保持不焊"%(dup_rate*100,med)
    r["suggest_weld"]=weld
    r["reasons"]=reasons
    if hint: r["dup_hint"]=hint
    bad=(LIM.over("mesh_health", "dup_rate", dup_rate)
         or bool(med and LIM.over("mesh_health", "med_edge_mm", med))
         or LIM.over("mesh_health", "fv", fv))
    r["verdict"]="BAD" if bad else ("WARN" if (weld or hint) else "HEALTHY")
    r["note"]="只读报告；weld 须在资产入口显式决定，不自动改网格"
    print("HEALTH "+json.dumps(r,ensure_ascii=False))
    if out_path:
        write_json(out_path, r, indent=2)

if __name__ == "__main__":
    main()
