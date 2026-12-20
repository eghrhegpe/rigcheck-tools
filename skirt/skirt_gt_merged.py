"""多物体合并后的 GT 复量：MMD 是多物体（裙常单独成模），只取最大 mesh 会截断 GT。
本脚本把同一骨架下所有带权重的 mesh 合并成一份点云（世界坐标 + 全局索引），
GT 取权重并集，再量 B 判据的吃腿率/覆盖率/腿吃裙率。

用法: blender -b -P _rigcheck/skirt_gt_merged.py -- <a.blend> [b.blend ...]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math, re
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from core.reframe import fit
from core.parts import hair as hair_mod, leg as leg_mod, arm as arm_mod, headneck as hn_mod
import skirt_gt

SK = re.compile(r"スカート|裙", re.I)
LG = re.compile(r"^(右|左)?(足|ひざ|脚|もも)|thigh|shin|^leg", re.I)


def gather():
    objs = []
    for o in bpy.data.objects:
        if o.type != "MESH" or not o.vertex_groups:
            continue
        if len(o.data.vertices) < 200:
            continue
        objs.append(o)
    co, edges, gt_sk, gt_lg = [], [], set(), set()
    base = 0
    per = []
    for o in objs:
        MW = o.matrix_world
        me = o.data
        gi = {g.index: g.name for g in o.vertex_groups}
        nv = len(me.vertices)
        for v in me.vertices:
            co.append(MW @ v.co)
        for e in me.edges:
            edges.append((base + e.vertices[0], base + e.vertices[1]))
        sk = lg = 0
        for v in me.vertices:
            for ge in v.groups:
                nm = gi.get(ge.group, "")
                if ge.weight > 0.05 and SK.search(nm):
                    gt_sk.add(base + v.index); sk += 1
                if ge.weight > 0.30 and LG.search(nm):
                    gt_lg.add(base + v.index); lg += 1
        per.append((o.name[:18], nv, sk, lg))
        base += nv
    return co, edges, gt_sk, gt_lg, per


for path in sys.argv[sys.argv.index("--") + 1:]:
    tag = os.path.basename(path).replace(".blend", "")
    bpy.ops.wm.open_mainfile(filepath=path)
    co, edges, SKV, LGV, per = gather()
    n = len(co)
    cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
    H = max(c.z for c in co) - min(c.z for c in co)
    adj = {}
    for x, y in edges:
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
    dlg = [min(r.dleg(c)) for c in co]; rlg = [r.r_leg(c.z) for c in co]
    zs = [c.z for c in co]

    def claimB(kr, kl, lo_off, hk):
        lo = r.z_hem + lo_off * H; hi = r.z_hip + hk * H
        out = set()
        for i in range(n):
            if i in taken: continue
            if zs[i] < lo or zs[i] > hi: continue
            if rad[i] < kr * r.r_shin: continue
            if dlg[i] < kl * rlg[i]: continue
            out.add(i)
        return out

    legset = {i for i, pn in owner.items() if pn == "leg"}
    print("Q %-6s 物体=%d 合并顶点=%d SK=%d LG=%d hem=%.3f hip=%.3f rshin=%.4f" %
          (tag, len(per), n, len(SKV), len(LGV), r.z_hem, r.z_hip, r.r_shin))
    print("Q   per-object %s" % (per,))
    for nm, prm in skirt_gt.claim_profiles():
        out = claimB(*prm)
        eat = len(out & LGV) / max(1, len(out))
        cov = len(out & SKV) / max(1, len(SKV))
        eat2 = len(legset & SKV) / max(1, len(legset))
        iou = len(out & SKV) / max(1, len(out) + len(SKV) - len(out & SKV))
        gv = skirt_gt.judge(eat, cov, eat2, iou)
        print("Q   %s 认领=%6d 吃腿率=%.3f 覆盖率=%.3f 腿吃裙率=%.3f IoU=%.3f → %s %.1f"
              % (nm, len(out), eat, cov, eat2, iou, gv["level"], gv["score"]))
