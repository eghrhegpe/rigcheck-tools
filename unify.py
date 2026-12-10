"""手区统一审计入口（大统一）：一个命令跑完 骨架判定 → 域 → G1–G5，输出表格 + JSON。

用法:
  blender -b -P _rigcheck/unify.py -- --all            # 全库
  blender -b -P _rigcheck/unify.py -- <file.blend> ...  # 指定件
"""
import bpy, sys, os, json, glob, hashlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hand_region as HR
from core.rig import pick, world_co, bone_segs, ownership, side_verdict, chain_names, nearest_names

A = sys.argv[sys.argv.index("--") + 1:]
ALL = "--all" in A
FILES = [] if ALL else [x for x in A if x.endswith(".blend")]
if ALL:
    FILES = sorted(glob.glob("/home/user/dev/AI-3d-model-library/rigcheck-dist/**/*.blend", recursive=True))

G1_P50, G1_P10 = 0.3, 0.05
G2_MAXDLT = 0.1
G3_MAX, G3_TOP1 = 0.6, 0.95


def pct(xs, q):
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def audit(path):
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    except Exception:
        return None
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    parts = [o for o in bpy.data.objects if o.type == "MESH" and len(o.vertex_groups) > 0 and len(o.data.vertices) > 0]
    if not arms or not parts:
        return None
    rig = max(arms, key=lambda r: len(r.data.bones))
    mesh = max(parts, key=lambda m: len(m.data.vertices))
    co, src = [], []
    for o in parts:
        for vi, v in enumerate(o.data.vertices):
            co.append(o.matrix_world @ v.co)
            src.append((o, vi))

    segs = bone_segs(rig)
    if "DEF-hand.L" not in segs:
        return dict(file=os.path.basename(path), skip="no_DEF_hand")
    hb = rig.data.bones["DEF-hand.L"]
    center = (rig.matrix_world @ hb.head_local + rig.matrix_world @ hb.tail_local) / 2
    own, cand = ownership(co, segs, center)
    sides = {s: side_verdict(rig, co, s, own, segs) for s in "LR"}
    gname = {g.index: g.name for g in mesh.vertex_groups}
    def wdict(i):
        o, vi = src[i]
        return {o.vertex_groups[ge.group].name: ge.weight for ge in o.data.vertices[vi].groups}
    res = dict(file=os.path.basename(path), mesh=mesh.name, parts=len(parts), verts=len(co), rig_bones=len(rig.data.bones),
               sides=sides, gates={})
    names, ncan = nearest_names(co, segs, center)
    for s in "LR":
        hn = "DEF-hand." + s
        chain = chain_names(set(gname.values()), s)
        hand_idx = [vi for vi, bn in enumerate(names) if bn == hn]
        chain_idx = [vi for vi, bn in enumerate(names) if bn in chain]

        def stat(idx):
            ws, t1 = [], 0
            for vi in idx:
                d = wdict(vi)
                ws.append(d.get(hn, 0.0))
                if d and max(d, key=d.get) in chain:
                    t1 += 1
            n = len(idx)
            return dict(n=n, p10=round(pct(ws, .10), 3), p50=round(pct(ws, .50), 3),
                        max=round(max(ws) if ws else 0.0, 3),
                        top1=round(t1 / n, 3) if n else 0.0)

        hand = stat(hand_idx)
        full = stat(chain_idx)
        b = rig.data.bones["DEF-hand." + s]
        fr = HR.palm_frame(co, rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local)
        mv1 = len(HR.mask_indices(co, fr)) if fr else 0
        res["gates"][s] = dict(
            dom_a1=hand["n"], dom_chain=full["n"], mask_v1=mv1,
            p10=hand["p10"], p50=hand["p50"], max=hand["max"],
            top1_chain=full["top1"],
            G1=(hand["p50"] >= G1_P50 and hand["p10"] >= G1_P10 and hand["n"] >= 50),
            G3=(hand["max"] >= G3_MAX and full["top1"] >= G3_TOP1))
    a = [res["gates"][s].get("p50", 0) for s in "LR"]
    b = [res["gates"][s].get("p10", 0) for s in "LR"]
    res["gates"]["G2"] = abs(a[0] - a[1]) <= G2_MAXDLT and abs(b[0] - b[1]) <= G2_MAXDLT
    res["verdict"] = "RIG_UNUSABLE" if not all(sides[s]["ok"] for s in "LR") else (
        "PASS" if all(res["gates"][s].get("G1") and res["gates"][s].get("G3") for s in "LR") and res["gates"]["G2"] else "FAIL")
    return res


out = []
print("UF file|verts|rigOK|domL/R|p50L/R|t1L/R|G1L/R|G3L/R|G2|verdict")
for f in FILES:
    r = audit(f)
    if not r or r.get("skip"):
        continue
    out.append(r)
    s = r["sides"]; g = r["gates"]
    print("UF %-30s %6d %d%d %4d/%-4d %.2f/%-5.2f %.2f/%-5.2f %d/%d %d/%d %d %s" % (
        r["file"][:30], r["verts"], s["L"]["ok"], s["R"]["ok"],
        g["L"].get("dom_a1", 0), g["R"].get("dom_a1", 0),
        g["L"].get("p50", 0), g["R"].get("p50", 0),
        g["L"].get("top1_chain", 0), g["R"].get("top1_chain", 0),
        g["L"].get("G1", 0), g["R"].get("G1", 0),
        g["L"].get("G3", 0), g["R"].get("G3", 0),
        g["G2"], r["verdict"]))
print("UF TOTAL=%d  RIG_UNUSABLE=%d" % (len(out), sum(1 for r in out if r["verdict"] == "RIG_UNUSABLE")))
json.dump(out, open(os.path.join(HERE, "reports", "unify_audit.json"), "w"), ensure_ascii=False, indent=1)
