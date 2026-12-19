"""手区统一审计入口（大统一）。

§二十.143 后的口径：
  骨架裁决 = PMX 比例带 + L/R 对称性（不依赖骨段）
  A1 两种段定义并报（tail / mmd），只作 diagnostic —— 它对段定义敏感（同件 1502->0）
  MASK-v1（tail 轴，冻结）与 MASK-v2（前臂轴候选）双跑，两域各出一组 p50/top1

用法:
  blender -b -P _rigcheck/unify.py -- --all
  blender -b -P _rigcheck/unify.py -- <file.blend> ...
"""
import bpy, sys, os, json, glob
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from core.cli import payload as _argv  # noqa: E402
from paths_hash import dist_path  # noqa: E402  路径唯一事实源
import rigcheck_util as _ru  # noqa: E402  （原子写：崩溃/断电不留半截 JSON）
from hand import hand_region as HR
from core.rig import bone_segs, mmd_segs, nearest_names
from core.prefilter import chain_metrics, verdict as pf_verdict

A = _argv()
ALL = "--all" in A
FILES = [x for x in A if x.endswith(".blend")]
if ALL:
    FILES = sorted(f for f in glob.glob(os.path.join(str(dist_path("")), "**", "*.blend"), recursive=True)
                   if "/.work/" not in f)

G1_P50, G1_P10 = 0.3, 0.05
G3_MAX, G3_TOP1 = 0.6, 0.95
HAND_MIN = 50


def pct(xs, q):
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


CTRL_PRE = ("WGT-", "WGT_", "VIS-", "VIS_", "ORG-", "ORG_", "RIG-", "RIG_")


def is_render_mesh(o):
    """排除 WGT/VIS/ORG 控制件与 Metarig 辅助体。
    依据 §二十.144：控制件顶点恰好落在骨 head 上，会把"骨贴网格"测成 0.0mm（循环证据），
    并给 A1/MASK 注入约 3k 个非网格顶点。"""
    if o.type != "MESH" or not len(o.data.vertices):
        return False
    n = o.name
    if n.startswith(CTRL_PRE):
        return False
    if "Metarig" in n or "metarig" in n:
        return False
    return True


def collect(rig):
    co, src = [], []
    for o in bpy.data.objects:
        if not is_render_mesh(o):
            continue
        M = o.matrix_world
        for vi, v in enumerate(o.data.vertices):
            co.append(M @ v.co)
            src.append((o, vi))
    return co, src


def audit(path):
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    except Exception:
        return None
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return None
    from core.rigpick import pick_measured_rig
    _pk = pick_measured_rig()
    if not _pk["ok"]:
        return dict(file=os.path.basename(path), verdict=_pk["verdict"],
                    targets=_pk.get("targets"), max_bones_rig=_pk.get("max_bones_rig"),
                    reason="Body 的 Armature 修改器指向不唯一/缺失，无法确定被测骨架（§二十.154）")
    rig = _pk["rig"]
    co, src = collect(rig)
    if not co:
        return None
    res = dict(file=os.path.basename(path), verts=len(co), rig_bones=len(rig.data.bones))

    # §二十.149 姿态闸门：非 T-pose 不给任何分数，直接 POSE_BLOCKED
    from core.pose import classify as _pose_cls
    pz = _pose_cls(rig)
    res["pose"] = pz
    if pz["pose"] != "T_POSE":
        res["verdict"] = "POSE_BLOCKED"
        res["reason"] = "非 T-pose（%s, %s）禁止进入骨架/权重管线" % (pz["pose"], pz["note"])
        return res

    mL, mR = chain_metrics(rig, "L"), chain_metrics(rig, "R")
    pf, pfd = pf_verdict(mL, mR)
    res.update(prefilter=pf, pf_detail=pfd,
               metrics={"L": {k: v for k, v in mL.items() if k != "axis"},
                        "R": {k: v for k, v in mR.items() if k != "axis"}})

    hb = rig.data.bones.get("DEF-hand.L")
    if hb is None:
        res["verdict"] = "SKEL_MISSING"
        return res
    center = rig.matrix_world @ hb.head_local

    segs_t = bone_segs(rig)
    segs_m, fb = mmd_segs(rig)
    names_t, _ = nearest_names(co, segs_t, center)
    names_m, _ = nearest_names(co, segs_m, center)

    def wdict(i):
        o, vi = src[i]
        return {o.vertex_groups[ge.group].name: ge.weight for ge in o.data.vertices[vi].groups}

    diag, dom = {}, {}
    for s in "LR":
        hn = "DEF-hand." + s
        diag[s] = dict(a1_tail=sum(1 for n in names_t if n == hn),
                       a1_mmd=sum(1 for n in names_m if n == hn))
        b = rig.data.bones.get(hn)
        fb_ = rig.data.bones.get("DEF-forearm." + s)
        if b is None:
            dom[s] = dict(err="no_hand")
            continue
        h = rig.matrix_world @ b.head_local
        mask = {}
        try:
            fr1 = HR.palm_frame(co, h, rig.matrix_world @ b.tail_local)
            mask["v1"] = set(HR.mask_indices(co, fr1)) if fr1 else set()
        except Exception:
            mask["v1"] = set()
        fr2 = None
        if fb_ is not None and mL["axis"] is not None and mL["palm_len"]:
            ax = mL["axis"] if s == "L" else mR["axis"]
            pl = mL["palm_len"] if s == "L" else mR["palm_len"]
            if ax is not None and pl:
                fr2 = HR.palm_frame_v2(co, h, ax, pl)
        mask["v2"] = set(HR.mask_indices(co, fr2)) if fr2 else set()

        def stat(idx):
            ws, t1 = [], 0
            chain = {hn} | {n for n in idx_names if n.startswith("DEF-f_") or n.startswith("DEF-palm.")}
            for vi in idx:
                d = wdict(vi)
                ws.append(d.get(hn, 0.0))
                if d and max(d, key=d.get) in chain:
                    t1 += 1
            n = len(idx)
            return dict(n=n, p50=round(pct(ws, .50), 3), p10=round(pct(ws, .10), 3),
                        top1=round(t1 / n, 3) if n else 0.0)
        idx_names = set()
        for o in bpy.data.objects:
            if o.type == "MESH":
                idx_names |= {g.name for g in o.vertex_groups}
        st = {k: stat(sorted(v)) for k, v in mask.items()}
        dom[s] = dict(mask_n={k: len(v) for k, v in mask.items()},
                      v1=st["v1"], v2=st["v2"],
                      glow=(st["v2"]["p50"] >= G1_P50 and st["v2"]["p10"] >= G1_P10 and st["v2"]["n"] >= HAND_MIN),
                      g3=(st["v2"]["p50"] >= G3_MAX and st["v2"]["top1"] >= G3_TOP1))

    res["diag_a1"] = diag
    res["dom"] = dom
    ok = [dom[s].get("glow", False) if isinstance(dom.get(s), dict) else False for s in "LR"]
    g3 = [dom[s].get("g3", False) if isinstance(dom.get(s), dict) else False for s in "LR"]
    res["hand"] = "HAND_OK" if all(ok) and all(g3) else "HAND_FAIL"
    if pf != "SKEL_OK":
        res["verdict"] = pf
    else:
        res["verdict"] = "HAND_OK" if all(ok) and all(g3) else "HAND_FAIL"
    res["mmd_fallback"] = sum(1 for b in fb if ".L" in b or ".R" in b)
    return res


