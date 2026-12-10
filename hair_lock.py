"""hair_lock.py — 按「束」建发骨链 + 弧长参数分权重（替代按 z 平面横切）

    blender -b --factory-startup -P hair_lock.py -- <src.blend> <dst.blend>

为什么不是 z 分段（docs/1170 的 a3 法）：a3 的头发是一整片垂发，按 z 切等于顺着束切；
莲是多束（前垂发 + 后马尾 + 右短发），同一条 z 平面会把一束斜着切断，摆动时产生剪切带。
实测（gate 9mm，发件单独取景）：z 横切 `hair_02 35X` 出 505 条超线边、max 26.1mm；
本文件 `hairB_03 35X` 出 10 条、max 12.8mm。

做法：
  1. 连通块（union-find on edges）→ 块长 ≥6cm 的算长发束，按块内 y 中位数分前(+y)/后(−y)；
     其余（刘海/鬓角/头壳）全归 Head —— 必须补，否则清空组后这些顶点零权重，glb 掉点。
  2. 每束把顶点按高度分 6 档取质心 → 脊线折线；沿脊线 10%..98% 建 3 段骨，父级 Head 串联。
  3. 权重按「顶点投影到本束脊线的弧长参数 u」分配，同束共用一条参数：
     逐块各算 t 会让相邻发丝在同高度取到不同权重 → 颜色交错、摆动时缝隙。
  4. u<0.10 全 Head，之后 Head 斜坡退出，三锚（0.25/0.56/0.85）线性过渡。
"""
import bpy, os, sys, math
import numpy as np
from collections import defaultdict
a=sys.argv[sys.argv.index("--")+1:]
src,dst=a[0],a[1]
bpy.ops.wm.open_mainfile(filepath=src)
arm=bpy.data.objects['Armature']; hair=bpy.data.objects["tripo_part_0"]
me=hair.data; Mw=hair.matrix_world
V=np.array([tuple(Mw@v.co) for v in me.vertices]); n=len(V)

# ⓪ 先清掉 v2 的旧骨/旧组（双源歧义的来源：旧 hair_01/02 与新的 hairF/hairB 同时驱动）
arm.data  # noqa
bpy.context.view_layer.objects.active=arm
for nm in ("hair_01","hair_02"):
    if nm in hair.vertex_groups: hair.vertex_groups.remove(hair.vertex_groups[nm])
bpy.ops.object.mode_set(mode='EDIT')
for nm in ("hair_01","hair_02"):
    eb=arm.data.edit_bones
    if nm in eb: eb.remove(eb[nm])
bpy.ops.object.mode_set(mode='OBJECT')
ALLDONE={"Head"}
for v in me.vertices:
    for gg in list(v.groups):
        hair.vertex_groups[gg.group].remove([v.index])

# ① 连通块
parent=list(range(n))
def find(x):
    while parent[x]!=x:
        parent[x]=parent[parent[x]]; x=parent[x]
    return x
for e in me.edges:
    ra,rb=find(e.vertices[0]),find(e.vertices[1])
    if ra!=rb: parent[ra]=rb
comp=defaultdict(list)
for i in range(n): comp[find(i)].append(i)

# ② 分束：长度足够(>=6cm)的块按 y 中位数分前/后，短的（刘海/鬓角）留 Head
locks={"F":[], "B":[]}
short=0
for root,idx in comp.items():
    P=V[idx]; L=P[:,2].max()-P[:,2].min()
    if len(idx)<20 or L<0.06: short+=len(idx); continue
    locks["F" if np.median(P[:,1])>0 else "B"].append(idx)
print("束：前 %d 块/%d 顶点，后 %d 块/%d 顶点，短发留 Head %d 顶点"%(
    len(locks["F"]),sum(len(x) for x in locks["F"]),len(locks["B"]),sum(len(x) for x in locks["B"]),short))

# ③ 每束沿自身路径取 6 个截面质心 → 折线；沿折线插值定位 3 段骨
def build(side, idxs):
    P=V[np.concatenate(idxs)]
    zmax,zmin=P[:,2].max(),P[:,2].min()
    t=(zmax-P[:,2])/(zmax-zmin)                       # 0=发根 1=发梢
    bins=np.linspace(0,1,7); pts=[]
    for lo,hi in zip(bins[:-1],bins[1:]):
        m=(t>=lo)&(t<hi)
        pts.append(P[m][:,[0,1,2]].mean(axis=0) if m.sum() else None)
    pts=[p for p in pts if p is not None]
    pts=np.array(pts)
    # 端点用真极值带：6 箱质心会让梢端内缩（莲实测 tail z 0.709 vs 发件底 0.637 = 68mm 无骨）。
    top=P[t<0.04]; bot=P[t>0.96]
    if len(top): pts[0]=top.mean(axis=0)
    if len(bot): pts[-1]=bot.mean(axis=0)
    # 按 t 区间等分 → 采样位置
    def pos(u):
        f=np.clip(u,0,1)*(len(pts)-1); i=int(np.floor(f)); j=min(i+1,len(pts)-1)
        return pts[i]*(1-(f-i))+pts[j]*(f-i)
    SEG=int(os.environ.get("HAIR_SEG") or "3")
    U0,U1=0.06,0.99          # u 是归一弧长，故等 u 步 = 等骨长（不是等 z）
    edges=[U0+(U1-U0)*k/SEG for k in range(SEG+1)]
    names=["hair%s_%02d"%(side,i+1) for i in range(SEG)]
    seg=list(zip(edges[:-1],edges[1:]))
    return names,seg,pos,t,zmax,zmin,pts

