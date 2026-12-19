# -*- coding: utf-8 -*-
"""ao_face_sample.py — AO 条件扫描：换 AO 距离 / 换面组，判据会不会翻

## 为什么要这个

`bake_probe` 只回答了「这一组 582 面，在 30 mm 半径下」这一条件。但「AO 亮 = 朝外」这句话
本身带条件：AO 半径短 → 只看局部贴合，半径长 → 看整具身体的包夹。同一批面在 5 mm 下可能
是亮的，在 500 mm 下可能黑——真要翻转，得先知道在哪儿翻。

## 做法（逐面采样，不依赖栅格化）

UV 展开一次，之后每个条件只换 AO 距离重烘，**逐面在 UV 三角形内取 3 个内点**采 AO 值。
不去栅格化整张图，就不会再踩「亚像素三角被整数截断」那个坑。

## 用法

    blender -b --factory-startup -P _rigcheck/ao_face_sample.py -- \
        --src v4.obj --groups groups.json --outdir D --tag v4ao \
        [--dists 5,30,120,500] [--res 512] [--samples 8] [--flip flip.obj]

`groups.json` 形如 `{"class_I": [..faces..], "block0": [..], ...}`（1-based 还是 0-based 看输入：
本工具一律按 **0-based 面序号**，与 OBJ 里的出现顺序一致）。
`--flip` 给翻好绕序的副本时，额外烘一组「翻面后」的数值做对照。
"""

import os
import sys

import bpy

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.aobake_blender import bake_ao as _shared_bake_ao, build_uv_mesh
import numpy as np

_HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from proc_io import read_json, write_json  # noqa: E402

from core.cli import payload as _argv, probe_options as _kv
from core.mesh_io import load_probe_obj as load_obj


def build(name, V, F, uv=None):
    obj = build_uv_mesh(name, V, F, uv)
    return obj


def smart_uv(ob, margin=0.001):
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=margin, area_weight=0.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    ld = ob.data.uv_layers.active.data
    return [(d.uv[0], d.uv[1]) for d in ld]


def bake_ao(ob, res, samples, dist, path):
    """委托 `core.aobake_blender`：扫描口径 margin=0（不打外扩，避免掩膜膨胀污染逐面采样）。"""
    return _shared_bake_ao(ob, res, samples, dist, path, margin=0)

def face_uvs(uv, F):
    """逐面 UV 三角形列表（按面自己的 loop 顺序，扇形三角化）。"""
    out, base = [], 0
    for f in F:
        pts = uv[base:base + len(f)]
        tris = [(pts[0], pts[k], pts[k + 1]) for k in range(1, len(f) - 1)]
        out.append(tris)
        base += len(f)
    return out


def sample_faces(ao, tris_list, F, res):
    """逐面在 UV 三角形内取 3 个内点（重心 1/3 与两个偏置）采 AO，返回逐面均值。"""
    vals = []
    for tris, f in zip(tris_list, F):
        if not tris:
            vals.append(None)
            continue
        s, n = 0.0, 0
        for (p0, p1, p2) in tris:
            for (w0, w1, w2) in ((1 / 3, 1 / 3, 1 / 3), (0.6, 0.2, 0.2), (0.2, 0.2, 0.6)):
                u = w0 * p0[0] + w1 * p1[0] + w2 * p2[0]
                v = w0 * p0[1] + w1 * p1[1] + w2 * p2[1]
                x = int(min(res - 1, max(0, u * res)))
                y = int(min(res - 1, max(0, v * res)))
                s += float(ao[y, x])
                n += 1
        vals.append(s / n if n else None)
    return vals


