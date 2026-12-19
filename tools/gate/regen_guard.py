# -*- coding: utf-8 -*-
"""重生成守门（ADR-009 §二十.66–.68）：Rigify 重生成会静默重置自定义属性。

社区与官方文档都确认这是既有行为：
- 官方手册：「overwrite…retaining all your modifiers and constraints and -- where possible --
  all the previously generated features」，并注明要「both the rig and the meta-rig visible」；
- Blender Artists：每次 generate/regenerate 自定义值都会重置，建议用脚本或给参数打关键帧。

本模块把「重生成前后该守恒的东西」做成三张表 + 一张计划：

  snapshot = {bones, props, constraints, nla, modifiers}
  diff(snap, cur) -> {"bones":…, "props":…, "constraints":…, "nla":…, "modifiers":…}
  plan(snap, cur) -> 可直接执行的复原计划（含「不能自动修」的阻断项）

纯字典运算，不依赖 bpy，便于单测；bpy 适配在文件末尾、按需导入。
"""
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

RIG_NOISE_PROPS = {"rig_id", "rig_ui"}   # 重生成必然变，不计入漂移


def _prop_key(bone, key):
    return f"bone:{bone}:{key}"


def _cons_key(bone, cname):
    return f"{bone}::{cname}"


def snapshot(bones, props, constraints, nla, modifiers):
    """把四类事实归一成可比较的字典。参数都是普通 Python 对象。"""
    return {
        "bones": sorted(bones),
        "props": {k: v for k, v in props.items()},
        "constraints": {k: {"influence": round(v["influence"], 4), "mute": bool(v["mute"])}
                        for k, v in constraints.items()},
        "nla": [{"track": r["track"], "action": r["action"], "start": float(r["start"]),
                 "mute": bool(r.get("mute", False))} for r in nla],
        "modifiers": dict(modifiers),
    }


def _diff_props(a, b):
    out = {}
    for k in set(a) | set(b):
        if k.split(":")[-1] in RIG_NOISE_PROPS:
            continue
        if a.get(k) != b.get(k):
            out[k] = (a.get(k), b.get(k))
    return out


def diff(old, cur):
    """三张表：骨名、属性、约束；外加 NLA 与 modifier 绑定。"""
    bones_missing = sorted(set(old["bones"]) - set(cur["bones"]))
    bones_extra = sorted(set(cur["bones"]) - set(old["bones"]))
    cons = {k: (old["constraints"].get(k), cur["constraints"].get(k))
            for k in set(old["constraints"]) | set(cur["constraints"])
            if old["constraints"].get(k) != cur["constraints"].get(k)}
    nla_changed = old["nla"] != cur["nla"]
    mods = {k: (old["modifiers"].get(k), cur["modifiers"].get(k))
            for k in set(old["modifiers"]) | set(cur["modifiers"])
            if old["modifiers"].get(k) != cur["modifiers"].get(k)}
    return {
        "bones": {"missing": bones_missing, "extra": bones_extra},
        "props": _diff_props(old["props"], cur["props"]),
        "constraints": cons,
        "nla": nla_changed,
        "modifiers": mods,
        "clean": not (bones_missing or bones_extra or _diff_props(old["props"], cur["props"])
                      or cons or nla_changed or mods),
    }


def plan(old, cur):
    """复原计划。骨名不一致不自动修（那是骨架换代，不是复原）。"""
    d = diff(old, cur)
    out = {"props_set": {}, "constraints_set": {}, "nla_rebuild": None,
           "modifier_rebind": {}, "blocked": []}
    if d["bones"]["missing"] or d["bones"]["extra"]:
        out["blocked"].append(
            f"骨名不一致：缺 {len(d['bones']['missing'])}、多 {len(d['bones']['extra'])}，"
            "这不是复原问题，禁止自动继续")
    for k, (want, _) in d["props"].items():
        out["props_set"][k] = want
    for k, (want, now) in d["constraints"].items():
        if want is None:
            out["blocked"].append(f"约束 {k} 在重生成后消失，需人工确认")
        else:
            out["constraints_set"][k] = want
    if d["nla"]:
        out["nla_rebuild"] = old["nla"]
    for mesh, (want, now) in d["modifiers"].items():
        if want != now:
            out["modifier_rebind"][mesh] = want
    return out


