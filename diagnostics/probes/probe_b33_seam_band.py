"""批33：缝带改成胯宽比例 + 把残差最大的那件逐点归因。

批30-31 的缝带是固定 5/10/20 mm，读数随它大幅漂（§43.5、§44.4）。本批：
  1 半胯宽 = 大腿骨对投影距离的一半；缝带 eps = k × 半胯宽，按件自适应
  2 `--attr` 模式：给出某件的「对侧顶点」按主导骨族 / 距轴距离 / z 高度分桶
用法：blender -b --factory-startup -P probe_b33_seam_band.py -- --list L [--k 0.3] [--json out] [--attr 路径]
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import os
import sys
from collections import Counter

import bpy
import numpy as np

from core.side import (center_bones, geo_side_2d, hip_halfwidth, judge_side,
                       side_axis, side_columns3, side_of_english, side_of_name,
                       wrong_side)

K = 0.3
MARGIN = 0.5


def _load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    return (max(arms, key=lambda o: len(o.data.bones)) if arms else None)


def _asset_frame(arm, english=False):
    heads = {b.name: (b.head_local.x * 1000.0, b.head_local.y * 1000.0) for b in arm.data.bones}
    axis, mid, pairs = side_axis(heads, english)
    if axis is None:
        return None
    hw = hip_halfwidth(heads, axis, mid, english)
    band = max(15.0, 0.5 * hw) if hw else 15.0
    return {"heads": heads, "axis": axis, "mid": mid, "pairs": pairs, "hip_hw": hw,
            "band": band, "center": center_bones(heads, axis, mid, band)}


def _meshes():
    return [o for o in bpy.data.objects if o.type == "MESH"
            and any(m.type == "ARMATURE" for m in o.modifiers)]


def _weights(ob):
    names = [g.name for g in ob.vertex_groups]
    W = np.zeros((len(ob.data.vertices), len(names)))
    for i, v in enumerate(ob.data.vertices):
        for g in v.groups:
            W[i, g.group] = g.weight
    mw = ob.matrix_world
    pts = np.array([[float((mw @ v.co).x) * 1000.0, float((mw @ v.co).y) * 1000.0]
                    for v in ob.data.vertices])
    return names, W, pts


def census(path, k=K):
    arm = _load(path)
    rec = {"asset": os.path.basename(path), "path": path}
    if arm is None:
        rec["skip"] = "NO_RIG"
        return rec
    eng = False
    heads = arm.data.bones
    sided = [b.name for b in heads if side_of_name(b.name)]
    if len({side_of_name(n) for n in sided}) < 2:
        eng = True
    fr = _asset_frame(arm, eng)
    if fr is None:
        rec.update(skip="NO_AXIS")
        return rec
    hw = fr["hip_hw"]
    eps = k * hw if hw else 5.0
    rec.update(axis=[round(float(v), 3) for v in fr["axis"]],
               hip_hw=(round(hw, 1) if hw else None), eps_mm=round(eps, 1), english=eng,
               center_n=len(fr["center"]), band_mm=round(fr["band"], 1))
    judged = wrong = verts = 0
    per_bone = Counter()
    for ob in _meshes():
        names, W, pts = _weights(ob)
        if not names:
            continue
        geo = geo_side_2d(pts, fr["mid"], fr["axis"], eps)
        dom, strength, j = judge_side(W, names, MARGIN, eng, fr["center"])
        bad = wrong_side(dom, geo)
        judged += int(j.sum())
        wrong += int(bad.sum())
        verts += int(len(pts))
        if bad.any():
            colL, colR, _colC = side_columns3(names, eng)
            for i in np.where(bad)[0]:
                mask = colL if dom[i] < 0 else colR
                w = W[i] * mask
                j = int(np.argmax(w))
                if w[j] > 0:
                    per_bone[names[j]] += 1
    rec.update(verts=verts, judged=judged, wrong=wrong,
               wrong_pct=round(100.0 * wrong / max(1, judged), 2),
               top_bones=per_bone.most_common(5))
    return rec


def attribute(path, k=K, limit=12):
    """逐点归因：对侧顶点按 主导骨 / |轴投影| / z 高度 分桶。"""
    arm = _load(path)
    if arm is None:
        return {"asset": os.path.basename(path), "skip": "NO_RIG"}
    eng = False
    if len({side_of_name(b.name) for b in arm.data.bones if side_of_name(b.name)}) < 2:
        eng = True
    fr = _asset_frame(arm, eng)
    eps = k * fr["hip_hw"] if fr["hip_hw"] else 5.0
    out = {"asset": os.path.basename(path), "eps_mm": round(eps, 1),
           "hip_hw": (round(fr["hip_hw"], 1) if fr["hip_hw"] else None),
           "by_bone": Counter(), "by_dist": Counter(), "by_z": Counter(),
           "by_mesh": Counter(), "samples": []}
    for ob in _meshes():
        names, W, pts = _weights(ob)
        if not names:
            continue
        geo = geo_side_2d(pts, fr["mid"], fr["axis"], eps)
        dom, strength, j = judge_side(W, names, MARGIN, eng, fr["center"])
        bad = wrong_side(dom, geo)
        mw = ob.matrix_world
        zs = np.array([float((mw @ v.co).z) * 1000.0 for v in ob.data.vertices])
        dist = np.abs((pts - fr["mid"]) @ fr["axis"])
        for i in np.where(bad)[0]:
            grp = [(names[g.group], g.weight) for g in ob.data.vertices[i].groups]
            grp.sort(key=lambda t: -t[1])
            out["by_bone"][grp[0][0] if grp else "-"] += 1
            d = float(dist[i])
            out["by_dist"]["%.0f-%.0fmm" % (int(d // 20 * 20), int(d // 20 * 20 + 20))] += 1
            out["by_z"]["z%.0f-%0.0f" % (zs[i] // 100 * 100, zs[i] // 100 * 100 + 100)] += 1
            out["by_mesh"][ob.name] += 1
            if len(out["samples"]) < limit:
                out["samples"].append({"mesh": ob.name, "x": round(float(pts[i][0]), 1),
                                       "y": round(float(pts[i][1]), 1), "z": round(float(zs[i]), 1),
                                       "dom": int(dom[i]), "geo": int(geo[i]),
                                       "dist": round(d, 1), "top": grp[:3]})
    for key in ("by_bone", "by_dist", "by_z", "by_mesh"):
        out[key] = list(out[key].most_common(8))
    return out


def main(argv):
    a = list(argv)
    paths, out, k, attr = [], None, K, None
    while a:
        t = a.pop(0)
        if t == "--list":
            paths += [l.strip() for l in open(a.pop(0)) if l.strip()]
        elif t == "--json":
            out = a.pop(0)
        elif t == "--k":
            k = float(a.pop(0))
        elif t == "--attr":
            attr = a.pop(0)
        else:
            paths.append(t)
    here = os.path.dirname(os.path.abspath(__file__))
    def fix(p):
        if os.path.isabs(p) or os.path.exists(p):
            return p
        for base in ("", os.path.dirname(here)):
            q = os.path.join(base, p)
            if os.path.exists(q):
                return q
        return p
    res = []
    if attr:
        res = [attribute(fix(attr), k)]
    else:
        for p in paths:
            try:
                res.append(census(fix(p), k))
            except Exception as e:
                res.append({"asset": os.path.basename(p), "skip": "ERROR", "err": str(e)[:160]})
    if out:
        write_json(out, {"k": k, "assets": res}, indent=1)
    short = [{kk: v for kk, v in r.items()} for r in res]
    print("SEAMBAND " + json.dumps(short, ensure_ascii=False)[:600])


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
