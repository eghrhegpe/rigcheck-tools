"""换指标：裙判据的真需求不是「和人工裙骨完全重合」，而是「不许吃腿、不许把腿算进裙」。
GT：裙骨(スカート|裙) 权重>.05 = SK；腿骨(足|ひざ|脚|もも|thigh|shin|leg) 权重>.3 = LG。
量：裙认领里落在 LG 的比例（吃腿率）、腿认领里落在 SK 的比例（裙被腿吃率）。
"""
import bpy, sys, os, math, re, json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from parts.reframe import fit
from parts import hair as hair_mod, leg as leg_mod, arm as arm_mod, headneck as hn_mod

SK = re.compile(r"スカート|裙", re.I)
LG = re.compile(r"^(右|左)?(足|ひざ|脚|もも)|thigh|shin|^leg", re.I)

for path in sys.argv[sys.argv.index("--") + 1:]:
    tag = os.path.basename(path).replace(".blend", "")
    bpy.ops.wm.open_mainfile(filepath=path)
    best = None
    for o in [x for x in bpy.data.objects if x.type == "MESH"]:
        gi = {g.index: g.name for g in o.vertex_groups}
        sk, lg = set(), set()
        for v in o.data.vertices:
            for ge in v.groups:
                nm = gi.get(ge.group, "")
                if ge.weight > 0.05 and SK.search(nm):
                    sk.add(v.index)
                if ge.weight > 0.30 and LG.search(nm):
                    lg.add(v.index)
        if sk and (best is None or len(sk) > len(best[1])):
            best = (o, sk, lg)
    o, SKV, LGV = best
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
    base = {}
    for P in (hair_mod.Hair, leg_mod.Leg, arm_mod.Arm, hn_mod.HeadNeck):
        p_ = P()
        for i in p_.claim(ctx, taken).items():
            if i in taken: continue
            taken.add(i[0]); owner[i[0]] = p_.name
    r = ctx["ref"]
    rad = [math.hypot(c.x - cx, c.y - cy) for c in co]
    dlg = [min(r.dleg(c)) for c in co]; rlg = [r.r_leg(c.z) for c in co]
    zs = [c.z for c in co]

    def claimB(kr=2.2, kl=1.25, lo_off=-0.01, hk=0.16, veto=False):
        lo = r.z_hem + lo_off * H; hi = r.z_hip + hk * H
        out = set()
        for i in range(n):
            if i in taken: continue
            if zs[i] < lo or zs[i] > hi: continue
            if rad[i] < kr * r.r_shin: continue
            if dlg[i] < kl * rlg[i]: continue
            if veto and ctx["isl"][ctx["isl_of"].get(i, 0)]["z1"] < r.z_hem: continue
            out.add(i)
        return out

    legset = {i for i, pn in owner.items() if pn == "leg"}
    rows = [("B 默认(2.2/1.25/-0.01/0.16)", claimB()),
            ("B 标定(1.8/1.0/-0.02/0.10)", claimB(1.8, 1.0, -0.02, 0.10)),
            ("B 标定+窄岛否决", claimB(1.8, 1.0, -0.02, 0.10, True))]
    print("H %-6s n=%d SK=%d LG=%d leg_claim=%d" % (tag, n, len(SKV), len(LGV), len(legset)))
    for name, out in rows:
        eat = len(out & LGV) / max(1, len(out))
        miss = len(legset & SKV) / max(1, len(legset))
        cov = len(out & SKV) / max(1, len(SKV))
        print("H   %-30s 认领=%5d 吃腿率=%.3f 裙覆盖率=%.3f 腿认领里是裙=%.3f" % (name, len(out), eat, cov, miss))
