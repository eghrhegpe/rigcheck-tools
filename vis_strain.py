import bpy, sys, json, numpy as np
from mathutils import Matrix, Vector
a=sys.argv[sys.argv.index("--")+1:]
SRC,MODE,TAG=a[0],a[1],a[2]
bpy.ops.wm.open_mainfile(filepath=SRC)
arm=max([o for o in bpy.data.objects if o.type=='ARMATURE'],key=lambda x:len(x.data.bones))
ob=max([o for o in bpy.data.objects if o.type=='MESH' and any(m.type=='ARMATURE' for m in o.modifiers)],key=lambda o:len(o.data.vertices))
names=[g.name for g in ob.vertex_groups]; gi={n:i for i,n in enumerate(names)}
nv=len(ob.data.vertices); W0=np.zeros((nv,len(names)))
for i,v in enumerate(ob.data.vertices):
    for g in v.groups: W0[i,g.group]=g.weight
co=np.array([(ob.matrix_world@v.co)[:] for v in ob.data.vertices])
Z=co[:,2]*1000; X=co[:,0]*1000
top0=[names[i] for i in W0.argmax(1)]
FOOT=("DEF-foot.L","DEF-foot.R","DEF-toe.L","DEF-toe.R")
BASE=("DEF-thigh.L","DEF-thigh.L.001","DEF-thigh.R","DEF-thigh.R.001","DEF-shin.L","DEF-shin.L.001",
      "DEF-shin.R","DEF-shin.R.001","DEF-pelvis.L","DEF-pelvis.R")
lock=np.array([(t in FOOT) and W0[i].max()>0.5 for i,t in enumerate(top0)])
print("LOCK 鞋面顶点 %d (z %.0f-%.0f)"%(lock.sum(),Z[lock].min(),Z[lock].max()))
W=W0.copy()
if MODE=="glow":
    bones=[]
    for bn in BASE+FOOT:
        b=arm.data.bones.get(bn)
        if b is None: continue
        h=arm.matrix_world@b.head_local; t=arm.matrix_world@b.tail_local
        bones.append((bn,np.array(h[:]),np.array(t[:]),bn in FOOT))
    def segd(p,aa,bb):
        ab=bb-aa; tt=np.clip(np.dot(p-aa,ab)/max(np.dot(ab,ab),1e-9),0,1); return np.linalg.norm(p-(aa+tt*ab))
    LEGSET={"DEF-thigh.L","DEF-thigh.L.001","DEF-thigh.R","DEF-thigh.R.001","DEF-shin.L","DEF-shin.L.001",
            "DEF-shin.R","DEF-shin.R.001","DEF-pelvis.L","DEF-pelvis.R"}
    isleg=np.array([t in LEGSET for t in top0])
    reg=np.where(isleg&(~lock))[0]
    AX=((arm.matrix_world@arm.data.bones["DEF-thigh.L"].head_local).x+(arm.matrix_world@arm.data.bones["DEF-thigh.R"].head_local).x)/2
    print("AXIS_X %.3f m"%AX)
    print("REGION 按骨标签取区：%d 顶点（z %.0f-%.0f）"%(len(reg),Z[reg].min(),Z[reg].max()))
    P4=4.0; KEEP=2.0
    for i in reg:
        p=co[i]
        dx=(p[0]-AX)*1000
        def side_ok(bn):
            if abs(dx)<20: return True
            return bn.endswith(".L") or bn.endswith(".L.001") if dx>0 else (bn.endswith(".R") or bn.endswith(".R.001"))
        cand=[b for b in bones if ((not b[3]) or Z[i]<85) and side_ok(b[0])]
        ds=np.array([segd(p,b[1],b[2]) for b in cand]); o=np.argsort(ds); d1=ds[o[0]]
        kk=[j for j in o if ds[j]<=KEEP*d1][:4]
        w=np.array([1.0/max(ds[j],1e-4)**P4 for j in kk]); w/=w.sum()
        W[i,:]=0
        for j,ww in zip(kk,w): W[i,gi[cand[j][0]]]=ww
    print("GLOW 重写顶点 %d（鞋面 %d 未动）kmax=%d"%(len(reg),lock.sum(),int((W>0).sum(1).max())))
