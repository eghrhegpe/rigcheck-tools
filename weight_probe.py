# -*- coding: utf-8 -*-
"""weight_probe.py — 三轴权重度量的 L2：动态差分探针（转一根骨，看谁真的动）

    blender -b asset.blend --python weight_probe.py -- \
        [--chain hand,leg] [--side L,R] [--deg 20] [--thr 2] [--out r.json] [--quiet] [--strict]

为什么要有（docs/774）：仓里原有的权重判据 `misbind_audit` 是「顶点到**主导骨**线段的
**欧氏**距离 > tol」。这个判据在 T-pose 上**结构性失效**——手伸出去以后，双马尾末端、
袖口、裙片欧氏上就落在手 5–10cm 内，它判「合法」。实测丛雨：手骨转 20° 带动 **2404**
个顶点，其中真正手权重 >0.5 的只有 **168** 个（7%），一半以上主导骨是 `thigh.L`。

所以「权重脏不脏」要换成一个**看得见**的量：把某根控制骨转一个小角度，逐顶点比形变后的
顶点差。动了的集合就是「美术眼里跟着手走的东西」——它不依赖权重表，也不依赖判据假设。

读数（每个 chain × side）：
  `moved`    差分位移 > thr 的顶点数（这根骨真正在拖的量）
  `pure`     其中「该链权重和 > 0.2」的数量（该动的）
  `purity`   pure / moved —— **主判据**：这根骨动的东西里，有多少真是它的
  `seize`    moved - pure（被带着飞的布/发/腿）
  `dist_p90` moved 顶点到该链最近骨段的距离 p90（几何外溢的粗看，不进判定）

判定（只看纯度，**不看距离**——距离判据正是被 T-pose 打败的那个）：
      `NO_DRIVER` 找不到能驱出位移的控制骨（候选都缺失）
      `NO_GEOM`   骨动了但几何几乎不动 = 该链没刷到权重
      `LEAK`      purity < 该链下限（手/臂 50%、腿 30%）
      `PARTIAL`   purity < 该链合格线（手/臂 80%、腿 55%）
      `CLEAN`

腿的门限比手松一档是**有理由的**：这批资产 0 根 skirt 骨，裙片只能靠大腿带，
「腿一动带起裙摆」是必然，不是缺陷；手/臂则应该几乎只动自己。

驱动骨优先级：`{chain}_fk.{side}` → `{chain}_{side}` → `DEF-{chain}.{side}`。
**DEF 骨被 Copy Transforms 约束覆盖**，直接转它 0 位移——那不是「没权重」而是「没驱动」，
所以必须按候选逐个试到有位移为止，并如实记下最后用的是哪根（`driver` 字段）。
"""
import json
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import parse_kv_argv  # noqa: E402

PROBE_REV = 1                 # 判据版本（随 --out 读数固化）
MIN_W = 1e-4                  # 计入权重的下限
PURE_W = 0.2                  # 「该链真拥有」的权重和门槛
NO_GEOM_MOVED = 20            # 位移顶点少于此数 ⇒ 该链基本没刷上

# chain → 组成该链的 DEF 骨名前缀。手链不含 forearm：小臂是上游，混进来会把「前臂带布」算成手。
CHAINS = {
    "hand": ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb"),
    "arm": ("upper_arm", "forearm", "hand", "palm", "f_index", "f_middle", "f_ring",
            "f_pinky", "thumb"),
    "leg": ("thigh", "shin", "foot", "toe"),
}
# 驱动骨根名不能由 chain 名直接拼：Rigify 的腿控制骨叫 `thigh_fk.L` 而不是 `leg_fk.L`。
DRIVER_ROOT = {"hand": "hand", "arm": "upper_arm", "leg": "thigh"}
REF_BONE = {"hand": "DEF-hand", "arm": "DEF-upper_arm", "leg": "DEF-thigh"}
# (CLEAN, LEAK) 纯度门限，百分比口径（与 purity 同量纲，别再传 0.8）。
EXPECT = {"hand": (80.0, 50.0), "arm": (80.0, 50.0), "leg": (55.0, 30.0)}
DEFAULT_EXPECT = (80.0, 50.0)


