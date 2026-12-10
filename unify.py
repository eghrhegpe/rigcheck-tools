"""手区统一审计入口（大统一）：一个命令跑完 骨架判定 → 域 → G1–G5，输出表格 + JSON。

用法:
  blender -b -P _rigcheck/unify.py -- --all            # 全库
  blender -b -P _rigcheck/unify.py -- <file.blend> ...  # 指定件
"""
import bpy, sys, os, json, glob, hashlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hand_region as HR
from core.rig import pick, world_co, bone_segs, ownership, side_verdict, chain_names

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
    rig, mesh = pick()
    if not rig or not mesh:
        return None
    co = world_co(mesh)
    segs = bone_segs(rig)
    if "DEF-hand.L" not in segs:
        return dict(file=os.path.basename(path), skip="no_DEF_hand")
    hb = rig.data.bones["DEF-hand.L"]
    center = (rig.matrix_world @ hb.head_local + rig.matrix_world @ hb.tail_local) / 2
    own, cand = ownership(co, segs, center)
    sides = {s: side_verdict(rig, co, s, own, segs) for s in "LR"}
    gname = {g.index: g.name for g in mesh.vertex_groups}
    res = dict(file=os.path.basename(path), mesh=mesh.name, verts=len(co), rig_bones=len(rig.data.bones),
               sides=sides, gates={})
    for s in "LR":
        b = rig.data.bones["DEF-hand." + s]
        fr = HR.palm_frame(co, rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local)
        if not fr:
            res["gates"][s] = dict(mask=0, err="palm_frame_none")
            continue
        idx = HR.mask_indices(co, fr)
        hn = "DEF-hand." + s
        gi = mesh.vertex_groups.get(hn)
        ws, top1 = [], 0
        chain = chain_names(gname.values(), s)
        for vi in idx:
            d = {}
            for ge in mesh.data.vertices[vi].groups:
                d[gname[ge.group]] = ge.weight
            ws.append(d.get(hn, 0.0))
            if d:
                bn = max(d, key=d.get)
                if bn in chain:
                    top1 += 1
        n = len(idx)
        res["gates"][s] = dict(
            mask=n, mask_sha=HR.digest(idx),
            p10=round(pct(ws, 0.10), 3), p50=round(pct(ws, 0.50), 3), max=round(max(ws) if ws else 0.0, 3),
            top1_chain=round(top1 / n, 3) if n else 0.0,
            G1=(pct(ws, 0.50) >= G1_P50 and pct(ws, 0.10) >= G1_P10),
            G3=(max(ws) if ws else 0) >= G3_MAX and (top1 / n if n else 0) >= G3_TOP1)
    a = [res["gates"][s].get("p50", 0) for s in "LR"]
    b = [res["gates"][s].get("p10", 0) for s in "LR"]
    res["gates"]["G2"] = abs(a[0] - a[1]) <= G2_MAXDLT and abs(b[0] - b[1]) <= G2_MAXDLT
    res["verdict"] = "RIG_UNUSABLE" if not all(sides[s]["ok"] for s in "LR") else (
        "PASS" if all(res["gates"][s].get("G1") and res["gates"][s].get("G3") for s in "LR") and res["gates"]["G2"] else "FAIL")
    return res


out = []
print("UF file|verts|rigOK_L/R|A1_hand_L/R|mask_L/R|p50_L/R|G1|G3|G2|verdict")
for f in FILES:
    r = audit(f)
    if not r or r.get("skip"):
        continue
    out.append(r)
    s = r["sides"]; g = r["gates"]
    print("UF %-32s %6d %d/%d %4d/%-4d %5d/%-5d %.2f/%-5.2f %d/%d %d/%d %s %s" % (
        r["file"][:32], r["verts"], s["L"]["ok"], s["R"]["ok"],
        s["L"]["a1_hand"], s["R"]["a1_hand"],
        g["L"].get("mask", 0), g["R"].get("mask", 0),
        g["L"].get("p50", 0), g["R"].get("p50", 0),
        g["L"].get("G1", 0), g["R"].get("G1", 0),
        g["L"].get("G3", 0), g["R"].get("G3", 0),
        g["G2"], r["verdict"]))
print("UF TOTAL=%d  RIG_UNUSABLE=%d" % (len(out), sum(1 for r in out if r["verdict"] == "RIG_UNUSABLE")))
json.dump(out, open(os.path.join(HERE, "reports", "unify_audit.json"), "w"), ensure_ascii=False, indent=1)
