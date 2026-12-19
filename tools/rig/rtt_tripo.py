"""rtt_tripo.py — Tripo 41 骨 FBX 库存动画 → 自家骨架重定向（docs/115，芦花试点泛化）

用法：
  blender -b 资产.blend --python _rigcheck/rtt_tripo.py -- <fbx> <out_blend> <map.json>

map.json: {"src_bone": "tgt_bone", ...}；缺省表 UE→Rigify 7 段脊柱版。
骨架自动挑法：取「映射目标骨命中最多」的既有骨架（避开 blend 里的 metarig 与导入的 FBX 骨架）。
方法与坑见 docs/115：本地增量转移（纯旋转），先挂 action 再 keyframe_insert。
"""
import json
import sys
from pathlib import Path

import bpy

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import read_json  # noqa: E402
from riglib import retarget_fbx_onto  # noqa: E402  （重定向编排唯一实现，R14-F4）

FBX = OUT = MAPJ = None
MAP = {}


def _parse_args():
    """argv 与映射表只在运行时解析——import 时不得碰 sys.argv。"""
    global FBX, OUT, MAPJ, MAP
    argv = _argv()
    FBX, OUT, MAPJ = argv[0], argv[1], argv[2]
    MAP = read_json(MAPJ)


def main():
    _parse_args()
    arm_names = {o.name for o in bpy.data.objects}
    before_act = set(bpy.data.actions)
    bpy.ops.import_scene.fbx(filepath=FBX)
    src = next(o for o in bpy.data.objects
               if o.type == "ARMATURE" and o.name not in arm_names)

    # 骨架挑选：既有骨架里映射目标命中最多者（metarig 命中 0）
    tgt, best = None, -1
    for o in bpy.data.objects:
        if o.type != "ARMATURE" or o.name not in arm_names:
            continue
        hit = sum(1 for t in MAP.values() if t in o.pose.bones)
        print("CAND", o.name, "hit", hit)
        if hit > best:
            tgt, best = o, hit
    assert best > 0, "没有任何骨架命中映射目标"
    print("TGT", tgt.name, len(tgt.data.bones), "bones  hit", best)

    tgt.animation_data.action = None  # 多动作循环里逐条挂, 见下
    for t in list(tgt.animation_data.nla_tracks):
        t.mute = True

    # 配对 + 逐条重定向（编排在 riglib，117 坑 1/2 内置）
    act_names = retarget_fbx_onto(src, tgt, MAP, before_acts=before_act)

    for t in list(tgt.animation_data.nla_tracks):
        t.mute = False

    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("SAVED", OUT, "acts", act_names)


if __name__ == "__main__":
    main()
