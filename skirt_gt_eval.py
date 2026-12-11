"""用上游 MMD 商用件的「裙骨」当 ground truth，量四条判据的 precision/recall/IoU。

为什么：四条判据自己互相比较只能说明谁更宽松；只有对照人类绑过的裙骨权重，
才能回答「认出来的到底是不是裙」。GT = 裙骨上权重 >0.05 的顶点。
用法: blender -b -P _rigcheck/skirt_gt_eval.py -- <a.blend> [b.blend ...]
"""
import bpy, sys, os, math, re, json, bmesh
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from parts.reframe import fit
from parts import hair as hair_mod, leg as leg_mod, arm as arm_mod, headneck as hn_mod
from skirt_rule_eval import rule_A, rule_B, rule_C, rule_D, RULES

SK = re.compile(r"スカート|裙|skirt", re.I)
HA = re.compile(r"髪|发|hair", re.I)


def build(co, edges, n):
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
    return ctx


for path in sys.argv[sys.argv.index("--") + 1:]:
    tag = os.path.basename(path).replace(".blend", "")
    bpy.ops.wm.open_mainfile(filepath=path)
    best = None
    for o in [x for x in bpy.data.objects if x.type == "MESH"]:
        gi = {g.index: g.name for g in o.vertex_groups}
        gt = set(); gh = set()
        for v in o.data.vertices:
            for ge in v.groups:
                nm = gi.get(ge.group, "")
                if ge.weight > 0.05:
                    if SK.search(nm): gt.add(v.index)
                    elif HA.search(nm): gh.add(v.index)
        if gt and (best is None or len(gt) > len(best[1])):
            best = (o, gt, gh)
    if not best:
        print("E " + json.dumps({"tag": tag, "err": "no skirt bones"})); continue
    o, GT, GH = best
    me = o.data; MW = o.matrix_world
    co = [MW @ v.co for v in me.vertices]; n = len(co)
    ctx = build(co, [(e.vertices[0], e.vertices[1]) for e in me.edges], n)
    taken, owner = set(), {}
    for P in (hair_mod.Hair, leg_mod.Leg, arm_mod.Arm, hn_mod.HeadNeck):
        p_ = P()
        for i in p_.claim(ctx, taken).items():
            if i in taken: continue
            taken.add(i[0]); owner[i[0]] = p_.name
    rec = dict(tag=tag, mesh=o.name[:28], n=n, gt=len(GT), gt_hair=len(GH),
               hem=round(ctx["ref"].z_hem, 3), hip=round(ctx["ref"].z_hip, 3))
    for name, fn in RULES.items():
        out = fn(ctx, taken); hit = len(out)
        tp = len(set(out) & GT)
        p = tp / max(1, hit); r = tp / max(1, len(GT))
        rec[name] = dict(n=hit, tp=tp, P=round(p, 3), R=round(r, 3),
                         IoU=round(tp / max(1, hit + len(GT) - tp), 3))
    print("G " + json.dumps(rec, ensure_ascii=False))
