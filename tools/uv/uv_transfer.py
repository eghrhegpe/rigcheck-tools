#!/usr/bin/env python3
"""按顶点坐标把 UV 从一件搬到另一件——**允许目标面数是源的子集**。

为什么要它（和 uv_swap 的分工）：`uv_swap` 走的是同拓扑装回（面序一致），适用「重展 UV 后装回原件」；
本件走**坐标对齐**（面按顶点世界坐标键匹配），适用「源件 = 原始拓扑，目标件已经删过面/拆过壳」。
本件删 216 面后再装 hc UV 就是这种情形：源 8508 面、目标 8292 面，面序已经错位，同拓扑装回必失配。

用法（blender 内）：
  blender -b target.blend --python uv_transfer.py -- --src src.blend --obj head --out out.blend
闸门：命中率 < --min-hit（默认 0.98）判 FAIL，不写出文件——宁可不出，不出错件。
"""

import argparse
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from rigcheck_util import write_json  # noqa: E402


def key(co):
    return (round(co[0], 5), round(co[1], 5), round(co[2], 5))


def parse(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="提供 UV 的 .blend（内含同名对象）")
    ap.add_argument("--obj", default="head")
    ap.add_argument("--uv", default=None, help="源 UV 层名，缺省用第 0 层")
    ap.add_argument("--min-hit", type=float, default=0.98)
    ap.add_argument("--out", default=None)
    ap.add_argument("--report", default=None)
    return ap.parse_args(argv)


def _face_key(vertices, indices, matrix):
    return tuple(sorted(key(matrix @ vertices[i].co) for i in indices))


def _source_context(src, uv_name):
    sme, smw = src.data, src.matrix_world
    suv = (sme.uv_layers[uv_name] if uv_name else sme.uv_layers[0]).data
    table = {}
    for p in sme.polygons:
        k = _face_key(sme.vertices, p.vertices, smw)
        table.setdefault(k, (p, [sme.vertices[i] for i in p.vertices]))
    return {"sme": sme, "smw": smw, "suv": suv, "table": table}


def _transfer_faces(tgt, source):
    sme, smw, suv, table = source["sme"], source["smw"], source["suv"], source["table"]
    tme, tmw = tgt.data, tgt.matrix_world
    if not tme.uv_layers:
        tme.uv_layers.new(name="UVMap")
    tuv = tme.uv_layers[0].data
    hit = miss = 0
    for p in tme.polygons:
        k = _face_key(tme.vertices, p.vertices, tmw)
        rec = table.get(k)
        if rec is None:
            miss += 1
            continue
        sp, svs = rec
        smap = {key(smw @ v.co): li for v, li in zip(svs, sp.loop_indices)}
        ok = True
        for li in p.loop_indices:
            sl = smap.get(key(tmw @ tme.vertices[tme.loops[li].vertex_index].co))
            if sl is None:
                ok = False
                break
            tuv[li].uv = suv[sl].uv
        hit += 1 if ok else 0
        miss += 0 if ok else 1
    return hit, miss


def _cleanup_source(src):
    bpy.data.objects.remove(src, do_unlink=True)
    for img in list(bpy.data.images):
        if img.users == 0:
            bpy.data.images.remove(img)
    try:
        bpy.ops.outliner.orphans_purge(do_recursive=True)
    except Exception as e:                     # noqa: BLE001
        print("UVT purge skip", e)


def _write_report(a, hit, miss, rate):
    if not a.report:
        return
    import json
    write_json(a.report, {'src': a.src, 'obj': a.obj, 'hit': hit, 'miss': miss,
                          'rate': round(rate, 4), 'verdict': 'OK' if rate >= a.min_hit else 'FAIL'}, indent=1)
    print("UVT REPORT", a.report)


def main():
    a = parse(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    tgt = bpy.data.objects[a.obj]
    before = set(o.name for o in bpy.data.objects)
    bpy.ops.wm.append(filepath=a.src, directory=a.src + "/Object/", filename=a.obj, link=False)
    src = next(o for o in bpy.data.objects if o.name not in before)
    source = _source_context(src, a.uv)
    hit, miss = _transfer_faces(tgt, source)

    rate = hit / max(1, hit + miss)
    print("UVT 源 %s 面=%d 目标面=%d 命中=%d 未命中=%d 命中率=%.4f 判定=%s" % (
        src.name, len(source["sme"].polygons), len(tgt.data.polygons), hit, miss, rate,
        "OK" if rate >= a.min_hit else "FAIL"))
    _cleanup_source(src)
    _write_report(a, hit, miss, rate)
    if rate < a.min_hit:
        print("UVT 命中率不足，不写文件")
        return 1
    if a.out:
        bpy.ops.wm.save_as_mainfile(filepath=a.out)
        print("UVT OUT", a.out)
    return 0

if __name__ == "__main__":
    sys.exit(main())
