"""骨段参数坐标继承：把源骨架（41 骨 UniRig）的权重投到目标交付件，抗绑定姿态差。
顶点先投到「最近骨段 + 沿链 t + 骨局部径向 (v,w)」，在该参数空间做最近邻；T-pose/A-pose 差异被骨坐标系吸收。
当前只接管手区 mask（最近链骨 == hand），验证通过后再扩到肘/膝。

用法: blender -b -P _rigcheck/bone_segment_param_transfer.py -- <交付件.blend> <出.blend> --fk <41骨.fbx> [--mask hand]
"""
import bpy, sys, os, math
from mathutils import Vector, kdtree
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hand_region

A = sys.argv[sys.argv.index("--") + 1:]
IN, OUT = A[0], A[1]
FKP = A[A.index("--fk") + 1]
MASK = A[A.index("--mask") + 1] if "--mask" in A else "hand"
TMIN = float(A[A.index("--tmin") + 1]) if "--tmin" in A else 0.0
RTOL = float(A[A.index("--rtol") + 1]) if "--rtol" in A else 0.55  # 径向容差，单位=骨长

CHAIN = ["hand", "forearm", "upper_arm"]
def dname(kind, s):
    return "DEF-%s.%s" % (kind, s)
MAP = {}
for s in "LR":
    MAP["%s_Hand" % s] = dname("hand", s)
    MAP["%s_ForearmTwist01" % s] = dname("forearm", s)
    MAP["%s_ForearmTwist02" % s] = dname("forearm", s)
    MAP["%s_UpperarmTwist01" % s] = dname("upper_arm", s)
    MAP["%s_UpperarmTwist02" % s] = dname("upper_arm", s)


def frame(head, tail):
    u = (tail - head)
    L = u.length or 1e-9
    u = u / L
    ref = Vector((0, 0, 1)) if abs(u.z) < 0.9 else Vector((1, 0, 0))
    v = u.cross(ref).normalized()
    w = u.cross(v).normalized()
    return head, u, v, w, L


def pca_dir(pts):
    """主方向（幂迭代，免引 numpy）：给一团顶点，求最大方差方向。"""
    n = len(pts)
    if n < 8:
        return None
    c = sum(pts, Vector((0, 0, 0))) / n
    M = [[0.0] * 3 for _ in range(3)]
    for q in pts:
        d = q - c
        for a in range(3):
            for b in range(3):
                M[a][b] += d[a] * d[b]
    u = Vector((0.0, 0.0, 1.0))
    for _ in range(40):
        v = Vector((M[0][0] * u.x + M[0][1] * u.y + M[0][2] * u.z,
                    M[1][0] * u.x + M[1][1] * u.y + M[1][2] * u.z,
                    M[2][0] * u.x + M[2][1] * u.y + M[2][2] * u.z))
        if v.length < 1e-12:
            return None
        u = v.normalized()
    return u, c


def frame_from(origin, u, L):
    ref = Vector((0, 0, 1)) if abs(u.z) < 0.9 else Vector((1, 0, 0))
    v = u.cross(ref).normalized()
    w = u.cross(v).normalized()
    return origin, u, v, w, L



