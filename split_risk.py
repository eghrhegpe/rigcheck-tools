"""split_risk.py — 拆件前的结构风险体检（只报数，不判语义）。

每个 blend：
  blades 对象数 / shells 壳数 / max_shell 最大壳面数与占比
  tiny    面数 < 0.5% 的小件（眼眉嘴贴片、纽扣、发饰）
  inner   完全被另一壳包围盒包住的壳（隐藏几何，拆完会露空/重复）
  mirror  与另一壳镜像且面数相近（对称重复，单侧拆会漏）
  zero    零面积面（出口 zero_area 直接 rc=1）
  nus     非均匀缩放对象 / unit_scale
  axis    包围盒最长轴（机位与朝向的前置条件）

用法：
  blender -b x.blend --python-exit-code 2 -P _rigcheck/split_risk.py -- --out r.json
"""
import argparse, json, os, sys
import bpy, bmesh
from mathutils import Vector

EPS = 1e-5


def shells_of(me):
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    seen, out = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack, comp = [f], []
        seen.add(f.index)
        while stack:
            cur = stack.pop(); comp.append(cur)
            for e in cur.edges:
                for lf in e.link_faces:
                    if lf.index not in seen:
                        seen.add(lf.index); stack.append(lf)
        vs = {v for fc in comp for v in fc.verts}
        co = [v.co for v in vs]
        mn = Vector((min(c.x for c in co), min(c.y for c in co), min(c.z for c in co)))
        mx = Vector((max(c.x for c in co), max(c.y for c in co), max(c.z for c in co)))
        cen = sum(co, Vector()) / len(co)
        out.append({"faces": len(comp), "bbox": [list(mn), list(mx)], "cen": list(cen)})
    zero = sum(1 for f in bm.faces if f.calc_area() < 1e-9)
    bm.free()
    return out, zero


def analyze(objs):
    tot = sum(len(o.data.polygons) for o in objs)
    if not tot:
        return None
    shells, zero = [], 0
    for o in objs:
        sh, z = shells_of(o.data)
        for s in sh:
            s["obj"] = o.name
        shells += sh; zero += z
    bb = [Vector((1e9,)*3), Vector((-1e9,)*3)]
    for s in shells:
        for i in (0, 1, 2):
            bb[0][i] = min(bb[0][i], s["bbox"][0][i])
            bb[1][i] = max(bb[1][i], s["bbox"][1][i])
    dim = bb[1] - bb[0]
    valid = sorted([s for s in shells if s["faces"] >= 2], key=lambda s: -s["faces"])
    singles = len(shells) - len(valid)
    maxsh = valid[0]
    tiny = [s for s in valid if s["faces"] < tot * 0.005]
    inner = []
    for a in shells:
        for b in shells:
            if a is b or a["faces"] > b["faces"]:
                continue
            inside = all(a["bbox"][0][i] >= b["bbox"][0][i] - EPS and
                         a["bbox"][1][i] <= b["bbox"][1][i] + EPS for i in range(3))
            if inside and a["faces"] >= 4:
                deep = all(abs(a["cen"][i] - b["cen"][i]) <= (b["bbox"][1][i] - b["bbox"][0][i]) / 2 + EPS
                           for i in range(3))
                inner.append({"obj": a["obj"], "faces": a["faces"], "in": b["obj"],
                              "deep": deep})
                break
    mirror = []
    for i, a in enumerate(shells):
        for b in shells[i + 1:]:
            if a["obj"] == b["obj"] and abs(a["faces"] - b["faces"]) <= max(2, a["faces"] * 0.02):
                if abs(a["cen"][0] + b["cen"][0]) < 0.02 * max(dim.length, 1e-6) + EPS:
                    mirror.append({"obj": a["obj"], "faces": a["faces"]})
                    break
    h = dim[2] if dim.length else 1.0
    z0, z1 = bb[0][2], bb[1][2]
    hh = max(z1 - z0, 1e-9)
    tops = []
    for s in valid[:8]:
        zlo, zhi = s["bbox"][0][2], s["bbox"][1][2]
        tops.append({"obj": s["obj"], "faces": s["faces"],
                     "z": [round((zlo - z0) / hh, 2), round((zhi - z0) / hh, 2)]})
    fused = sum(1 for s in valid if (s["bbox"][1][2] - z0) / hh > 0.85 and
                (s["bbox"][0][2] - z0) / hh < 0.45 and s["faces"] > tot * 0.1)
    nus = []
    for o in objs:
        sc = [abs(v) for v in o.scale]
        if max(sc) > 0 and (max(sc) - min(sc)) / max(sc) > 1e-3:
            nus.append(o.name)
    return {"objects": len(objs), "faces": tot, "shells": len(shells),
            "max_shell": {"obj": maxsh["obj"], "faces": maxsh["faces"],
                          "share": round(maxsh["faces"] / tot, 3)},
            "tops": [],
            "tiny": {"count": len(tiny), "faces": sum(s["faces"] for s in tiny)},
            "inner": {"count": len(inner), "deep": sum(1 for s in inner if s["deep"]),
                      "top": sorted(inner, key=lambda s: -s["faces"])[:4]},
            "mirror": {"count": len(mirror)},
            "fused_long": fused,
            "tops": tops,
            "zero": zero, "nus": nus,
            "unit_scale": bpy.context.scene.unit_settings.scale_length,
            "axis": "XYZ"[max(range(3), key=lambda i: dim[i])],
            "dims": [round(x, 3) for x in dim],
            "materials": sorted({m.name for o in objs for m in o.data.materials if m})[:6],
            "objects_list": sorted([(o.name, len(o.data.polygons)) for o in objs],
                                   key=lambda t: -t[1])[:5]}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    objs = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons)]
    r = analyze(objs) or {}
    r["blend"] = bpy.data.filepath
    json.dump(r, open(a.out, "w"), ensure_ascii=False, indent=1)
    print("RISK", json.dumps({k: r[k] for k in ("objects", "shells", "max_shell", "tiny",
                                                "inner", "mirror", "zero", "axis")},
                             ensure_ascii=False))


main()