for j,n in enumerate(names):
    g=ob.vertex_groups[n]; g.remove(range(nv))
for j,n in enumerate(names):
    g=ob.vertex_groups[n]
    for i in np.where(W[:,j]>1e-4)[0]: g.add([int(i)],float(W[i,j]),"REPLACE")
# 哨兵：裤脚 z40-120 foot/toe>0.2
fidx=[gi[b] for b in FOOT if b in gi]
hem=(Z>=80)&(Z<=140)
fsh=W[np.ix_(np.where(hem)[0],fidx)].sum(1)
print("SENTINEL 裤脚 foot>0.2 = %d/%d  （mean %.3f）"%(int((fsh>0.2).sum()),hem.sum(),fsh.mean()))
print("SELFTEST 权重和 min/max %.4f/%.4f  kmax %d"%(W.sum(1).min(),W.sum(1).max(),int((W>0).sum(1).max())))
e=np.array([list(x.vertices) for x in ob.data.edges])
for pb in arm.pose.bones: pb.matrix_basis=Matrix.Identity(4)
for n in ("thigh_parent.L","thigh_parent.R"):
    if arm.pose.bones.get(n): arm.pose.bones[n]["IK_FK"]=0.0
def snap():
    bpy.context.view_layer.update()
    dg=bpy.context.evaluated_depsgraph_get(); ev=ob.evaluated_get(dg); me=ev.to_mesh()
    r=np.array([(ev.matrix_world@v.co)[:] for v in me.vertices]); ev.to_mesh_clear(); return r
R=snap(); l0=np.linalg.norm(R[e[:,0]]-R[e[:,1]],axis=1)*1000; ok=l0>=2.5
# 可见性：六向遮挡
dg=bpy.context.evaluated_depsgraph_get(); evob=ob.evaluated_get(dg)
Mwi=evob.matrix_world.inverted()
def visible(mid_world, tol=0.0016):
    m=Mwi@Vector(mid_world)
    for d in ([1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]):
        dv=Vector(d); o=m+dv*2.0
        hit,loc,nrm,idx=evob.ray_cast(o,-dv)
        if hit and (loc-m).length<tol: return True
    return False
out={}
for side in ("L","R"):
    pb=arm.pose.bones["foot_ik.%s"%side]
    pb.matrix=Matrix.Translation((0,0,0.04))@pb.matrix
    C=snap(); pb.matrix=Matrix.Translation((0,0,-0.04))@pb.matrix
    disp=np.linalg.norm(C-R,axis=1)*1000
    l1=np.linalg.norm(C[e[:,0]]-C[e[:,1]],axis=1)*1000
    inc=l1-l0
    if side=="L":
        d=disp[(Z<140)]
        print("SELFTEST 左脚抬 40mm：z<140 顶点平均位移 %.1fmm（须>0）"%d.mean())
    idx=np.where(ok)[0]; o=idx[np.argsort(-inc[idx])]
    vis=np.array([visible((R[e[k,0]]+R[e[k,1]])/2) for k in idx])
    vmap=dict(zip(idx.tolist(),vis.tolist()))
    ov5=idx[inc[idx]>5]
    nv5=sum(1 for k in ov5 if vmap[k]); 
    out[side]=dict(all_max=round(float(inc.max()),2),p99=round(float(np.percentile(inc[ok],99)),2),
                   over5=int((inc[ok]>5).sum()),over2=int((inc[ok]>2).sum()),
                   vis_max=round(float(max((inc[k] for k in idx if vmap[k]),default=0)),2),
                   vis_over5=int(nv5), hid_over5=int(len(ov5)-nv5))
    def comp(vi):
        return ",".join("%s%.2f"%(names[g.group].replace("DEF-",""),g.weight) for g in ob.data.vertices[vi].groups if g.weight>0.05)
    for k in o[:6]:
        print("TOPS6 %s inc=%.2f z=%d vis=%s A=%s | B=%s"%(side,inc[k],int((Z[e[k,0]]+Z[e[k,1]])/2),bool(vmap[k]),comp(e[k,0]),comp(e[k,1])))
print("RESULT %s %s"%(TAG,json.dumps(out)))
if MODE=="glow": bpy.ops.wm.save_as_mainfile(filepath="/tmp/mz_ankle_%s.blend"%TAG)