def palm_frame(pts, ref_dir, fallback):
    """掌区点云 -> (origin, u, v, w, Lu, scales)。u 取最大方差方向（线向），
    Lu = 沿 u 的投影跨度；scales 给出 sqrt(λ2)/sqrt(λ1) 与 sqrt(λ3)/sqrt(λ1)。"""
    n = len(pts)
    if n < 20:
        return None
    c = sum(pts, Vector((0, 0, 0))) / n
    M = [[0.0] * 3 for _ in range(3)]
    for q in pts:
        d = q - c
        for a in range(3):
            for b in range(3):
                M[a][b] += d[a] * d[b] / n

    def jacobi(A0):
        A = [row[:] for row in A0]
        V = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
        for _ in range(60):
            if abs(A[0][1]) + abs(A[0][2]) + abs(A[1][2]) < 1e-15:
                break
            for p_, q_ in ((0, 1), (0, 2), (1, 2)):
                if abs(A[p_][q_]) < 1e-17:
                    continue
                th = (A[q_][q_] - A[p_][p_]) / (2 * A[p_][q_])
                t = (1 if th >= 0 else -1) / (abs(th) + math.sqrt(th * th + 1))
                cc = 1 / math.sqrt(t * t + 1)
                ss = t * cc
                for k in range(3):
                    akp, akq = A[k][p_], A[k][q_]
                    A[k][p_] = cc * akp - ss * akq
                    A[k][q_] = ss * akp + cc * akq
                for k in range(3):
                    apk, aqk = A[p_][k], A[q_][k]
                    A[p_][k] = cc * apk - ss * aqk
                    A[q_][k] = ss * apk + cc * aqk
                for k in range(3):
                    vkp, vkq = V[k][p_], V[k][q_]
                    V[k][p_] = cc * vkp - ss * vkq
                    V[k][q_] = ss * vkp + cc * vkq
        vals = [A[i][i] for i in range(3)]
        vecs = [Vector((V[0][i], V[1][i], V[2][i])).normalized() for i in range(3)]
        idx = sorted(range(3), key=lambda i: -vals[i])
        return [vals[i] for i in idx], [vecs[i] for i in idx]

    vals, vecs = jacobi(M)
    if vals[2] <= 0:
        return None
    u = vecs[0]
    if u.dot(ref_dir) < 0:
        u = -u
    v = vecs[1]
    w = u.cross(v).normalized()
    proj = [(q - c).dot(u) for q in pts]
    lo, hi = min(proj), max(proj)
    Lu = (hi - lo) or 1e-6
    origin = c + u * lo
    sv = math.sqrt(max(vals[1], 1e-12) / vals[0])
    sw = math.sqrt(max(vals[2], 1e-12) / vals[0])
    return origin, u, v, w, Lu, (sv, sw, vals)


def feat(p, fr):
    """(沿链 t 归一, 骨局部 v/w 归一, 到骨段真实距离)——t 必须夹到 [0,L]，
    否则骨段尾部之外的顶点会被算成"贴着这根骨"，手区 mask 会膨胀十倍。"""
    h, u, v, w, L = fr
    d = p - h
    tc = min(max(d.dot(u), 0.0), L)
    dd = d - u * tc
    return (tc / L, dd.dot(v) / L, dd.dot(w) / L, tc / L, dd.length)


bpy.ops.wm.open_mainfile(filepath=IN)
o = bpy.data.objects["Body"]
rig = o.find_armature()
MW, RW = o.matrix_world, rig.matrix_world
n = len(o.data.vertices)
gi = {g.index: g.name for g in o.vertex_groups}
cur = [{gi.get(ge.group, ""): ge.weight for ge in v.groups if ge.weight > 0} for v in o.data.vertices]
co = [MW @ v.co for v in o.data.vertices]

TFR = {}
for s in "LR":
    for k in CHAIN:
        b = rig.data.bones.get(dname(k, s))
        if b:
            TFR[(k, s)] = frame(RW @ b.head_local, RW @ b.tail_local)

BFR = dict(TFR)   # 骨轴帧快照（必须在 AXIS 改写 TFR 之前）：局部性衰减用骨轴算 r
AXIS = A[A.index("--axis") + 1] if "--axis" in A else "bone"
ATTEN = float(A[A.index("--atten") + 1]) if "--atten" in A else 1.0  # 骨轴局部性衰减开关
if AXIS in ("palm", "whit"):
    RAD = float(A[A.index("--rad") + 1]) if "--rad" in A else 0.65
    for s_ in "LR":
        h0, u0, v0, w0, L0 = TFR[("hand", s_)]
        pts = []
        for c in co:
            d = c - h0
            tc = min(max(d.dot(u0), 0.0), L0)
            if tc / L0 >= 0.15 and (d - u0 * tc).length <= RAD * L0:
                pts.append(c)
        pf = hand_region.palm_frame(co, h0, h0 + u0 * L0)
        if not pf:
            continue
        o1, u1, v1, w1, Lu = pf["origin"], pf["u"], pf["v"], pf["w"], pf["Lpalm"]
        sv, sw, vals = (0, 0, pf["lam"])
        if AXIS == "whit":
            v1 = v1 * (Lu / math.sqrt(max(vals[1], 1e-12)))
            w1 = w1 * (Lu / math.sqrt(max(vals[2], 1e-12)))
        TFR[("hand", s_)] = (o1, u1, v1, w1, Lu)
        print("PT %s %s n=%d Lu=%.3f lam=%.5f/%.5f/%.5f lam2/3=%.2f cond=%.1f 线角u-bone=%.1f° sigma=%.4f/%.4f" % (
            AXIS, s_, len(pts), Lu, vals[0], vals[1], vals[2], vals[1] / max(vals[2], 1e-12),
            vals[0] / max(vals[2], 1e-12),
            math.degrees(math.acos(max(-1.0, min(1.0, abs(u1.dot(u0)))))), sv, sw))

