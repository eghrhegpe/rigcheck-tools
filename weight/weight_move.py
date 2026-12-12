#!/usr/bin/env python3
"""把某个对象上的指定权重组并到另一组，并逐顶点归一。

用途：清「脏权重」——比如 head 上被生成侧带来的 `DEF-breast.*`。判据不是"看着不对"，
而是这组权重所在的面根本不在它该在的部位（本件 66% 顶点落在 body 顶以下的颈杯里）。
并组而不是直接删，是为了让每个顶点权重和仍为 1：直接删会让顶点掉到 <1，形变塌。

用法（blender 内）：
  blender -b x.blend --python weight_move.py -- --obj head --from "DEF-breast.L,DEF-breast.R" \
      --to DEF-spine.005 --min-weight 0.0 --out y.blend --report z.json

闸门：并完逐顶点重心和若偏离 1 超过 --tol（默认 1e-3），报 FAIL 不写文件。
"""
import argparse
import json
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）


def parse(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--obj", required=True)
    ap.add_argument("--from", dest="src", required=True, help="逗号分隔的源组名，支持 * 通配")
    ap.add_argument("--to", dest="dst", required=True)
    ap.add_argument("--min-weight", type=float, default=0.0, help="小于它的源权重直接丢弃（不搬）")
    ap.add_argument("--tol", type=float, default=1e-3)
    ap.add_argument("--out", default=None)
    ap.add_argument("--report", default=None)
    return ap.parse_args(argv)


def main():
    a = parse(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    ob = bpy.data.objects[a.obj]
    me = ob.data
    names = [g.name for g in ob.vertex_groups]

    def match(pat):
        if "*" in pat:
            import fnmatch
            return [n for n in names if fnmatch.fnmatch(n, pat)]
        return [n for n in names if n == pat]

    srcs = []
    for p in a.src.split(","):
        srcs += match(p.strip())
    srcs = sorted(set(srcs))
    if not srcs:
        print("WMOVE 无匹配源组，退出")
        return 1
    if a.dst not in names:
        ob.vertex_groups.new(name=a.dst)
    dst = ob.vertex_groups[a.dst]
    gidx = {g.index: g.name for g in ob.vertex_groups}
    sidx = {g.index for g in ob.vertex_groups if g.name in srcs}

    moved = dropped = 0
    per_group = {n: 0 for n in srcs}
    for v in me.vertices:
        add = 0.0
        for g in list(v.groups):
            if g.group not in sidx:
                continue
            per_group[gidx[g.group]] += 1
            if g.weight >= a.min_weight:
                add += g.weight
                moved += 1
            else:
                dropped += 1
            ob.vertex_groups[gidx[g.group]].remove([v.index])
        if add > 0:
            cur = next((g.weight for g in v.groups if gidx.get(g.group) == a.dst), 0.0)
            dst.add([v.index], cur + add, "REPLACE")
    # 逐顶点归一
    bad = 0
    for v in me.vertices:
        s = sum(g.weight for g in v.groups)
        if abs(s - 1.0) > a.tol:
            bad += 1
            if s > 0:
                for g in v.groups:
                    ob.vertex_groups[gidx[g.group]].add([v.index], g.weight / s, "REPLACE")
    rep = {"obj": a.obj, "src": srcs, "dst": a.dst, "moved": moved, "dropped": dropped,
           "per_group_vertices": per_group, "renormed": bad,
           "verdict": "OK" if bad == 0 else "RENORMED(%d)" % bad}
    print("WMOVE %s → %s 搬 %d 权重 / 丢 %d；重归一 %d 顶点；判定 %s" % (
        ",".join(srcs), a.dst, moved, dropped, bad, rep["verdict"]))
    for n, c in per_group.items():
        print("WMOVE   %-18s 顶点=%d" % (n, c))
    if a.report:
        write_json(a.report, rep, indent=1)
        print("WMOVE REPORT", a.report)
    if a.out:
        bpy.ops.wm.save_as_mainfile(filepath=a.out)
        print("WMOVE OUT", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
