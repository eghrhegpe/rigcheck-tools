"""体量测量：一条命令把「上游件」和「交付分件」放在同一把尺子上量，逐 z 带出轮廓对照。

回答的问题：头/颈/身的比例，是生成侧带来的，还是我们手术改出来的？
做法：两边都按 z 分 10 mm 带，报稳健宽/深（p1..p99），逐带配对求差；
交付侧另外报分件 bbox 与权重域（哪个顶点组跑到了哪个对象上——薄片、胸骨这类混绑就藏在这里）。

用法（必须在 blender 里跑，bmesh/权重只有 bpy 能读）：
  blender -b --factory-startup --python body_meter.py -- \
    --set "deli=blend:/path/chain_xxx_v3.blend" \
    --set "up=obj:/path/常陆茉子-校服-混元v1.obj" \
    --json out.json --md out.md

  --set 语法：tag=kind:path[@obj1,obj2]   kind ∈ {blend, obj}
  blend 默认取全部 mesh 对象，可 @ 过滤；obj 恒为单件并集。
产出：stdout 打 METER 横幅摘要，--json 落完整读数，--md 落对照表。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import json
import os
import sys
import argparse
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import body_meter_core as C  # noqa: E402


def load_set(kind, path, only=None):
    """返回 (顶点 (N,3) 世界坐标, 逐对象明细, 对象→顶点组统计, 被跳过的空面对象名)。

    只认有面的网格：交付 blend 里带一批 `WGT-RIG-*` 权重辅助网格（每个 F0、几十个顶点，
    其中 `_root` 铺到 ±0.85 m），第一版把它们并进来，整件宽深被读成 1696 mm。
    """
    skipped = []
    if kind == "blend":
        bpy.ops.wm.open_mainfile(filepath=path)
        objs = [o for o in bpy.data.objects if o.type == "MESH"]
        if only:
            objs = [o for o in objs if o.name in only]
    elif kind == "obj":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.wm.obj_import(filepath=path)
        objs = [o for o in bpy.data.objects if o.type == "MESH"]
    else:
        print(f"未知 kind {kind}", file=sys.stderr)
        raise SystemExit(2)

    V, parts, weights = [], [], {}
    for o in objs:
        if len(o.data.polygons) == 0:
            skipped.append(o.name)
            continue
        mw = o.matrix_world
        co = np.array([(mw @ v.co)[:] for v in o.data.vertices], dtype=float)
        if len(co) == 0:
            continue
        V.append(co)
        gi = {g.index: g.name for g in o.vertex_groups}
        parts.append({"name": o.name, "n_v": len(o.data.vertices), "n_f": len(o.data.polygons),
                      "bbox": C.bbox(co)})
        # 权重域：每个顶点组在这个对象上的顶点数与权重分位
        acc = {}
        for v in o.data.vertices:
            for g in v.groups:
                nm = gi.get(g.group)
                if nm is None:
                    continue
                acc.setdefault(nm, []).append(g.weight)
        if acc:
            weights[o.name] = {
                nm: {"n": len(w), "p50": round(float(np.percentile(w, 50)), 3),
                     "p95": round(float(np.percentile(w, 95)), 3),
                     "max": round(float(np.max(w)), 3),
                     "n_gt01": int((np.array(w) > 0.1).sum())}
                for nm, w in acc.items()}
    V = np.vstack(V) if V else np.zeros((0, 3))
    return V, parts, (weights or None), skipped


def shell_probe(obj_name, max_report=8):
    """把一个对象按面连通块拆壳，逐壳报 bbox/面数/顶点数 + 该壳顶点到其余每个对象表面的最近距离中位数。

    解决的是「这片几何到底是谁的」：与某对象距离 p50 ≈ 0 且 bbox 越出本体 → 复制片；
    与谁都远 → 独立薄片。head 里那 216 面就是这样被认出来的（p50 = 0.0 mm 到 arm_L/R）。
    """
    import bmesh
    from mathutils import kdtree
    o = bpy.data.objects.get(obj_name)
    if o is None or o.type != "MESH":
        return {"error": f"无对象 {obj_name}"}
    mw = o.matrix_world
    me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    seen, shells = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack, comp = [f], []
        seen.add(f.index)
        while stack:
            g = stack.pop()
            comp.append(g.index)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen:
                        seen.add(h.index)
                        stack.append(h)
        shells.append(comp)
    bm.free()
    shells.sort(key=len, reverse=True)

    others = {ob.name: np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
              for ob in bpy.data.objects
              if ob.type == "MESH" and ob.name != obj_name and len(ob.data.polygons) > 0}
    kds = {}
    for nm, P in others.items():
        if len(P) == 0:
            continue
        kd = kdtree.KDTree(len(P))
        for i, q in enumerate(P):
            kd.insert(q, i)
        kd.balance()
        kds[nm] = kd

    out = []
    for comp in shells[:max_report]:
        vi = set()
        for fi in comp:
            vi.update(me.polygons[fi].vertices)   # 5.x 直接给顶点索引
        P = np.array([(mw @ me.vertices[i].co)[:] for i in sorted(vi)])
        row = {"n_f": len(comp), "n_v": len(P), "bbox": C.bbox(P)}
        best = None
        for nm, kd in kds.items():
            d = np.array([kd.find(tuple(q))[2] for q in P]) * 1000.0
            med = float(np.median(d))
            if best is None or med < best[1]:
                best = (nm, med, float(np.percentile(d, 90)))
        if best:
            row["nearest_obj"], row["d_p50_mm"], row["d_p90_mm"] = best[0], round(best[1], 2), round(best[2], 2)
        out.append(row)
    return {"obj": obj_name, "n_shells": len(shells), "shells": out}


def shared_groups(weights, min_n=20):
    """同一顶点组在 ≥2 个对象上都挂了 ≥min_n 个顶点 → 跨件污染候选。"""
    who = {}
    for oname, gs in weights.items():
        for gname, st in gs.items():
            if st["n"] >= min_n:
                who.setdefault(gname, {})[oname] = st["n"]
    return {g: w for g, w in who.items() if len(w) >= 2}


def parse_set(spec):
    tag, rest = spec.split("=", 1)
    kind, path = rest.split(":", 1)
    only = None
    if "@" in path:
        path, names = path.rsplit("@", 1)
        only = {n.strip() for n in names.split(",") if n.strip()}
    return tag, kind, path, only


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", action="append", required=True)
    ap.add_argument("--band", type=float, default=C.BAND_M)
    ap.add_argument("--norm", action="store_true", help="按身高归一：所有读数换成「身高=1」的当量，跨代/跨尺度才可比")
    ap.add_argument("--q", type=float, default=C.Q)
    ap.add_argument("--cmp", action="append", help="tagA:tagB，可重复；缺省比前两套")
    ap.add_argument("--head-obj", default="head")
    ap.add_argument("--shell-probe", default="head", help="按面连通块拆该对象的壳，逐壳报到其它对象表面的最近距离（判「这壳是谁的」）；空串关闭")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args(argv)

    sets, order = {}, []
    for spec in a.set:
        tag, kind, path, only = parse_set(spec)
        if not os.path.exists(path):
            print(f"{tag}: 文件不存在 {path}", file=sys.stderr)
            raise SystemExit(2)
        V, parts, weights, skipped = load_set(kind, path, only)
        k, label, h_raw = C.detect_scale(V)
        V = V * k                       # 一律换成米再比
        V, rot = C.orient(V)            # 最宽的水平轴落到 x（tripo 导出把臂展放在 y 上）
        h_mm = round(float(V[:, 2].max() - V[:, 2].min()) * 1000, 1)
        if a.norm:
            V = V / (h_mm / 1000.0)     # 身高归一 → 读数单位是「身高的千分比」
        prof = C.slice_profile(V, band=a.band, q=a.q)
        rec = {"kind": kind, "path": path, "scale": label, "z_raw": round(h_raw, 4),
               "h_mm": h_mm, "rot_z": rot, "norm": bool(a.norm),
               "bbox": C.bbox(V), "profile": prof, "parts": parts, "weights": weights,
               "skipped_no_face": skipped}
        if kind == "blend" and a.shell_probe:
            rec["shells"] = shell_probe(a.shell_probe)
        if weights:
            head = a.head_obj if a.head_obj in weights else None
            if head:
                hp = [p for p in parts if p["name"] == head][0]["bbox"]
                rec["head_region"] = C.region_metrics(V, hp["z"][0], hp["z"][1], band=a.band, q=a.q)
            rec["shared_groups"] = shared_groups(weights)
        sets[tag] = rec
        order.append(tag)
        bb = rec["bbox"]
        print(f"METER {tag:<10} {label:<4} 高={h_mm:.0f}mm rot={rot} "
              f"高={bb['h']*1000:.0f}mm 宽={bb['w']*1000:.0f}mm 深={bb['d']*1000:.0f}mm "
              f"顶点={bb['n']} 带数={len(prof)} 空面件跳过={len(skipped)}")

    pairs = [c.split(":") for c in (a.cmp or [])] or ([order[:2]] if len(order) >= 2 else [])
    cmps = []
    for ta, tb in pairs:
        if ta not in sets or tb not in sets:
            print(f"--cmp 引用了没加载的套：{ta}:{tb}", file=sys.stderr)
            raise SystemExit(2)
        rows, div, summ = C.compare_profiles(sets[ta]["profile"], sets[tb]["profile"], C.DEV_MM)
        v = C.verdict(sets[ta]["scale"], sets[tb]["scale"], summ)
        cmps.append({"a": ta, "b": tb, "rows": rows, "diverged": div, "summary": summ, "verdict": v,
                     "ratio_a": C.ratios(sets[ta]["profile"]), "ratio_b": C.ratios(sets[tb]["profile"])})
        print(f"METER 对照 {ta} vs {tb}: {v}")

        for r in div[:6]:
            print(f"METER   带 z={r['z']:.2f}m  宽 {r['w_a']*1000:.1f}→{r['w_b']*1000:.1f}mm "
                  f"(Δ{r['dw']:+.1f})  深 {r['d_a']*1000:.1f}→{r['d_b']*1000:.1f}mm (Δ{r['dd']:+.1f})")
    cmp = cmps[0] if cmps else None

    for tag, rec in sets.items():
        sg = rec.get("shared_groups") or {}
        if sg:
            print(f"METER {tag} 跨件权重组 {len(sg)} 个：")
            for g, who in sorted(sg.items(), key=lambda kv: -sum(kv[1].values()))[:12]:
                print(f"METER   {g:<22} " + " ".join(f"{o}={n}" for o, n in who.items()))

    out = {"band": a.band, "q": a.q, "sets": sets, "compare": cmp, "compares": cmps}
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print("METER JSON", a.json)
    if a.md:
        os.makedirs(os.path.dirname(os.path.abspath(a.md)), exist_ok=True)
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(render_md(out))
        print("METER MD", a.md)


def render_md(out):
    L = ["# 体量测量：上游 vs 交付", ""]
    L.append(f"分带 {out['band']*1000:.0f} mm，稳健宽深 p{out['q']:.0f}..p{100-out['q']:.0f}；"
             f"越线 {C.DEV_MM:g} mm 记 DIVERGED。单位一律换算到米。")
    L += ["", "## 全局", "", "| 套 | 尺度 | 高 | 宽 | 深 | 顶点 |", "|---|---|---|---|---|---|"]
    for tag, r in out["sets"].items():
        b = r["bbox"]
        L.append(f"| {tag} | {r['scale']} | {b['h']*1000:.0f} | {b['w']*1000:.0f} | "
                 f"{b['d']*1000:.0f} | {b['n']} |")
    cmp = out.get("compare")
    if cmp:
        L += ["", f"## 逐带对照 `{cmp['a']}` → `{cmp['b']}`", "", f"**判决：{cmp['verdict']}**", ""]
        s = cmp["summary"]
        L.append(f"配对带 {s['bands_matched']}（仅 a {s['bands_only_a']} / 仅 b {s['bands_only_b']}），"
                 f"越线 {s['diverged']} 带；最大 宽 {s['max_dw']:g} mm / 深 {s['max_dd']:g} mm "
                 f"@ z={s['worst_z']} m。")
        if cmp["diverged"]:
            L += ["", "| z(m) | 宽 a | 宽 b | Δ宽 | 深 a | 深 b | Δ深 |", "|---|---|---|---|---|---|---|"]
            for r in cmp["diverged"]:
                L.append(f"| {r['z']:.2f} | {r['w_a']*1000:.1f} | {r['w_b']*1000:.1f} | {r['dw']:+.1f} | "
                         f"{r['d_a']*1000:.1f} | {r['d_b']*1000:.1f} | {r['dd']:+.1f} |")
    for tag, r in out["sets"].items():
        if r.get("parts") and len(r["parts"]) > 1:
            L += ["", f"## `{tag}` 分件", "", "| 对象 | 面 | 顶点 | z | 宽 | 深 |", "|---|---|---|---|---|---|"]
            for p in sorted(r["parts"], key=lambda p: -p["n_f"]):
                b = p["bbox"]
                L.append(f"| {p['name']} | {p['n_f']} | {p['n_v']} | "
                         f"{b['z'][0]:.3f}–{b['z'][1]:.3f} | {b['w']*1000:.0f} | {b['d']*1000:.0f} |")
        if r.get("head_region"):
            h = r["head_region"]
            L += ["", f"`{tag}` 头段 z {h['z'][0]:.3f}–{h['z'][1]:.3f}：高 {h['h']*1000:.0f}，"
                      f"宽 {h['w']*1000:.0f}，深 {h['d']*1000:.0f}，宽峰在 z={h['peak_band_z']}"
                      f"（{h['peak_band_w']*1000:.0f} mm）"]
        sg = r.get("shared_groups") or {}
        if sg:
            L += ["", f"`{tag}` 跨件权重组", "", "| 顶点组 | 分布 |", "|---|---|"]
            for g, who in sorted(sg.items(), key=lambda kv: -sum(kv[1].values())):
                L.append(f"| {g} | " + ", ".join(f"{o}={n}" for o, n in who.items()) + " |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