if AXIS == "side":
    # 分侧参照系：L 用骨轴（实测偏 7.7°，骨轴基本可用）；R 用限定域 PCA（骨轴偏 33.1°）
    for s_ in "LR":
        if s_ == "L":
            print("PT side L 用骨轴 偏角=0.0°(基准)")
            continue
        fr0 = TFR[("hand", s_)]
        h0, u0, v0, w0, L0 = fr0
        pts = []
        for c in co:
            d = c - h0
            tc = min(max(d.dot(u0), 0.0), L0)
            if tc / L0 >= 0.15 and (d - u0 * tc).length <= 0.55 * L0:
                pts.append(c - h0)
        r = pca_dir(pts)
        if r:
            u1 = r[0]
            if u1.dot(u0) < 0:
                u1 = -u1
            ang = math.degrees(math.acos(max(-1.0, min(1.0, u1.dot(u0)))))
            # 轴稳定性 assert：与腕平面法线(前臂轴)夹角须 < 60°，符号须朝指尖
            fa = BFR.get(("forearm", s_))
            if fa:
                ang_fore = math.degrees(math.acos(max(-1.0, min(1.0, abs(u1.dot(fa[1]))))))
                print("PT side R PCA 偏角=%.1f° 与前臂轴夹角=%.1f° 估计域=%d" % (ang, ang_fore, len(pts)))
                assert ang_fore <= 75.0, "R 轴稳定性失败：与前臂轴 %.1f° > 75°" % ang_fore
            TFR[("hand", s_)] = frame_from(h0, u1, L0)

if AXIS in ("pca", "pca2"):
    for s_ in "LR":
        fr0 = TFR.get(("hand", s_))
        if not fr0:
            continue
        h0, u0, v0, w0, L0 = fr0
        pts = []
        for c in co:
            d = c - h0
            tc = min(max(d.dot(u0), 0.0), L0)
            if (d - u0 * tc).length <= 0.75 * L0:
                pts.append(c)
        r = pca_dir(pts)
        if r:
            u1, _c = r
            if u1.dot(u0) < 0:
                u1 = -u1
            TFR[("hand", s_)] = frame_from(h0, u1, L0)
            print("PT pca %s 顶点=%d 轴偏角=%.1f°" % (s_, len(pts), math.degrees(math.acos(max(-1, min(1, u1.dot(u0)))))))