def chain_owns(name, chain, side):
    """顶点组/骨名是否属于该 chain 该侧（DEF-hand.L / DEF-palm.04.L / hand.L 都算）。"""
    fams = CHAINS.get(chain)
    if not fams:
        return False
    if side and not name.endswith("." + side):
        return False
    base = name[4:] if name.startswith("DEF-") else name
    return base.split(".")[0] in fams


def driver_candidates(chain, side):
    """驱动骨候选，按「控制骨优先、DEF 最后」排序。"""
    root = DRIVER_ROOT.get(chain, chain)
    ref = REF_BONE.get(chain, "DEF-" + chain)
    suf = f".{side}" if side else ""
    return [f"{root}_fk{suf}", f"{root}{suf}", f"{ref}{suf}"]


def resolve_driver(names, chain, side):
    """从现有骨名里挑第一个存在的候选；都不存在返回 None。"""
    have = set(names)
    for c in driver_candidates(chain, side):
        if c in have:
            return c
    return None


def chain_verdict(moved, pure, driver=None, chain="hand"):
    """五档判定，只看纯度。moved/pure 是计数，比例在这里算，避免调用侧两套写法。"""
    if driver is None:
        return "NO_DRIVER"
    if moved < NO_GEOM_MOVED:
        return "NO_GEOM"
    clean_p, leak_p = EXPECT.get(chain, DEFAULT_EXPECT)
    purity = 100.0 * pure / moved
    if purity < leak_p:
        return "LEAK"
    if purity < clean_p:
        return "PARTIAL"
    return "CLEAN"


def _fmt_row(r):
    return (f"CHAIN {r['chain']}.{r['side'] or '-'} driver={r['driver'] or '-'} "
            f"moved={r['moved']} pure={r['pure']} ({r['purity']}%) "
            f"seize={r['seize']} d90={r['dist_p90_mm']}mm "
            f"disp90={r['dyn_p90_mm']}mm L={r['bone_len_mm']}mm → {r['verdict']}")


