# -*- coding: utf-8 -*-
"""head_follow.py — 头到底跟不跟颈：读/改生成器留的开关并实测判据

    blender -b x.blend -P head_follow.py -- [--set 1.0] [--out y.blend] [--json r.json]

为什么有（2026-12-06 丛雨长发挂链时发现）」：
  拆件后头发挂在 `DEF-spine.006`，转头一切正常；但**颈一动头就不动**——
  `neck` 前屈/扭转/侧倾 30°，`DEF-spine.006` 转动 **0.00°**，而头壳被 `spine.005`
  的权重带走 15.3 mm。整模时代这股错被 heat 抹平（头发当时归腿），拆开才显形。

根因在生成侧：`MCH-ROT-head` 上挂了一条 `COPY_ROTATION(torso, WORLD/REPLACE 1.0)`，
**把父链（neck）的旋转整个替换成 torso 的**，于是头永远与躯干同向、无视脖子；
`MCH-ROT-neck` 同样一条（0.5）。两条的 influence 都**被驱动器接管**（本文件不改 influence，
改了会被下一帧求值冲掉），驱动变量是骨骼属性：

    torso["head_follow"]  →  MCH-ROT-head.influence = 1 - head_follow
    torso["neck_follow"]  →  MCH-ROT-neck.influence = 1 - neck_follow

**一行修法：`torso["head_follow"] = 1.0`**（生成默认 0.0 = 头只看躯干）。实测 nf=0.5 不动：

    head_follow   颈30°→头(006)   躯干30°→头   头30°→头
    0.0（默认）      0.0°           30.0°        30.0°   ← 颈被吃掉
    1.0              30.0°          30.0°        30.0°   ← 三条都成立

判据（本工具每次跑都实测，不看属性值）：`neck` x+30 → `DEF-spine.006` 转角 ≥ 25°，
且 `torso` y+30、`head` y+30 两条不许退化。`--set` 只写属性，`--out` 才存盘。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys

import riglib
import os
import sys

try:                      # 纯函数（verdict）要给 selftest 用，不拖 bpy
    import bpy  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, write_json  # noqa: E402

HEAD_FOLLOW_REV = 1
PASS_DEG = 25.0     # 30° 输入下，头至少要跟到 25°（留 5° 给 STRETCH_TO 的拉扯）


def verdict(neck_deg: float, torso_deg: float, head_deg: float) -> str:
    """纯函数：三条读数 → 判词。颈被吃掉是 `NECK_EATEN`，其余退化各自报。"""
    if neck_deg < PASS_DEG:
        return "NECK_EATEN"
    if torso_deg < PASS_DEG:
        return "TORSO_BROKEN"
    if head_deg < PASS_DEG:
        return "HEAD_BROKEN"
    return "OK"


def _rot(arm, name, axis, deg):
    pb = arm.pose.bones[name]
    pb.rotation_mode = "XYZ"
    e = list(pb.rotation_euler)
    e[axis] += deg * 3.141592653589793 / 180.0
    pb.rotation_euler = e


def _flush(n=3):
    riglib.flush_view(n)


def _mat(arm):
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    eo = arm.evaluated_get(dg)
    return {n: np.array(eo.pose.bones[n].matrix) for n in ("DEF-spine.005", "DEF-spine.006")}


def _ang(a, b):
    import numpy as np
    d = a.T @ b
    return float(np.degrees(np.arccos(np.clip((np.trace(d[:3, :3]) - 1) / 2.0, -1.0, 1.0))))


def _clear(arm):
    # 本件 --out 会存盘：四元数骨被改成 XYZ 后照 rotation_quaternion 打的键当场死（147 §五 B10）
    riglib.clear_pose(arm, keep_mode=True, flush=_flush)


def measure(arm):
    """三向读数：颈 30° / 躯干 30° / 头 30° 各自把 `DEF-spine.006` 转了多少度。"""
    out = {}
    for tag, bone, axis in (("neck", "neck", 0), ("torso", "torso", 1), ("head", "head", 1)):
        _clear(arm)
        b0 = _mat(arm)
        _rot(arm, bone, axis, 30.0)
        _flush()
        m = _mat(arm)
        out[tag + "_deg"] = round(_ang(b0["DEF-spine.006"], m["DEF-spine.006"]), 1)
        out[tag + "_neck_deg"] = round(_ang(b0["DEF-spine.005"], m["DEF-spine.005"]), 1)
    _clear(arm)
    return out


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    from riglib import pick_armature
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    torso = arm.pose.bones.get("torso")
    if torso is None or "head_follow" not in torso.keys():
        print("NO_HEAD_FOLLOW_PROP：这条 rig 没有生成器的 head_follow 开关（不是 Tripo/Rigify 这条线）",
              file=sys.stderr)
        return 3
    doc = {"tool_rev": HEAD_FOLLOW_REV, "arm": arm.name, "prop": "torso[head_follow]",
           "before_value": float(torso["head_follow"])}
    before = measure(arm)
    doc["before"] = before
    doc["before_verdict"] = verdict(before["neck_deg"], before["torso_deg"], before["head_deg"])
    print(f"BEFORE head_follow={doc['before_value']:.2f} "
          f"颈30→头 {before['neck_deg']:.1f}° 躯干30→头 {before['torso_deg']:.1f}° "
          f"头30→头 {before['head_deg']:.1f}° ⇒ {doc['before_verdict']}")

    if o.get("set") is not None:
        val = float(o["set"])
        torso["head_follow"] = val
        _flush()
        after = measure(arm)
        doc.update(after_value=val, after=after,
                   after_verdict=verdict(after["neck_deg"], after["torso_deg"], after["head_deg"]))
        print(f"AFTER  head_follow={val:.2f} "
              f"颈30→头 {after['neck_deg']:.1f}° 躯干30→头 {after['torso_deg']:.1f}° "
              f"头30→头 {after['head_deg']:.1f}° ⇒ {doc['after_verdict']}")
        if doc["after_verdict"] != "OK":
            print("修完仍不合格，拒绝落盘", file=sys.stderr)
            return 3
    if o.get("out"):
        bpy.ops.wm.save_as_mainfile(filepath=o["out"])
        print(f"→ {o['out']}")
    if o.get("json"):
        print(f"json → {write_json(o['json'], doc, indent=1)}")
    if "strict" in o and doc.get("after_verdict", doc["before_verdict"]) != "OK":
        return 3
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