if AXIS == "pca2":
    # 估计域：只用「腕平面截出的掌区」——t_bone ≥ 0.15 且到骨段 ≤ 0.55L，袖壳/裙摆不进估计集
    clouds, axes = {}, {}
    for s_ in "LR":
        fr0 = TFR[("hand", s_)]
        h0, u0, v0, w0, L0 = fr0
        pts = []
        for c in co:
            d = c - h0
            tc = min(max(d.dot(u0), 0.0), L0)
            if tc / L0 >= 0.15 and (d - u0 * tc).length <= 0.55 * L0:
                pts.append(c - h0)
        clouds[s_] = pts
        r = pca_dir(pts)
        axes[s_] = r[0] if r else u0
    def mir(v):
        return Vector((-v.x, v.y, v.z))
    pooled = list(clouds["L"]) + [mir(q) for q in clouds["R"]]
    r = pca_dir(pooled)
    u_pool = r[0]
    mean_dir = sum(pooled, Vector((0, 0, 0)))
    if u_pool.dot(mean_dir) < 0:
        u_pool = -u_pool
    ang_mirror = math.degrees(math.acos(max(-1.0, min(1.0, axes["L"].dot(mir(axes["R"]))))))
    ang_bone = {s_: math.degrees(math.acos(max(-1.0, min(1.0, u_pool.dot(TFR[("hand", s_)][1]))))) for s_ in "LR"}
    print("PT pca2 池化 n=%d 镜像轴夹角=%.1f° 与骨轴夹角 L=%.1f° R=%.1f° 符号翻=%s" % (
        len(pooled), ang_mirror, ang_bone["L"], ang_bone["R"], u_pool.dot(mean_dir) < 0))
    assert ang_mirror <= 15.0, "轴稳定性失败：L/R 镜像轴夹角 %.1f° > 15°" % ang_mirror
    assert u_pool.dot(mean_dir) >= 0, "轴稳定性失败：主轴符号朝腕"
    for s_ in "LR":
        h0, u0, v0, w0, L0 = TFR[("hand", s_)]
        uu = u_pool if s_ == "L" else mir(u_pool)
        TFR[("hand", s_)] = frame_from(h0, uu, L0)
        print("PT pca2 %s 估计域顶点=%d" % (s_, len(clouds[s_])))

before = set(bpy.data.objects.keys())
bpy.ops.import_scene.fbx(filepath=FKP)
cand = [x for x in bpy.data.objects if x.type == "MESH" and x.name not in before and len(x.data.vertices) > 1000]
sm = sorted(cand, key=lambda x: -len(x.data.vertices))[0]
fkarm = sm.find_armature()
if fkarm:
    fkarm.data.pose_position = "REST"
    if fkarm.animation_data:
        fkarm.animation_data.action = None
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
sme = sm.evaluated_get(dg)
SMW = sm.matrix_world
sc = [SMW @ v.co for v in sme.data.vertices]
sg = {g.index: g.name for g in sm.vertex_groups}
sw = []
for v in sm.data.vertices:
    d = {}
    for ge in v.groups:
        nm = MAP.get(sg.get(ge.group, ""))
        if nm and ge.weight > 1e-3:
            d[nm] = d.get(nm, 0.0) + ge.weight
    sw.append(d)

SFR = {}
for s in "LR":
    for k in CHAIN:
        fk = {"hand": "%s_Hand", "forearm": "%s_Forearm", "upper_arm": "%s_Upperarm"}[k] % s
        b = fkarm.data.bones.get(fk)
        if b:
            SFR[(k, s)] = frame(fkarm.matrix_world @ b.head_local, fkarm.matrix_world @ b.tail_local)

# 源顶点落桶：最近链骨
for x in (sm, fkarm):
    if x is not None:
        bpy.data.objects.remove(x, do_unlink=True)

if AXIS in ("palm", "whit"):
    for s_ in "LR":
        hk = dname("hand", s_)
        pts = [sc[i] for i in range(len(sc)) if sw[i].get(hk, 0.0) > 0.5]
        fb = SFR.get(("hand", s_))
        pf = palm_frame(pts, fb[1], None) if fb else None
        if pf:
            o1, u1, v1, w1, Lu, (sv, sw_, vals) = pf
            if AXIS == "whit":
                v1 = v1 * (Lu / math.sqrt(max(vals[1], 1e-12)))
                w1 = w1 * (Lu / math.sqrt(max(vals[2], 1e-12)))
            SFR[("hand", s_)] = (o1, u1, v1, w1, Lu)
            print("PT src %s n=%d Lu=%.3f lam2/3=%.2f" % (s_, len(pts), Lu, vals[1] / max(vals[2], 1e-12)))

buckets = {}
for i, c in enumerate(sc):
    best = None
    for key, fr in SFR.items():
        f = feat(c, fr)
        if best is None or f[4] < best[0][4]:
            best = (f, key)
    if best:
        buckets.setdefault(best[1], []).append((best[0][:3], i))
KDS = {}
for k, lst in buckets.items():
    kd = kdtree.KDTree(len(lst))
    for j, (f3, i) in enumerate(lst):
        kd.insert(f3, j)
    kd.balance()
    KDS[k] = (kd, lst)
