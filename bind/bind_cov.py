# -*- coding: utf-8 -*-
"""bind_cov.py — 绑定覆盖体检（任意 blend）：每骨 wsum/wmax + 未加权率 + BIND_RISK 判词

    blender -b <blend> --python-exit-code 1 -P _rigcheck/bind/bind_cov.py -- [--json out.json]

白模阶段的绑定风险闸就调这里，避免每处各写一份"未加权率"统计。
2026-12-19（锐评整改 P1）：
  - 骨架由「绑定网格的 Armature modifier 实际指向」决定，不再拿最大骨架 × 最大网格各选各的；
  - 多件资产逐件体检，任一件 BIND_RISK → 总判词 BIND_RISK；
  - 有明确退出码：PASS → 0；BIND_RISK / 无绑定网格 → 1。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
try:
    import bpy
except ModuleNotFoundError:      # 纯逻辑可单测
    bpy = None

import bindlab  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402
from proc_io import write_json  # noqa: E402

SUMMARY_KEYS = ("verts", "unweighted_pct", "thin_bones", "weak_bones")


def bound_pairs(objs):
    """[(mesh, armature)]：只认 Armature modifier 真正指向的骨架。"""
    out = []
    for o in objs:
        if getattr(o, "type", None) != "MESH":
            continue
        arm = None
        for m in (getattr(o, "modifiers", None) or ()):
            if getattr(m, "type", None) == "ARMATURE" and getattr(m, "object", None) is not None:
                arm = m.object
                break
        if arm is not None:
            out.append((o, arm))
    return out


def unbound_meshes(objs):
    """没有任何 Armature modifier 指向骨架的网格（忽略 WGT-/VIS- 辅助件）。"""
    bound = {id(m) for m, _ in bound_pairs(objs)}
    out = []
    for o in objs:
        if getattr(o, "type", None) != "MESH" or id(o) in bound:
            continue
        nm = getattr(o, "name", "") or ""
        if nm.startswith(("WGT-", "VIS-", "SECTION_CUT", "SECTION_HOT", "SECTION_VIEW")):
            continue
        out.append(nm)
    return sorted(out)


def other_arm_meshes(objs, primary):
    """绑定到非主骨架的网格：按骨架名分组（主骨架体检不能静默漏掉它们）。"""
    out = {}
    for mesh, arm in bound_pairs(objs):
        if arm is primary:
            continue
        key = getattr(arm, "name", None) or str(id(arm))
        out.setdefault(key, []).append(mesh.name)
    return {k: sorted(v) for k, v in sorted(out.items())}


def pick_targets(objs):
    """(主骨架, 绑定到它的全部网格)。主骨架 = 绑定在其上的网格顶点总数最多者（不是骨数最多者）。"""
    groups = {}
    for mesh, arm in bound_pairs(objs):
        key = getattr(arm, "name", None) or id(arm)
        g = groups.setdefault(key, [arm, []])
        g[1].append(mesh)
    if not groups:
        return None, []
    arm, ms = max(groups.values(), key=lambda t: sum(len(m.data.vertices) for m in t[1]))
    return arm, sorted(ms, key=lambda m: getattr(m, "name", ""))


def cover(arm, meshes):
    """逐件覆盖体检 + 汇总：任一件 BIND_RISK → 总判词 BIND_RISK（hits 带件名前缀）。"""
    parts = []
    for mesh in meshes:
        cov = bindlab.bone_coverage(mesh, arm)
        parts.append({"part": mesh.name, "gate": bindlab.gate(cov),
                      "verts": cov["verts"], "unweighted_pct": cov["unweighted_pct"],
                      "thin_bones": cov["thin_bones"], "weak_bones": cov["weak_bones"],
                      "per_bone": cov["per_bone"]})
    hits = []
    for p in parts:
        if p["gate"].get("verdict") != "PASS":
            hits.extend("%s: %s" % (p["part"], h) for h in p["gate"].get("hits", []))
    # 汇总最差件必须从违规件里选：否则「A 件 thin_bones 触发 BIND_RISK、B 件未加权率略高但 PASS」
    # 时，顶层字段/worst_part 会指向 PASS 件，和 gate 判词自相矛盾。
    failing = [p for p in parts if p["gate"].get("verdict") != "PASS"]
    pool = failing or parts
    worst = max(pool, key=lambda p: (p["unweighted_pct"], len(p["thin_bones"]),
                                     len(p["weak_bones"])), default=None)
    return {"gate": {"verdict": "BIND_RISK" if hits else "PASS", "hits": hits},
            "verts": sum(p["verts"] for p in parts),
            "unweighted_pct": worst["unweighted_pct"] if worst else 0.0,
            "thin_bones": worst["thin_bones"] if worst else [],
            "weak_bones": worst["weak_bones"] if worst else [],
            "worst_part": worst["part"] if worst else None,
            "parts": parts}


def main():
    o = parse_kv_argv()
    fname = (bpy.data.filepath or "").split("/")[-1]
    objs = list(bpy.data.objects)
    arm, meshes = pick_targets(objs)
    unbound = unbound_meshes(objs)
    if arm is None:
        out = dict(file=fname, arm=None,
                   gate={"verdict": "BIND_RISK", "hits": ["无绑定网格（Armature modifier 缺失）"]},
                   verts=0, unweighted_pct=0.0, thin_bones=[], weak_bones=[],
                   per_bone={}, worst_part=None, parts=[],
                   unbound_meshes=unbound, other_armatures={})
    else:
        res = cover(arm, meshes)
        other = other_arm_meshes(objs, arm)
        extra = []
        if unbound:
            extra.append("未绑定网格（无 Armature modifier）：" + ", ".join(unbound))
        if other:
            extra.append("其他骨架未体检：" + "; ".join(
                "%s(%s)" % (k, ",".join(v)) for k, v in other.items()))
        if extra:
            res["gate"]["hits"] = list(res["gate"].get("hits", [])) + extra
            res["gate"]["verdict"] = "BIND_RISK"
        worst = next((p for p in res["parts"] if p["part"] == res["worst_part"]), {})
        out = dict(file=fname, arm=arm.name,
                   gate=res["gate"], verts=res["verts"], unweighted_pct=res["unweighted_pct"],
                   thin_bones=res["thin_bones"], weak_bones=res["weak_bones"],
                   per_bone=worst.get("per_bone", {}), worst_part=res["worst_part"],
                   parts=[{k: v for k, v in p.items() if k != "per_bone"} for p in res["parts"]],
                   unbound_meshes=unbound, other_armatures=other)
    if o.get("json"):
        write_json(o["json"], out, indent=1)
    print("BINDCOV " + json.dumps(
        {k: out[k] for k in ("file", "arm", "gate", "verts", "unweighted_pct",
                             "thin_bones", "weak_bones", "worst_part")}
        | {"parts": len(out["parts"])}, ensure_ascii=False))
    return 0 if out["gate"]["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