def stat(vals, idx):
    v = [vals[i] for i in idx if 0 <= i < len(vals) and vals[i] is not None]
    if not v:
        return {"faces": 0}
    v.sort()
    n = len(v)
    return {"faces": n, "mean": round(sum(v) / n, 4), "p10": round(v[int(n * 0.1)], 4),
            "p50": round(v[n // 2], 4), "p90": round(v[int(n * 0.9)], 4),
            "frac_gt_0.3": round(sum(1 for x in v if x > 0.3) / n, 3),
            "frac_lt_0.1": round(sum(1 for x in v if x < 0.1) / n, 3)}


def _cyclic_equal(a, b):
    n = len(a)
    if n != len(b):
        return False
    return any(all(a[(i + k) % n] == b[i] for i in range(n)) for k in range(n))


def validate_flip(V, F, Vf, Ff, tol=1e-5):
    """翻面副本必须与原件同顶点坐标、同面数，且逐面是原环序或反向环序的循环移位。

    否则 UV loop 位置和 AO 采样面号对不上，B 组读数就是错的对照，必须拒绝烘焙。
    """
    issues = []
    if len(V) != len(Vf):
        issues.append("顶点数不一致：%d vs %d" % (len(V), len(Vf)))
    else:
        bad = []
        for i, (a, b) in enumerate(zip(V, Vf)):
            if max(abs(float(x) - float(y)) for x, y in zip(a, b)) > tol:
                bad.append(i)
        if bad:
            issues.append("顶点坐标不一致 %d 个（前几例 %s）" % (len(bad), bad[:5]))
    if len(F) != len(Ff):
        issues.append("面数不一致：%d vs %d" % (len(F), len(Ff)))
    else:
        bad = []
        for fi, (f, g) in enumerate(zip(F, Ff)):
            if len(f) != len(g) or not (_cyclic_equal(f[::-1], g) or _cyclic_equal(f, g)):
                bad.append(fi)
        if bad:
            issues.append("面环序/顶点对应不一致 %d 面（前几例 %s）" % (len(bad), bad[:5]))
    return issues


def main():
    kv = _kv(_argv())
    src, outdir = kv.get("src"), kv.get("outdir")
    tag = kv.get("tag", "ao")
    groups_path = kv.get("groups")
    dists = [float(x) / 1000.0 for x in kv.get("dists", "5,30,120,500").split(",")]
    res = int(kv.get("res", 512))
    samples = int(kv.get("samples", 8))
    flip = kv.get("flip")
    if not (src and outdir and groups_path):
        print("ao_face_sample: 需要 --src --groups --outdir")
        return 2
    os.makedirs(outdir, exist_ok=True)

    groups = read_json(groups_path)
    V, F = load_obj(src)
    Vf, Ff = (load_obj(flip) if flip else (None, None))
    if flip:
        issues = validate_flip(V, F, Vf, Ff)
        if issues:
            print("AO_FLIP_INVALID " + "; ".join(issues))
            return 2
        print("AO_FLIP_OK verts=%d faces=%d" % (len(Vf), len(Ff)))

    # UV 只展开一次，所有条件共用（换条件不换 UV，读数才可比）
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obA = build("A", V, F)
    uv = smart_uv(obA)
    tris = face_uvs(uv, F)

    out = {"src": os.path.abspath(src), "contract": "ao-condition-sweep/2026-12-15",
           "res": res, "samples": samples, "dists_mm": [d * 1000 for d in dists],
           "groups": {k: len(v) for k, v in groups.items()}, "rows": []}

    for d in dists:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        obA2 = build("A", V, F, uv=uv)
        ao = bake_ao(obA2, res, samples, d, os.path.join(outdir, "%s_A_%dmm.png" % (tag, d * 1000)))
        vals = sample_faces(ao, tris, F, res)
        row = {"dist_mm": d * 1000, "A": {k: stat(vals, v) for k, v in groups.items()}}
        if flip:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            obB = build("B", V, Ff, uv=uv)
            aoB = bake_ao(obB, res, samples, d,
                          os.path.join(outdir, "%s_B_%dmm.png" % (tag, d * 1000)))
            valsB = sample_faces(aoB, tris, Ff, res)
            row["B"] = {k: stat(valsB, v) for k, v in groups.items()}
        out["rows"].append(row)
        line = "AO %4.0f mm |" % (d * 1000)
        for k in groups:
            a = row["A"][k]
            line += " %s 均 %.3f 亮%% %.0f |" % (k, a.get("mean", -1), 100 * a.get("frac_gt_0.3", 0))
        print(line)

    write_json(os.path.join(outdir, "%s_sweep.json" % tag), out, indent=1)
    print("AO → %s" % os.path.join(outdir, "%s_sweep.json" % tag))
    return 0


if __name__ == "__main__":
    sys.exit(main())