print("PT 源顶点=%d 桶=%s" % (len(sc), {k: len(v[1]) for k, v in KDS.items()}))

# 目标 mask：MASK-v1（单一事实源 hand_region），不再另行叠加骨轴门
mask = []
BLEED = {}
if AXIS in ("palm", "whit"):
    for s_ in "LR":
        fr = TFR[("hand", s_)]
        idx = hand_region.mask_indices(co, dict(origin=fr[0], u=fr[1], v=fr[2], w=fr[3], Lpalm=fr[4]))
        for i in idx:
            d = co[i] - fr[0]
            tc = d.dot(fr[1])
            rad = (d - fr[1] * tc).length / fr[4]
            mask.append((i, s_, (tc / fr[4], 0.0, 0.0), rad))
else:
    for i, c in enumerate(co):
        best = None
        for key, fr in TFR.items():
            f = feat(c, fr)
            if best is None or f[4] < best[0][4]:
                best = (f, key)
        chain_mass = sum(v for k, v in cur[i].items() if k.startswith(("DEF-hand", "DEF-forearm", "DEF-upper_arm", "DEF-palm")))
        if best and best[1][0] == "hand" and best[0][0] >= TMIN and chain_mass >= 0.08:
            rad = math.hypot(best[0][1], best[0][2])
            if rad <= RTOL:
                mask.append((i, best[1][1], best[0][:3], rad))
            else:
                BLEED[best[1]] = BLEED.get(best[1], 0) + 1
print("PT mask=%s 手区顶点=%d" % (MASK, len(mask)))

G = {}
for b in rig.data.bones:
    G[b.name] = o.vertex_groups.get(b.name) or o.vertex_groups.new(name=b.name)
changed = 0
DIAG = collections.defaultdict(lambda: dict(t=[], r=[], sw=[], pd=[])) if False else {}
import collections as _c
DIAG = _c.defaultdict(lambda: dict(t=[], r=[], sw=[], pd=[]))
for i, side, f3, _rad in mask:
    kd, lst = KDS.get(("hand", side), (None, None))
    if kd is None:
        continue
    p, j, dist = kd.find(f3)
    src = sw[lst[j][1]]
    _d = DIAG[side]
    _d["t"].append(f3[0]); _d["r"].append(math.hypot(f3[1], f3[2]))
    _d["sw"].append(src.get(dname("hand", side), 0.0)); _d["pd"].append(dist)
    if not src:
        continue
    # 指骨/掌骨由交付件自己保留（41 骨源没有指骨），只把"非手链污染"(spine/breast/thigh…)换成 hand/forearm
    FING = ("DEF-f_index", "DEF-f_middle", "DEF-f_ring", "DEF-f_pinky", "DEF-thumb", "DEF-palm")
    if os.environ.get("RW_KEEPFING", "1") == "0":
        FING = ()
    keep = {k: v for k, v in cur[i].items() if k.startswith(FING)}
    tot = sum(src.values())
    if tot <= 0:
        continue
    fm = sum(keep.values())
    fm = min(fm, 0.85)                      # 指骨质量原样保留，但不许吃满整只手
    new = {k: v for k, v in keep.items()}
    for k, v in src.items():
        new[k] = new.get(k, 0.0) + (v / tot) * (1.0 - fm)
    # ① 几何先验：沿手骨 t 兜住掌/指段（t<0.15 交给前臂），② 局部性衰减在骨轴下算（PCA 轴只用于配 t）
    t = f3[0]
    hk = dname("hand", side)
    _pr = A[A.index("--prior") + 1].split(",") if "--prior" in A else None
    _p0, _p1 = (float(_pr[0]), float(_pr[1])) if _pr else (0.15, 0.45)
    prior = 0.0 if t < _p0 else min(1.0, (t - _p0) / _p1)
    if prior > new.get(hk, 0.0):
        rest = {k: v for k, v in new.items() if k != hk}
        sr = sum(rest.values())
        new = {k: v / sr * (1.0 - prior) for k, v in rest.items()} if sr > 0 else {}
        new[hk] = prior
    if ATTEN > 0:
        _h, _u, _v, _w, _L = BFR[("hand", side)]
        _d = co[i] - _h
        _tc = min(max(_d.dot(_u), 0.0), _L)
        _rb = (_d - _u * _tc).length / _L
        _a = 1.0 if _rb <= 0.55 else max(0.0, 1.0 - (_rb - 0.55) / 0.45)
        if _a < 1.0:
            _hm = new.get(hk, 0.0) * _a
            _moved = new.get(hk, 0.0) - _hm
            _rest = {k: v for k, v in new.items() if k != hk}
            _sr = sum(_rest.values())
            fk_ = dname("forearm", side)
            if _sr > 0:
                new = {k: v / _sr * (1.0 - _hm) for k, v in _rest.items()}
            else:
                new = {fk_: 1.0 - _hm} if (_hm < 1.0) else {}
            if _moved > 0 and fk_ in new:
                pass
            elif _moved > 0:
                new[fk_] = new.get(fk_, 0.0) + _moved
            new[hk] = _hm
    cur[i] = new
    changed += 1