for side,idxs in locks.items():
    if not idxs: continue
    names,seg,pos,t,zmax,zmin,pts=build(side,idxs)
    bpy.context.view_layer.objects.active=arm
    bpy.ops.object.mode_set(mode='EDIT'); eb=arm.data.edit_bones
    for nm in names:
        if nm in eb: eb.remove(eb[nm])
    prev=eb["Head"]
    for nm,(t0,t1) in zip(names,seg):
        b=eb.new(nm); b.head=tuple(pos(t0)); b.tail=tuple(pos(t1))
        b.parent=prev; b.use_connect=(prev.name!="Head"); b.use_deform=True
        prev=b
    bpy.ops.object.mode_set(mode='OBJECT')
    print("骨 %s  根 z%.3f 梢 z%.3f"%(names,zmax,zmin),
          "；".join("%s %s→%s"%(nm,[round(x,2) for x in pos(t0)],[round(x,2) for x in pos(t1)]) for nm,(t0,t1) in zip(names,seg)))
    # ④ 权重：把每顶点投影到「本束脊线」取弧长参数 u（同束共用一条参数，邻束不相邻也
    #    不会因各块长度不同而错位——按块各自 t 会在同高度出现交错色带/缝隙）
    seglen=np.linalg.norm(np.diff(pts,axis=0),axis=1)
    cum=np.concatenate([[0],np.cumsum(seglen)]); total=cum[-1]
    def arc_param(P):
        u=np.zeros(len(P))
        for k in range(len(pts)-1):
            a0,a1=pts[k],pts[k+1]; d=a1-a0; L2=float(d@d) or 1e-9
            tt=np.clip(((P-a0)@d)/L2,0,1)
            proj=a0+tt[:,None]*d
            dist=np.linalg.norm(P-proj,axis=1)
            uu=(cum[k]+tt*seglen[k])/total
            if k==0:
                best=dist; u=uu
            else:
                m=dist<best; best=np.where(m,dist,best); u=np.where(m,uu,u)
        return u
    for nm in names:
        if nm not in hair.vertex_groups: hair.vertex_groups.new(name=nm)
    gname={vg.index:vg.name for vg in hair.vertex_groups}
    anchor=[(t0+t1)/2.0 for t0,t1 in seg]   # 每段中点当锚：段数一变锚跟着走
    for i in np.concatenate(idxs):
        ti=float(t[np.searchsorted(np.concatenate(idxs),i)]) if False else None
    # 逐顶点：弧长参数 u（整束共用脊线）
    for blk in idxs:
        uu=arc_param(V[blk])
        for i,ti in zip(blk,uu):
            for gg in list(me.vertices[i].groups): hair.vertex_groups[gname[gg.group]].remove([i])
            if ti<0.10:
                w={"Head":1.0}
            else:
                w={"Head":max(0.0,1-(ti-0.10)/0.12)}
                rest=1-w["Head"]
                # 两锚线性
                k=int(np.searchsorted(anchor,ti))
                if k<=0: pair=[(names[0],1.0)]
                elif k>=len(anchor): pair=[(names[-1],1.0)]
                else:
                    u=(ti-anchor[k-1])/(anchor[k]-anchor[k-1])
                    pair=[(names[k-1],1-u),(names[k],u)]
                for nm,ww in pair: w[nm]=w.get(nm,0)+rest*ww
            s=sum(w.values())
            for nm,ww in w.items():
                if ww>1e-5: hair.vertex_groups[nm].add([i],ww/s,"REPLACE")
# ④b 领内发片改跟躯干：静止态就埋在躯干壳里的顶点，跟头走只会从领子里甩出来。
#     只改"静止已在体内"的顶点（有内外测试做依据），不动其余 Head 权重。
# ⑤ 非长发块（刘海/鬓角/头壳）全归 Head：清空组之后必须补回来，否则这些顶点零权重 → glb 掉点
if "Head" not in hair.vertex_groups: hair.vertex_groups.new(name="Head")
inlock=set()
for idxs in locks.values():
    for blk in idxs: inlock.update(blk)
miss=[i for i in range(len(me.vertices)) if i not in inlock]
hair.vertex_groups["Head"].add(miss, 1.0, "REPLACE")
print("HEAD 兜底 %d 顶点"%len(miss))

# ④c 顺序要点：必须排在 ⑤ 之后——⑤ 会把所有非长发束顶点 REPLACE 成 Head 1.0，
#     放在前面等于把 seat 结果覆盖掉（实测 56 顶点被无声吃掉）。
SEAT_TORSO = os.environ.get("SEAT_TORSO")
if SEAT_TORSO:
    import sys as _s2
    _d2 = os.path.dirname(os.path.abspath(__file__))
    if _d2 not in _s2.path:
        _s2.path.insert(0, _d2)
    from hair_cross import penetration_multi as _penm
    seat_bone = os.environ.get("SEAT_BONE", "Spine02")
    tgt = [o for o in bpy.data.objects if o.type == "MESH" and o.name == SEAT_TORSO]
    rr = _penm(hair, "", tgt, min_w=0.05) if tgt else None
    if rr:
        buried = sorted(rr["inside"] | rr["onsurf"])
        if seat_bone not in hair.vertex_groups:
            hair.vertex_groups.new(name=seat_bone)
        gname = {vg.index: vg.name for vg in hair.vertex_groups}
        for i in buried:
            for gg in list(me.vertices[i].groups):
                hair.vertex_groups[gname[gg.group]].remove([i])
            hair.vertex_groups[seat_bone].add([i], 1.0, "REPLACE")
        print("SEAT %s ← 静止埋在 %s 内的 %d 顶点（归躯干后不再跟头甩）" % (
            seat_bone, SEAT_TORSO, len(buried)))
    else:
        print("SEAT_SKIP 没量到（%s）" % SEAT_TORSO)


bpy.ops.wm.save_as_mainfile(filepath=dst)
print("SAVED",dst)
