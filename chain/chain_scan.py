# -*- coding: utf-8 -*-
"""chain_scan.py — 骨链覆盖速报（CHAINSCAN JSON）：逐侧逐段给出 resolve/coverage 判词。

用法: blender -b <x.blend> -P chain_scan.py [-- <x.blend>]
只读；覆盖 thigh/shin/foot/toe 四类骨链（旧版漏 toe）。退出码：0 全部 CHAIN_OK，
2 存在 CHAIN_BROKEN / CHAIN_ABSENT / CHAIN_UNBALANCED。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, json  # noqa: E402
import chain as CH  # noqa: E402
from chain import chain_common as CC  # noqa: E402
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402


def scan(ob=None, arm=None):
    """返回 CHAINSCAN 结构；找不到蒙皮网格/骨架时抛 SystemExit（显式失败，不静默空成功）。"""
    ob = ob or pick_largest_skinned_mesh()
    if arm is None:
        mods = [m for m in ob.modifiers if m.type == 'ARMATURE' and m.object is not None]
        if not mods:
            raise SystemExit("CHAINSCAN-NO-ARM 网格 %s 没有指向骨架的 Armature 修改器" % ob.name)
        arm = mods[0].object
    order, W = CC.weight_matrix_of(ob)
    groups = {n: j for j, n in enumerate(order)}       # 列号 = weight_matrix 的列序
    bone_geo = CC.bone_geo_mm(arm)
    out = {"file": bpy.data.filepath.split("/")[-1], "sides": {}}
    for side in ("L", "R"):
        res = {}
        for kind in CH.KINDS_ORDER:
            segs = CH.resolve(kind, side, bone_geo, groups)
            cov = CH.coverage(segs, W)
            v, why = CH.chain_verdict(cov)
            res[kind] = {"verdict": v, "why": why,
                         "segs": [{"n": r["name"].replace("DEF-", ""), "share": r["share"], "v": r["verts"]}
                                  for r in cov]}
        out["sides"][side] = res
    return out


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if a:                      # 显式路径优先：已打开别的文件时也必须切过去，不静默沿用
        bpy.ops.wm.open_mainfile(filepath=a[0])
    out = scan()
    print("CHAINSCAN " + json.dumps(out, ensure_ascii=False))
    bad = [k for s in out["sides"].values() for k, r in s.items()
           if r["verdict"] in ("CHAIN_BROKEN", "CHAIN_ABSENT", "CHAIN_UNBALANCED")]
    return 2 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())