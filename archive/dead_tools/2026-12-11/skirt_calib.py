"""在上游 GT 上标定裙判据的阈值：网格扫参 + leave-one-out，回答「能不能靠调参把 IoU 推上去」。

预计算每顶点的 rad / dleg / r_leg / z / island，扫参只做比较，避免重复 hypot。
用法: blender -b -P _rigcheck/skirt_calib.py -- <a.blend> <b.blend> <c.blend>
"""
import bpy, sys, os, math, re, json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from parts.reframe import fit
from parts import hair as hair_mod, leg as leg_mod, arm as arm_mod, headneck as hn_mod

SK = re.compile(r"スカート|裙|skirt", re.I)
_MAIN = __name__ == "__main__"


def load(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    best = None
    for o in [x for x in bpy.data.objects if x.type == "MESH"]:
        gi = {g.index: g.name for g in o.vertex_groups}
        gt = set()
        for v in o.data.vertices:
            for ge in v.groups:
                if ge.weight > 0.05 and SK.search(gi.get(ge.group, "")):
                    gt.add(v.index)
        if gt and (best is None or len(gt) > len(best[1])):
            best = (o, gt)
    o, GT = best
    me = o.data; MW = o.matrix_world
    co = [MW @ v.co for v in me.vertices]; n = len(co)
    cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
    H = max(c.z for c in co) - min(c.z for c in co)
    adj = {}
    for e in me.edges:
        x, y = e.vertices
        adj.setdefault(x, []).append(y); adj.setdefault(y, []).append(x)
    isl, seen = [], set()
    for s0 in range(n):
        if s0 in seen: continue
        st = [s0]; seen.add(s0); vs = []
        while st:
            v = st.pop(); vs.append(v)
            for w in adj.get(v, ()):
                if w not in seen: seen.add(w); st.append(w)
        isl.append(vs)
    INFO = []
    for vs in isl:
        zz = [co[i].z for i in vs]; yy = [co[i].y for i in vs]
        INFO.append(dict(vs=vs, n=len(vs), z0=min(zz), z1=max(zz),
                         rm=max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs),
                         ay=sum(abs(y) for y in yy) / len(yy)))
    ramp = lambda v, lo, hi: max(0.0, min(1.0, (v - lo) / (hi - lo))) if hi != lo else 1.0
    ctx = dict(co=co, n=n, cx=cx, cy=cy, H=H, isl=INFO, ramp=ramp, adj=adj)
    ctx["ref"] = fit(co, n); ctx["isl_of"] = {v: k for k, it in enumerate(INFO) for v in it["vs"]}
    taken, owner = set(), {}
    for P in (hair_mod.Hair, leg_mod.Leg, arm_mod.Arm, hn_mod.HeadNeck):
        p_ = P()
        for i in p_.claim(ctx, taken).items():
            if i in taken: continue
            taken.add(i[0]); owner[i[0]] = p_.name
    r = ctx["ref"]
    rad = [math.hypot(c.x - cx, c.y - cy) for c in co]
    dlg = [min(r.dleg(c)) for c in co]
    rlg = [r.r_leg(c.z) for c in co]
    zz = [c.z for c in co]
    iid = [ctx["isl_of"].get(i, -1) for i in range(n)]
    iz1 = [it["z1"] for it in INFO]
    return dict(tag=os.path.basename(path).replace(".blend", ""), n=n, GT=GT, taken=taken,
                rad=rad, dlg=dlg, rlg=rlg, z=zz, iid=iid, iz1=iz1, r=r, H=H)


def claim(M, k_rad, k_leg, lo_off, hi_k, veto):
    r, H, n = M["r"], M["H"], M["n"]
    lo = r.z_hem + lo_off * H
    hi = r.z_hip + hi_k * H
    rout = k_rad * r.r_shin
    out = set()
    rad, dlg, rlg, zs, iid, iz1, taken = M["rad"], M["dlg"], M["rlg"], M["z"], M["iid"], M["iz1"], M["taken"]
    hem = r.z_hem
    for i in range(n):
        if i in taken: continue
        if zs[i] < lo or zs[i] > hi: continue
        if rad[i] < rout: continue
        if dlg[i] < k_leg * rlg[i]: continue
        if veto and iz1[iid[i]] < hem: continue
        out.add(i)
    return out


def prf(pred, GT):
    tp = len(pred & GT); p = tp / max(1, len(pred)); rc = tp / max(1, len(GT))
    return p, rc, tp / max(1, len(pred) + len(GT) - tp)


if not _MAIN:
    pass
else:
    paths = sys.argv[sys.argv.index("--") + 1:]
    MS = [load(p) for p in paths]
    for M in MS:
        print("M %-6s n=%d gt=%d hem=%.3f hip=%.3f rshin=%.4f" %
              (M["tag"], M["n"], len(M["GT"]), M["r"].z_hem, M["r"].z_hip, M["r"].r_shin))
    GRID = [(kr, kl, lo, hk, vt)
            for kr in (1.8, 2.2, 2.6, 3.0)
            for kl in (1.0, 1.2, 1.4)
            for lo in (-0.02, 0.0, 0.03)
            for hk in (0.10, 0.16)
            for vt in (False, True)]
    print("GRID", len(GRID))
    best_per = {}
    for M in MS:
        rows = []
        for g in GRID:
            pred = claim(M, *g)
            p, rc, iou = prf(pred, M["GT"])
            rows.append((iou, p, rc, len(pred), g))
        rows.sort(reverse=True)
        best_per[M["tag"]] = rows
        print("BEST %-6s IoU=%.3f P=%.3f R=%.3f n=%d  %s" % ((M["tag"],) + rows[0][:4] + (rows[0][4],)))
        for row in rows[1:4]:
            print("       %-6s IoU=%.3f P=%.3f R=%.3f n=%d %s" % ((M["tag"],) + row[:4] + (row[4],)))
    # leave-one-out
    print("LOO")
    tot = []
    for k, M in enumerate(MS):
        others = [best_per[MS[j]["tag"]] for j in range(len(MS)) if j != k]
        # 用其他件的最优参数的平均排名挑一组：这里取「其他件 IoU 之和最大」的参数
        score = {}
        for j, rows in enumerate(others):
            for iou, p, rc, npred, g in rows:
                score[g] = score.get(g, 0.0) + iou
        g = max(score, key=score.get)
        pred = claim(M, *g)
        p, rc, iou = prf(pred, M["GT"])
        tot.append(iou)
        print("LOO %-6s 用他件最优参数 %s → IoU=%.3f P=%.3f R=%.3f" % (M["tag"], g, iou, p, rc))
    print("LOO_MEAN %.3f" % (sum(tot) / len(tot)))