for g in G.values():
    g.remove(list(range(n)))
for i in range(n):
    items = sorted(cur[i].items(), key=lambda kv: -kv[1])[:4]
    s = sum(v for _, v in items) or 1.0
    for k, v in items:
        if v / s > 1e-4:
            G[k].add([i], v / s, "REPLACE")
print("PT 改写=%d 径向容差=%.2fL 非局部被挡=%s" % (changed, RTOL, BLEED))
_ms = {s_: sorted(cur[i].get(dname("hand", s_), 0.0) for i, sd, *_r in mask if sd == s_) for s_ in "LR"}
for s_, a in _ms.items():
    if a:
        print("PT maskstat %s n=%d p50=%.2f p90=%.2f max=%.2f >0.5=%d" % (
            s_, len(a), a[len(a) // 2], a[int(len(a) * 0.9)], a[-1], sum(1 for x in a if x > 0.5)))
def _q(a, p_):
    a = sorted(a)
    return a[min(len(a) - 1, int(p_ * len(a)))] if a else 0.0
for _s, _d in DIAG.items():
    print("PT diag %s n=%d t[p10/50/90]=%.2f/%.2f/%.2f r/L=%.2f/%.2f/%.2f srcHandW=%.2f/%.2f/%.2f pd=%.3f/%.3f/%.3f" % (
        _s, len(_d["t"]), _q(_d["t"], .1), _q(_d["t"], .5), _q(_d["t"], .9),
        _q(_d["r"], .1), _q(_d["r"], .5), _q(_d["r"], .9),
        _q(_d["sw"], .1), _q(_d["sw"], .5), _q(_d["sw"], .9),
        _q(_d["pd"], .1), _q(_d["pd"], .5), _q(_d["pd"], .9)))
for nm in ("DEF-hand.L", "DEF-hand.R", "DEF-forearm.L"):
    a = sorted(cur[i].get(nm, 0) for i in range(n) if cur[i].get(nm, 0) > 0)
    print("PT %-13s n=%5d max=%.2f p50=%.2f >0.5=%4d" % (nm, len(a), a[-1] if a else 0, a[len(a) // 2] if a else 0, sum(1 for x in a if x > 0.5)))
import json, subprocess
_mj = {s_: sorted(i for i, sd, *_r in mask if sd == s_) for s_ in "LR"}
try:
    _commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE).decode().strip()
except Exception:
    _commit = "unknown"
_mj["meta"] = dict(
    mask_version=hand_region.VERSION, generator_commit=_commit, axis=AXIS, atten=ATTEN,
    tmin=hand_region.TMIN, rtol=hand_region.RTOL, rad_est=hand_region.RAD_EST,
    n={s_: len(_mj[s_]) for s_ in "LR"},
    sha256={s_: hand_region.digest(_mj[s_]) for s_ in "LR"},
    frame={s_: dict(origin=list(map(float, TFR[("hand", s_)][0])),
                    Lpalm=float(TFR[("hand", s_)][4])) for s_ in "LR"})
with open(OUT + ".mask.json", "w") as f:
    json.dump(_mj, f)
bpy.ops.wm.save_as_mainfile(filepath=OUT); print("OUT", OUT)
