"""裙骨换手处定向细分（skirt_densify）。

背景（ADR-009 §二十.235）：裙骨的超 gate 红不是"权重过渡带不够宽"，而是**换手处没有顶点**——
两类缺口：
  P1 裙腰：hips 与 SKIRT-* 在 z=533.7 一条 30mm 边上整段换手（SKIRT-ROOT X+45° 85.22mm）；
  P2 裙内：裙腰 -0 层与 -2 层用 64mm 长边直连，跨过 -1 层（SKIRT-4-2 Z+45° 33.08mm）。
权重过渡带（把 SKIRT 权重乘 t 摊给 hips）实测把 85.22 放大到 85.41、超 gate 边 150→566，
因为带内同样没有顶点，摊薄只把撕裂换了位置。

判据与躯干 torso_densify 同源，只是"换手对"不同：
  P1  s = ΣSKIRT-*/(ΣSKIRT-* + w_hips)，选 |Δs|>thr_p1 且 rest>min_edge_p1；
  P2  裙内相邻边，选 L1(两端权重向量)>thr_p2 且 rest>min_edge_p2。

用法：
  blender -b --factory-startup <in.blend> -P skirt_densify.py -- <out.blend> [opts]
opts:
  --thr-p1 0.10 --cuts-p1 2 --rounds-p1 2 --min-edge-p1 6
  --thr-p2 0.15 --cuts-p2 1 --rounds-p2 3 --min-edge-p2 3
  --no-p1 / --no-p2        只跑其中一段
打 `RESULT {...}` 供工具链与台账解析。
"""

import sys

import bmesh
import bpy


def _argv():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def main():
    argv = _argv()
    if not argv:
        print("用法: skirt_densify.py <out.blend> [--thr-p1 ...]")
        raise SystemExit(2)
    out = argv[0]
    opts = {
        "thr_p1": 0.10, "cuts_p1": 2, "rounds_p1": 2, "min_edge_p1": 6.0,
        "thr_p2": 0.15, "cuts_p2": 1, "rounds_p2": 3, "min_edge_p2": 3.0,
    }
    flags = {"no_p1": False, "no_p2": False}
    for i, a in enumerate(argv):
        if not a.startswith("--") or i + 1 >= len(argv):
            continue
        k = a[2:].replace("-", "_")
        if k in opts:
            opts[k] = type(opts[k])(argv[i + 1])
        elif k in flags:
            flags[k] = True

    obj = max((o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000),
              key=lambda o: len(o.data.vertices))
    me = obj.data
    vgs = {vg.name: vg.index for vg in obj.vertex_groups}
    SK = {i for n, i in vgs.items() if n.startswith("SKIRT-")}
    HI = vgs.get("DEF-hips")
    if not SK or HI is None:
        print("skirt_densify: 找不到 SKIRT-* 顶点组或 DEF-hips")
        raise SystemExit(2)

    v0, f0 = len(me.vertices), len(me.polygons)
    picked = {"p1": [], "p2": []}

    def wvec(idx):
        return {g.group: g.weight for g in me.vertices[idx].groups if g.weight > 1e-4}

    # ---- P1 裙腰 hips↔SKIRT 换手 ----
    if not flags["no_p1"]:
        for rnd in range(opts["rounds_p1"]):
            bm = bmesh.new()
            bm.from_mesh(me)
            bm.verts.ensure_lookup_table()
            sel = []
            for e in bm.edges:
                ends = []
                for vt in e.verts:
                    a = a_sum = 0.0
                    h = 0.0
                    for g in me.vertices[vt.index].groups:
                        if g.group in SK:
                            a += g.weight
                        elif g.group == HI:
                            h = g.weight
                    ends.append(a / (a + h) if (a + h) > 1e-6 else None)
                if ends[0] is None or ends[1] is None:
                    continue
                if abs(ends[0] - ends[1]) > opts["thr_p1"] and e.calc_length() * 1000 > opts["min_edge_p1"]:
                    sel.append(e)
            if not sel:
                break
            bmesh.ops.subdivide_edges(bm, edges=sel, cuts=opts["cuts_p1"], use_grid_fill=False)
            bm.to_mesh(me)
            bm.free()
            me.update()
            picked["p1"].append(len(sel))
            print(f"P1 轮{rnd + 1}: 选 {len(sel)} 条")

    # ---- P2 裙内跨骨 ----
    if not flags["no_p2"]:
        for rnd in range(opts["rounds_p2"]):
            bm = bmesh.new()
            bm.from_mesh(me)
            bm.verts.ensure_lookup_table()
            sel = []
            for e in bm.edges:
                a, b = e.verts[0].index, e.verts[1].index
                wa, wb = wvec(a), wvec(b)
                if not (set(wa) & SK and set(wb) & SK):
                    continue
                l1 = sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in set(wa) | set(wb))
                if l1 > opts["thr_p2"] and e.calc_length() * 1000 > opts["min_edge_p2"]:
                    sel.append(e)
            if not sel:
                break
            bmesh.ops.subdivide_edges(bm, edges=sel, cuts=opts["cuts_p2"], use_grid_fill=False)
            bm.to_mesh(me)
            bm.free()
            me.update()
            picked["p2"].append(len(sel))
            print(f"P2 轮{rnd + 1}: 选 {len(sel)} 条")

    bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(out))
    print("RESULT " + str({
        "script": "skirt_densify", "out": out.rsplit("/", 1)[-1],
        "verts": [v0, len(me.vertices)], "faces": [f0, len(me.polygons)],
        "picked_p1": picked["p1"], "picked_p2": picked["p2"],
        **{k: v for k, v in opts.items()},
    }).replace("'", '"'))


if __name__ == "__main__":
    main()
