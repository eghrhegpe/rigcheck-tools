"""action_probe.py — 看清动作到底有几个、各自改了什么

    blender -b x.blend --python action_probe.py

Blender 4.4+ 的动作是分 slot 的：`act.fcurves` 这个旧接口对 slotted action 可能返回空，
真正的曲线在 act.layers[].strips[].channelbags[] 里。这个脚本把两边都打出来，
避免「以为换了动作、其实没换」以及「以为动作是空的、其实有曲线」两种误判。
"""
import bpy

arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
print(f"ARMATURE {arm.name if arm else None}")
ad = arm.animation_data if arm else None
print(f"BOUND action={ad.action.name if ad and ad.action else None} "
      f"slot={getattr(ad, 'action_slot', None)}")

def _legacy_fcurves(act):
    """4.4+/5.x slotted action 上旧接口可能缺失或抛错；探针不能因此崩。"""
    try:
        return list(act.fcurves)
    except Exception:
        return []


for act in bpy.data.actions:
    legacy_fc = _legacy_fcurves(act)
    legacy = len(legacy_fc)
    slots = list(getattr(act, "slots", []) or [])
    bags = 0
    paths = []
    for layer in getattr(act, "layers", []) or []:
        for strip in layer.strips:
            for cb in getattr(strip, "channelbags", []) or []:
                bags += 1
                paths += [fc.data_path for fc in cb.fcurves]
    if not paths:
        paths = [fc.data_path for fc in legacy_fc]
    print(f"ACTION {act.name:<20} frames={act.frame_range[0]:.0f}..{act.frame_range[1]:.0f} "
          f"legacy_fcurves={legacy} slots={[s.identifier for s in slots]} channelbags={bags} "
          f"curves={len(paths)}")
    for p in sorted(set(paths))[:4]:
        print(f"    {p}")