out = []
print("UF file|pref|palm/fore|fore/uarm|sh/uarm|sym|A1tL/R|A1mL/R|maskV1|maskV2|p50_V1|p50_V2|G1|G3|verdict")
for f in FILES:
    r = audit(f)
    if not r:
        continue
    out.append(r)
    if "prefilter" not in r:
        print("UF %-34s %-18s %s  %s" % (r["file"][:34], r.get("verdict", "?"),
              (r.get("pose") or {}).get("pose", "-") if isinstance(r.get("pose"), dict) else "-",
              (r.get("targets") or r.get("reason", ""))))
        continue
    if r.get("verdict") == "POSE_BLOCKED":
        print("UF %-34s %-18s POSE_BLOCKED  %s" % (r["file"][:34], r["pose"]["pose"], r["pose"]["note"]))
        continue
    m, d = r.get("metrics", {}), r.get("diag_a1", {})
    dm, dv = r.get("dom", {}), r.get("dom", {})
    def g(side, k):
        return (dv.get(side) or {}).get(k, {}) if isinstance(dv.get(side), dict) else {}
    print("UF %-34s %-18s %-6s %-7s %-7s %-5s %4d/%-4d %4d/%-4d %4d/%-4d %4d/%-4d %.2f/%-4.2f %.2f/%-4.2f %d/%d %d/%d %s" % (
        r["file"][:34], r["prefilter"],
        (m.get("L") or {}).get("palm/fore", "-"), (m.get("L") or {}).get("fore/uarm", "-"), (m.get("L") or {}).get("sh/uarm", "-"),
        "Y" if r["pf_detail"].get("asym") else "n",
        (d.get("L") or {}).get("a1_tail", 0), (d.get("R") or {}).get("a1_tail", 0),
        (d.get("L") or {}).get("a1_mmd", 0), (d.get("R") or {}).get("a1_mmd", 0),
        g("L", "mask_n").get("v1", 0), g("R", "mask_n").get("v1", 0),
        g("L", "mask_n").get("v2", 0), g("R", "mask_n").get("v2", 0),
        g("L", "v1").get("p50", 0), g("R", "v1").get("p50", 0),
        g("L", "v2").get("p50", 0), g("R", "v2").get("p50", 0),
        int(g("L", "glow") is True), int(g("R", "glow") is True),
        int(g("L", "g3") is True), int(g("R", "g3") is True),
        r["verdict"]))

from collections import Counter
c = Counter(r["verdict"] for r in out)
print("UF TOTAL=%d  %s" % (len(out), "  ".join("%s=%d" % kv for kv in sorted(c.items()))))
os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
_ru.write_json(os.path.join(HERE, "reports", "unify_audit.json"), out, indent=1)