def gate(cur, old, activity=None, thresholds=None):
    """验收闸：三张表干净 + 活性探针通过。activity={"fk_delta_mm":…, "frame_values":[…]}. """
    th = {"fk_delta_mm": 20.0}
    if thresholds:
        th.update(thresholds)
    d = diff(old, cur)
    fails = []
    if not d["clean"]:
        bad = []
        if d["bones"]["missing"] or d["bones"]["extra"]:
            bad.append("bones")
        if d["props"]:
            bad.append("props")
        if d["constraints"]:
            bad.append("constraints")
        if d["nla"]:
            bad.append("nla")
        if d["modifiers"]:
            bad.append("modifiers")
        fails.append("diff 不干净：" + ",".join(bad))
    if activity is not None:
        if activity.get("fk_delta_mm", 0.0) < th["fk_delta_mm"]:
            fails.append(f"活性探针失败：FK 40° 位移变化 {activity.get('fk_delta_mm')}mm")
        vals = activity.get("frame_values") or []
        if len(set(vals)) <= 1:
            fails.append(f"帧位移恒定（{vals}），蒙皮可能被锁")
    return {"ok": not fails, "fails": fails, "diff": d}


# ---------------- bpy 适配 ----------------

def capture(rig, meshes):
    """从当前 .blend 抓快照（需要 bpy）。"""
    props = {}
    for pb in rig.pose.bones:
        for k in pb.keys():
            v = pb[k]
            if isinstance(v, (int, float)):
                props[_prop_key(pb.name, k)] = round(float(v), 4)
    cons = {}
    for pb in rig.pose.bones:
        for c in pb.constraints:
            cons[_cons_key(pb.name, c.name)] = {"influence": c.influence, "mute": c.mute}
    nla = [{"track": t.name, "action": s.action.name, "start": s.frame_start, "mute": t.mute}
           for t in (rig.animation_data.nla_tracks if rig.animation_data else []) for s in t.strips]
    mods = {m.name: (m.object.name if m.object else None) for mesh in meshes for m in mesh.modifiers
            if m.type == 'ARMATURE'}
    return snapshot([b.name for b in rig.data.bones], props, cons, nla, mods)


def apply(rig, meshes, p):
    """执行 plan（需要 bpy）。返回实际写入计数。"""
    n = {"props": 0, "constraints": 0, "nla": 0, "modifier": 0}
    for key, val in p["props_set"].items():
        _, bone, prop = key.split(":", 2)
        pb = rig.pose.bones.get(bone)
        if pb is not None:
            pb[prop] = val
            n["props"] += 1
    for key, val in p["constraints_set"].items():
        bone, cname = key.split("::", 1)
        pb = rig.pose.bones.get(bone)
        c = next((x for x in pb.constraints if x.name == cname), None) if pb else None
        if c is not None:
            c.influence = val["influence"]
            c.mute = val["mute"]
            n["constraints"] += 1
    if p["nla_rebuild"] is not None:
        ad = rig.animation_data or rig.animation_data_create()
        for t in list(ad.nla_tracks):
            ad.nla_tracks.remove(t)
        import bpy
        for rec in p["nla_rebuild"]:
            act = bpy.data.actions.get(rec["action"])
            if act is None:
                continue
            t = ad.nla_tracks.new()
            t.name = rec["track"]
            t.mute = rec["mute"]
            s = t.strips.new(act.name, int(rec["start"]), act)
            try:
                s.action_slot = act.slots[0]
            except Exception as e:   # 槽位 API 随 Blender 版本变，失败要报出来而不是吞掉
                print(f"regen_guard: action_slot 绑定失败 {rec['action']}: {e}")
            n["nla"] += 1
    for mesh_name, arm in p["modifier_rebind"].items():
        import bpy
        mesh = bpy.data.objects.get(mesh_name)
        target = bpy.data.objects.get(arm) if arm else None
        if mesh is not None:
            for m in mesh.modifiers:
                if m.type == 'ARMATURE':
                    m.object = target
                    n["modifier"] += 1
    return n
