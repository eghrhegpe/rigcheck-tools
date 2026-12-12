# AI生成
"""pmx_skirt_probe.py — 读 MMD 模型的裙物理参数，作「别人的裙怎么配」的对照表

为什么存在（2026-12-11）：
  我们的裙是 VRM 弹簧骨（只有刚度/阻尼/重力，没有质量、没有关节限位、裙-腿碰撞被 SKIRT_COL=0 关掉）。
  MMD 的裙是刚体+关节（有质量、有胶囊体积、有角度限位、有碰撞组）。拿真实 PMX 里的参数分布做对照，
  能把「我们缺什么」从感觉变成清单。

口径：
  · 只认名字像裙的骨（カート / skirt / 裾 / 裙 / SK_），按 `前缀_序号` 归链；
  · 刚体参数取 pymeshio 读出的原值：shape_type 0=球 1=盒 2=胶囊；
  · 关节弹簧是 MMD 的 spring_constant_*，与 VRM 的 stiffness/drag 不是同一量纲，只做量级对照，
    不写换算式（易出错，宁可报原值）。

用法：
  python3 _rigcheck/pmx_skirt_probe.py <pmx 或目录> [--json out.json]
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

import pymeshio.pmx.reader as PMXR
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）

SK = re.compile(r"カート|skirt|裾|裙|SK_", re.I)
SHAPE = {0: "球", 1: "盒", 2: "胶囊"}
MM = 80.0   # 1 PMX unit ≈ 0.08 m（MMD 标准身高 ~20 单位），尺寸换算成毫米


def med(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else 0.0


def probe(path):
    with open(path, "rb") as fh:
        m = PMXR.read(fh)
    bones = m.bones
    name_of = [b.name for b in bones]
    sk_bones = [(i, n) for i, n in enumerate(name_of) if SK.search(n)]
    if not sk_bones:
        return None
    by_bone = {}
    for rb in m.rigidbodies:
        by_bone.setdefault(rb.bone_index, []).append(rb)
    chains = {}
    for i, n in sk_bones:
        parts = n.rsplit("_", 1)
        chains.setdefault(parts[0], []).append((n, i))
    bodies = [rb for i, _n in sk_bones for rb in by_bone.get(i, [])]
    if not bodies:
        return None
    rad = [rb.shape_size[0] * MM for rb in bodies]
    mass = [rb.param.mass for rb in bodies]
    ld = [rb.param.linear_damping for rb in bodies]
    ad = [rb.param.angular_damping for rb in bodies]
    rest = [rb.param.restitution for rb in bodies]
    fric = [rb.param.friction for rb in bodies]
    idx = {id(rb): k for k, rb in enumerate(m.rigidbodies)}
    sk_rb = set(idx[id(rb)] for rb in bodies)
    js = [j for j in m.joints if j.rigidbody_index_a in sk_rb and j.rigidbody_index_b in sk_rb]
    lim = [max(abs(x) for x in j.rotation_limit_min + j.rotation_limit_max) for j in js]
    spr = [j.spring_constant_rotation[0] for j in js]
    return {
        "file": os.path.basename(path)[:36],
        "model": (m.name or "")[:24],
        # `joints` 这个词在本 dict 里只留一个：这里曾是「全模型 joints 数」，
        # 71 行又写了「裙 joints 数」，后写覆盖先写 → 读数静默变成另一个量（R38-F17 同族，
        # 12-12 test_no_duplicate_dict_literal_keys_in_tools 抓到）。全模型改名为 all_joints。
        "bones": len(bones), "rigid": len(m.rigidbodies), "all_joints": len(m.joints),
        "sk_bones": len(sk_bones), "chains": len(chains),
        "segs_per_chain": sorted({len(v) for v in chains.values()}),
        "bodies": len(bodies),
        "shape": {SHAPE.get(rb.shape_type, rb.shape_type): sum(1 for b in bodies if b.shape_type == rb.shape_type)
                  for rb in bodies},
        "mode": {str(k): sum(1 for b in bodies if b.mode == k) for k in sorted({b.mode for b in bodies})},
        "radius_mm": [round(min(rad), 1), round(med(rad), 1), round(max(rad), 1)],
        "mass": [round(min(mass), 3), round(med(mass), 3), round(max(mass), 3)],
        "lin_damp": [round(min(ld), 2), round(med(ld), 2), round(max(ld), 2)],
        "ang_damp": [round(min(ad), 2), round(med(ad), 2), round(max(ad), 2)],
        "restitution": round(med(rest), 2), "friction": round(med(fric), 2),
        "joints": len(js),
        "limit_deg": [round(min(lim), 1), round(med(lim), 1), round(max(lim), 1)] if lim else None,
        "spring_rot": [round(min(spr), 2), round(med(spr), 2), round(max(spr), 2)] if spr else None,
    }


def main(argv):
    tgt = argv[0]
    paths = sorted(glob.glob(os.path.join(tgt, "**", "*.pmx"), recursive=True)) if os.path.isdir(tgt) else [tgt]
    rows, fail = [], []
    for p in paths:
        try:
            r = probe(p)
        except Exception as e:  # noqa: BLE001
            fail.append((os.path.basename(p)[:34], type(e).__name__ + ": " + str(e)[:40]))
            continue
        if r:
            rows.append(r)
    hdr = "%-34s %-10s %4s %4s %5s %5s %6s %-12s %-9s %-16s %-13s %-11s %-9s"
    print(hdr % ("file", "model", "skB", "chn", "segs", "bod", "joint", "shape", "mode", "radius(mm)", "mass", "lin_damp", "limit°"))
    for r in rows:
        print("%-34s %-10s %4d %4d %5s %5d %6d %-12s %-9s %-16s %-13s %-11s %-9s" % (
            r["file"], r["model"], r["sk_bones"], r["chains"], r["segs_per_chain"], r["bodies"], r["joints"],
            str(r["shape"]), str(r["mode"]), str(r["radius_mm"]), str(r["mass"]), str(r["lin_damp"]), str(r["limit_deg"])))
    for f, e in fail:
        print("PARSE_FAIL %-34s %s" % (f, e))
    if "--json" in argv:
        out = argv[argv.index("--json") + 1]
        write_json(out, {'rows': rows, 'fail': fail}, indent=1)
        print("PMX_JSON", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