def collect(arm, body, pairs, deg, thr):
    """对每个 (chain, side) 转一次控制骨，返回读数行。"""
    from math import radians

    names = [g.name for g in body.vertex_groups]
    bone_names = [b.name for b in arm.data.bones]
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}

    def verts():
        dg = bpy.context.evaluated_depsgraph_get()
        ev = body.evaluated_get(dg)
        me = ev.to_mesh()
        a = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", a)
        a = a.reshape(-1, 3).copy()
        ev.to_mesh_clear()
        return a

    dom = []
    for v in body.data.vertices:
        best, bw = -1, 0.0
        for g in v.groups:
            if g.weight > bw:
                best, bw = g.group, g.weight
        dom.append(names[best] if best >= 0 else "NONE")
    dom = np.array(dom)

    nv = len(body.data.vertices)
    gmap = {}
    for gi, gn in enumerate(names):
        for ch, s in pairs:
            if chain_owns(gn, ch, s):
                gmap.setdefault((ch, s), set()).add(gi)
    own = {k: np.zeros(nv) for k in pairs}
    for v in body.data.vertices:
        for g in v.groups:
            for k, gis in gmap.items():
                if g.group in gis:
                    own[k][v.index] += g.weight

    bpy.context.view_layer.update()
    base = verts()
    rows = []
    for ch, s in pairs:
        driver = resolve_driver(bone_names, ch, s)
        used, disp = None, np.zeros(len(base))
        if driver:
            for cand in [driver] + [c for c in driver_candidates(ch, s) if c != driver]:
                pb = arm.pose.bones.get(cand)
                if pb is None:
                    continue
                pb.rotation_euler = (radians(deg), 0.0, 0.0)
                bpy.context.view_layer.update()
                cur = verts()
                pb.rotation_euler = (0.0, 0.0, 0.0)
                bpy.context.view_layer.update()
                d = np.linalg.norm(cur - base, axis=1) * 1000.0
                if (d > thr).sum() >= 1:
                    used, disp = cand, d
                    break
        if used is None:
            rows.append(dict(chain=ch, side=s, driver=None, moved=0, pure=0, purity=0.0,
                             seize=0, dist_p50_mm=0.0, dist_p90_mm=0.0, bone_len_mm=0.0,
                             dyn_p50_mm=0.0, dyn_p90_mm=0.0, top_dom=[], verdict="NO_DRIVER",
                             tried=driver_candidates(ch, s)))
            continue
        mask = disp > thr
        moved = int(mask.sum())
        pure = int((mask & (own[(ch, s)] > PURE_W)).sum())
        cands = [n for n in segs if chain_owns(n, ch, s)]
        dist = np.full(len(base), 9.9)
        for n in cands:
            h, t = segs[n]
            dd = t - h
            L2 = float(dd @ dd) or 1e-9
            u = np.clip(((base - h) @ dd) / L2, 0.0, 1.0)
            dist = np.minimum(dist, np.linalg.norm(base - h - u[:, None] * dd, axis=1))
        dist *= 1000.0
        ref = f"{REF_BONE.get(ch, 'DEF-' + ch)}.{s}" if s else REF_BONE.get(ch, "DEF-" + ch)
        blen = 0.0
        if ref in segs:
            h, t = segs[ref]
            blen = float(np.linalg.norm(t - h)) * 1000.0
        comp = {}
        for n in dom[mask]:
            comp[n] = comp.get(n, 0) + 1
        rows.append(dict(
            chain=ch, side=s, driver=used, moved=moved, pure=pure,
            purity=round(100.0 * pure / max(1, moved), 1), seize=moved - pure,
            dist_p50_mm=round(float(np.median(dist[mask])) if moved else 0.0, 1),
            dist_p90_mm=round(float(np.percentile(dist[mask], 90)) if moved else 0.0, 1),
            bone_len_mm=round(blen, 1),
            dyn_p50_mm=round(float(np.median(disp[mask])) if moved else 0.0, 1),
            dyn_p90_mm=round(float(np.percentile(disp[mask], 90)) if moved else 0.0, 1),
            top_dom=sorted(comp.items(), key=lambda kv: -kv[1])[:5],
            verdict=chain_verdict(moved, pure, used, ch), tried=driver_candidates(ch, s)))
    return rows


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    deg = float(o.get("deg", 20.0))
    thr = float(o.get("thr", 2.0))
    chains = [c for c in str(o.get("chain", "hand,leg")).split(",") if c]
    sides = [s for s in str(o.get("side", "L,R")).split(",") if s]
    quiet = "quiet" in o

    from riglib import mesh_children, pick_armature

    arm = pick_armature()
    ad = arm.animation_data
    if ad:                                  # 动作会盖住探针姿态，先摘干净
        for t in ad.nla_tracks:
            t.mute = True
        ad.action = None
    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"
        if "IK_FK" in pb:
            pb["IK_FK"] = 1.0
    body = max(mesh_children(arm), key=lambda m: len(m.data.vertices))

    pairs = list(dict.fromkeys((ch, s) for ch in chains for s in sides))
    rows = collect(arm, body, pairs, deg, thr)
    doc = {"tool_rev": PROBE_REV, "mesh": body.name, "pure_w": PURE_W,
           "deg": deg, "thr_mm": thr, "expect": {k: list(v) for k, v in EXPECT.items()},
           "chains": rows}
    if not quiet:
        for r in rows:
            print(_fmt_row(r))
            if r["top_dom"]:
                print("  moved_dom: " + ", ".join(f"{n}:{c}" for n, c in r["top_dom"]))
    bad = [r for r in rows if r["verdict"] in ("LEAK", "NO_GEOM", "NO_DRIVER")]
    print(f"PROBE {'FAIL' if bad else 'OK'} {len(bad)}/{len(rows)}")
    if o.get("out"):
        p = Path(o["out"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {p}")
    if "strict" in o and bad:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
