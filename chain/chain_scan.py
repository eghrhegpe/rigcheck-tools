# -*- coding: utf-8 -*-
"""chain_scan.py — 骨链覆盖速报（CHAINSCAN JSON）：逐侧逐段给出 resolve/coverage 判词。

用法: blender -b <x.blend> -P chain_scan.py [-- <x.blend>]
只读；覆盖 thigh/shin/foot/toe 四类骨链（旧版漏 toe）。默认汇总绑定到同一骨架的全部网格
（拆分件资产只看最大单件会漏掉大部分覆盖）。退出码：0 没有硬缺陷（CHAIN_UNBALANCED 只作
提示——占比不均匀不等于蒙皮错误，是否处理由调用方决定）；2 存在 CHAIN_BROKEN / CHAIN_ABSENT。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, json  # noqa: E402
import chain as CH  # noqa: E402
from chain import chain_common as CC  # noqa: E402
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402


def scan(ob=None, arm=None):
    """返回 CHAINSCAN 结构；找不到蒙皮网格/骨架时抛 RuntimeError（显式失败，不静默空成功）。

    ob=None 时汇总绑定到同一骨架的**全部网格**（拆分件资产只看最大单件会漏掉大部分覆盖）；
    显式传 ob 则只测该件。"""
    if ob is None:
        seed = pick_largest_skinned_mesh(default=None)
        if seed is None:
            raise RuntimeError("CHAINSCAN-NO-MESH 场景里没有蒙皮网格")
        if arm is None:
            arm = CC.armature_of_mesh(seed)
            if arm is None:
                raise RuntimeError("CHAINSCAN-NO-ARM 网格 %s 没有指向骨架的 Armature 修改器" % seed.name)
        meshes = CC.bound_meshes(arm) or [seed]
    else:
        if arm is None:
            arm = CC.armature_of_mesh(ob)
            if arm is None:
                raise RuntimeError("CHAINSCAN-NO-ARM 网格 %s 没有指向骨架的 Armature 修改器" % ob.name)
        meshes = [ob]
    order, W = CC.weight_matrix_multi(meshes)
    groups = {n: j for j, n in enumerate(order)}       # 列号 = weight_matrix 的列序
    bone_geo = CC.bone_geo_mm(arm)
    pm = CC.parent_map(arm.data.bones)
    out = {"file": bpy.data.filepath.split("/")[-1], "mesh": seed.name if ob is None else ob.name,
           "meshes": [m.name for m in meshes], "sides": {}}
    for side in ("L", "R"):
        res = {}
        for kind in CH.KINDS_ORDER:
            segs = CH.resolve(kind, side, bone_geo, groups, parent_of=pm)
            cov = CH.coverage(segs, W)
            v, why = CH.chain_verdict(cov)
            res[kind] = {"verdict": v, "why": why,
                         "segs": [{"n": r["name"].replace("DEF-", ""), "share": r["share"], "v": r["verts"]}
                                  for r in cov]}
        out["sides"][side] = res
    return out


FAIL_VERDICTS = ("CHAIN_BROKEN", "CHAIN_ABSENT")   # 硬缺陷：链断/无有效覆盖
WARN_VERDICTS = ("CHAIN_UNBALANCED",)               # 提示：占比悬殊，不定性为错


def summarize(out):
    """按判词分类：返回 (bad, warn)，元素为 (side, kind, verdict, why)。"""
    bad, warn = [], []
    for side, res in out["sides"].items():
        for kind, r in res.items():
            item = (side, kind, r["verdict"], r.get("why", ""))
            if r["verdict"] in FAIL_VERDICTS:
                bad.append(item)
            elif r["verdict"] in WARN_VERDICTS:
                warn.append(item)
    return bad, warn


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if a:                      # 显式路径优先：已打开别的文件时也必须切过去，不静默沿用
        bpy.ops.wm.open_mainfile(filepath=a[0])
    try:
        out = scan()
    except RuntimeError as e:
        print("CHAINSCAN FAIL｜%s" % e)
        return 2
    print("CHAINSCAN " + json.dumps(out, ensure_ascii=False))
    bad, warn = summarize(out)
    if warn:
        print("CHAINSCAN WARN 段占比不均（仅提示，不判失败）："
              + ", ".join("%s/%s=%s" % (s, k, w) for s, k, _v, w in warn))
    return 2 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())