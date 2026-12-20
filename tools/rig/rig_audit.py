# -*- coding: utf-8 -*-
"""rig_audit.py — 骨架来源审计：判据是"可由 metarig 复现"，不是"名字像不像 Rigify"。

    2026-12-08 修正（重要）：`head`/`neck` **不是外来骨**，是 Rigify 生成的控制骨
    （parent MCH-ROT-head/neck，use_deform=False），从 stageA 的 metarig 重新 generate
    同样会得到它们。真正的问题是权重被写进了 `head` 这个非形变组 → 死组。

    blender -b x.blend -P _rigcheck/rig_audit.py -- --out audit_rig.json [--strict]

为什么有（2026-12-08，独角兽事故）：
  stageB 的 rig 里混进了 `head` / `neck` 两根非 Rigify 骨；`ORG-spine.006` 上一条
  COPY_TRANSFORMS 从 `head` 复制，于是"外来头骨"当方向盘，而头发 1,551 个顶点却写在
  `head` 这个 use_deform=False 的组里 —— 头转只带三分之一。三条判据：
    1. FOREIGN_BONE：骨名在 metarig 里找不到对应（去掉 ORG-/DEF-/MCH-/VIS-/WGT- 后仍无）
    2. DEAD_GROUP：网格权重组名对应的骨 use_deform=False，且不是控制骨
    3. GRAFT：DEF-* 的约束源指向 FOREIGN_BONE
  另加 NO_METARIG（找不到权威 metarig，直接无法判）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json, os, re, sys
from infrastructure.reports import reportlib
from core import assetrules

try:
    import bpy
except ModuleNotFoundError:      # 纯逻辑可单测
    bpy = None

CTRL_RE = re.compile(r"_(fk|ik|ik_swing|ik_pole|ik_target|tweak|parent|parent_widget|master|drv|roll|rock|spin|heel)")
STRIP_RE = re.compile(r"\.\d+$")
PREFIX = ("ORG-", "DEF-", "MCH-", "VIS-", "VIS_", "WGT-", "IK-", "FK-")
ALLOW = set()
BASE_OK = {"root", "torso", "hips", "chest", "pivot", "head", "neck", "spine_fk", "spine_fk.001",
           "spine_fk.002", "spine_fk.003", "MCH-torso.parent",
           "MCH-WGT-hips", "MCH-pivot", "MCH-ROT-neck", "MCH-ROT-head",
           "MCH-STR-neck", "tweak_spine", "tweak_spine.001", "tweak_spine.002",
           "tweak_spine.003", "tweak_spine.004", "tweak_spine.005"}

def find_metarig(arms):
    cand = [a for a in arms if "Metarig" in a.name]
    if cand: return cand[0]
    return max(arms, key=lambda a: len(a.data.bones)) if arms else None

def allowed(name, meta_names):
    if name in meta_names or name in BASE_OK: return True
    base = STRIP_RE.sub("", name)
    if base in meta_names: return True
    for p in PREFIX:
        if name.startswith(p): return True
    if CTRL_RE.search(name) or CTRL_RE.search(base): return True
    if re.match(r"^palm(\.\d\d)?\.(L|R)$", name): return True
    return False

def audit(rig, meta_names, meshes, allow=None):
    """allow: 由入口显式传入的登记骨（规则表），与 CLI ALLOW 合并。"""
    st = {"foreign": [], "dead_groups": [], "grafts": [], "unallowed_groups": []}
    for b in rig.data.bones:
        if not allowed(b.name, meta_names) and b.name not in (set(allow or ()) | ALLOW):
            st["foreign"].append(b.name)
    foreign = set(st["foreign"])
    for b in rig.data.bones:
        for c in rig.pose.bones[b.name].constraints:
            src = getattr(c, "subtarget", "") or ""
            if src and src in foreign:
                st["grafts"].append({"bone": b.name, "constraint": c.type, "from": src})
    deform = {b.name for b in rig.data.bones if b.use_deform}
    bone_names = {b.name for b in rig.data.bones}
    for ob in meshes:
        used = set()                                # 只有真的带权重的组才算数
        for v in ob.data.vertices:
            for g in v.groups:
                if g.weight > 1e-4: used.add(ob.vertex_groups[g.group].name)
        for n in used:
            if n in deform: continue
            if n in bone_names: st["dead_groups"].append({"mesh": ob.name, "group": n})
            elif not CTRL_RE.search(n) and n not in meta_names:
                st["dead_groups"].append({"mesh": ob.name, "group": n, "note": "no_bone"})
    return st

def verdict(st):
    if st["foreign"]: return "FAIL_FOREIGN_BONE"
    if st["grafts"]: return "FAIL_GRAFT"
    if st["dead_groups"]: return "FAIL_DEAD_GROUP"
    if st["unallowed_groups"]: return "FAIL_UNKNOWN_GROUP"
    return "OK"

def main(argv=None):
    argv = argv if argv is not None else sys.argv
    def kv(k, d=None):
        return argv[argv.index(k) + 1] if k in argv else d
    out = None
    if "--" in argv and "--out" in argv:
        out = argv[argv.index("--out") + 1]
    if "--allow" in argv:
        ALLOW.update(x.strip() for x in argv[argv.index("--allow") + 1].split(",") if x.strip())
    _rules = assetrules.load(kv("--rules") if "--rules" in argv else None)
    if _rules:
        ALLOW.update(_rules.get("allow_bones", []))
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    meta = find_metarig(arms)
    if meta is None:
        res = {"verdict": "FAIL_NO_METARIG", "arms": [a.name for a in arms]}
    else:
        rigs = [a for a in arms if a is not meta]
        rig = max(rigs, key=lambda a: len(a.data.bones)) if rigs else None
        if rig is None:
            res = {"verdict": "FAIL_NO_RIG", "metarig": meta.name}
        else:
            meshes = [o for o in bpy.data.objects if o.type == 'MESH' and not o.name.startswith("WGT-")]
            _errs = assetrules.validate(_rules, [b.name for b in rig.data.bones])
            if _errs:
                reportlib.emit("RIG_AUDIT", {"verdict": "FAIL_BAD_RULES", "errors": _errs}, out)
                return 2
            st = audit(rig, {b.name for b in meta.data.bones}, meshes)
            st.update(verdict=verdict(st), rig=rig.name, metarig=meta.name,
                      nbones=len(rig.data.bones), nmeta=len(meta.data.bones))
            res = st
    reportlib.emit("RIG_AUDIT", res, out, limit=1200)
    return 1 if res["verdict"].startswith("FAIL") else 0

if __name__ == "__main__":
    sys.exit(main())
