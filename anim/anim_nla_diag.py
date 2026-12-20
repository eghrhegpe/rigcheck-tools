"""anim_nla_diag.py — 诊断 NLA 驱动结构（afraid/angry 全零根因排查）

    blender -b <blend> --python _rigcheck/nla_diag.py -- --out <json>

dump 每个骨架的 animation_data：current action / slot、每条 NLA track 的 mute/strip/action/slot、
每个 action 的 fcurve 数 + 各 data_path 前缀（看 afraid 的旋转通道到底存不存在）。
"""
import json
import sys
from collections import Counter


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.dirname(_rcu_os.path.abspath(__file__))))
from rigcheck_util import parse_kv_argv as opts, repo_rel  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from proc_io import write_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源


def main():
    import bpy
    o = opts()
    out = o.get("out", str(reports_root() / "nla_diag.json"))

    rep = {"blend": repo_rel(bpy.data.filepath), "armatures": [], "actions": []}

    for arm in bpy.data.objects:
        if arm.type != "ARMATURE":
            continue
        ad = arm.animation_data
        entry = {
            "name": arm.name,
            "has_ad": ad is not None,
            "current_action": None,
            "action_slot": None,
            "nla_tracks": [],
        }
        if ad:
            if ad.action:
                entry["current_action"] = ad.action.name
            if getattr(ad, "action_slot", None):
                entry["action_slot"] = ad.action_slot.identifier
            for t in ad.nla_tracks:
                te = {"name": t.name, "mute": t.mute, "strips": []}
                for st in t.strips:
                    se = {
                        "action": st.action.name if st.action else None,
                        "slot": getattr(st, "action_slot", None) and st.action_slot.identifier,
                        "frame_start": st.frame_start,
                        "frame_end": st.frame_end,
                    }
                    te["strips"].append(se)
                entry["nla_tracks"].append(te)
        rep["armatures"].append(entry)

    for act in bpy.data.actions:
        # Blender 5.x: fcurve 在 layer->strip->channelbag 里，不再是 action.fcurves
        prefixes = Counter()
        total_fc = 0
        for layer in getattr(act, "layers", []):
            for strip in layer.strips:
                for cb in getattr(strip, "channelbags", []):
                    for fc in cb.fcurves:
                        total_fc += 1
                        dp = fc.data_path
                        if ".pose.bones[" in dp:
                            bone = dp.split('pose.bones["')[1].split('"]')[0]
                            ch = dp.split('"].')[-1]
                            prefixes[bone + "." + ch] += 1
        rep["actions"].append({
            "name": act.name,
            "n_fcurves": total_fc,
            "frame_range": list(act.frame_range),
            "slots": [getattr(s, "identifier", "?") for s in getattr(act, "slots", [])],
            "channels_top": prefixes.most_common(12),
        })

    write_json(out, rep, indent=1)
    print("NLA diag →", out)
    # 控制台摘要
    for a in rep["armatures"]:
        print(f"ARM {a['name']}: action={a['current_action']} slot={a['action_slot']}")
        for t in a["nla_tracks"]:
            for st in t["strips"]:
                print(f"  track[{t['name']}] mute={t['mute']} -> {st['action']} slot={st['slot']} f[{st['frame_start']:.0f}..{st['frame_end']:.0f}]")
    for act in rep["actions"]:
        print(f"ACT {act['name']}: fcurves={act['n_fcurves']} frames={act['frame_range']} slots={act['slots']}")


if __name__ == "__main__":
    main()
