"""骨名族解析：同一批绑定/动作工具要能同时认 Rigify 与 mixamo 类骨架。

背景（2026-09-12 / 2026-12-09）：`anim_walkgen.py`、`anim_limits.py`、`anim_playback.py`
都写死 `DEF-foot.L` / `thigh_fk.*`，mixamo 类骨架（`mixamorig:LeftFoot`）一跑就 KeyError
或误判 `FROZEN`。本模块只提供一件事：按语义 + 侧别查骨名，族内按优先级取第一个命中。

用法（Blender 脚本内）::

    import sys, os
    from rig_names import resolver
    r = resolver(arm)
    r("foot", "L")   # → "mixamorig:LeftFoot" 或 "DEF-foot.L"
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

FAMILIES = {
    "hips": ["DEF-hips", "hips", "mixamorig:Hips", "Hips", "root"],
    "head": ["DEF-head", "head", "mixamorig:Head", "Head"],
    "thigh": ["DEF-thigh", "thigh_fk", "mixamorig:{S}UpLeg", "{S}UpLeg"],
    "shin": ["DEF-shin", "shin_fk", "mixamorig:{S}Leg", "{S}Leg"],
    "foot": ["DEF-foot", "mixamorig:{S}Foot", "{S}Foot"],
    "toe": ["DEF-toe", "mixamorig:{S}ToeBase", "{S}ToeBase"],
    "upper": ["DEF-upper_arm", "mixamorig:{S}Arm", "{S}Arm"],
    "fore": ["DEF-forearm", "mixamorig:{S}ForeArm", "{S}ForeArm"],
    "hand": ["DEF-hand", "mixamorig:{S}Hand", "{S}Hand"],
}
SIDES = {"L": "Left", "R": "Right"}


def _candidates(sem, side):
    for pat in FAMILIES[sem]:
        if "{S}" in pat:
            yield pat.replace("{S}", SIDES[side])
        elif pat.endswith(".L") or pat.endswith(".R"):
            yield pat[:-2] + "." + side
        elif pat.endswith((".Left", ".Right")):
            yield pat[: -len("Left" if pat.endswith(".Left") else "Right")] + SIDES[side]
        else:
            yield pat
            yield f"{pat}.{side}"   # 无后缀族（Rigify 的 DEF-thigh）也要能按侧命中


def resolver(arm):
    """返回 f(semantic, side) → 骨名或 None。"""
    bones = arm.data.bones if hasattr(arm, "data") else arm

    def f(sem, side="L"):
        for name in _candidates(sem, side):
            if name in bones:
                return name
        return None

    return f


def has_family(arm, sem, side="L"):
    return resolver(arm)(sem, side) is not None
