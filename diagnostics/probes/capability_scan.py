# -*- coding: utf-8 -*-
"""capability_scan.py — 按"能力画像"找同能力不同实现（函数级哈希抓不到的那批）

为什么需要：`script_audit` 的 DUP 只看函数体逐字相同，`samename_scan` 只看函数**同名**。
剩下 800 多个未登记脚本里，"干同一件事、但函数名和写法都不一样"这一类两个口径都抓不到。
本扫描不看名字、不看函数体，只看**这个脚本调了哪些能力**：

  1. `core.*` 的哪个函数（geom.seg_dist / rig.pick / weight.* …）
  2. 哪个 `bpy.ops.*` 算子、加了哪种 modifier
  3. 产出什么文件（.glb/.json/.png/.obj/.fbx）
  4. 有哪些读数量纲（像素 / mm / 度 / 权重）

画像 = 这些原子的集合。原子集合近乎相同、但函数体不同的脚本 = 同能力不同实现。
判据是 **Jaccard ≥ --min-j**（默认 0.82）且共享原子 ≥ --min-shared（默认 6），
只出簇与共同的原子，**不判"该合"**——是不是同一件事，要人看原子再去核。

    python3 capability_scan.py [--min-j 0.82] [--min-shared 6] [--top 12] [--json out]
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.verdict import emit_rc  # noqa: E402
from proc_io import write_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from registry import script_paths  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 每个脚本都会碰的原子：不参与"像不像"的判断，否则一切皆相似
TRIVIAL = {"out.json", "out.png", "arg.--json", "arg.--out", "bpy.ops.wm.save_as_mainfile"}

OPS = re.compile(r"bpy\.ops\.([a-z_]+)\.([a-z_0-9]+)")
MOD = re.compile(r"modifiers\.new\([^)]*?[\"']([A-Z_]+)[\"']")
CORE_FROM = re.compile(r"from\s+core\.([a-z_]+)\s+import\s+([^\n]+)")
CORE_ATTR = re.compile(r"core\.([a-z_]+)\.([a-z_0-9]+)\(")
EXT = re.compile(r"[\"'][^\"']*\.(glb|gltf|fbx|obj|json|png|blend|npz|csv)[\"']")
ARGS = re.compile(r"add_argument\(\s*[\"']--([a-z0-9-]+)")


# 共享层：core 之外还有这几个"人人可用、谁改都影响别人"的模块（批17 已把它们纳入快照）。
# 判"接没接共享层"必须把它们算上，否则 hair_arc/riglib 的使用者会被误判成裸脚本。
# body_metrics 于批20 变成 core.proportions 的薄包装后补进来：它的 import 方
# （anthropometry / ref_proportions / ruler_compare）实际已经在用共享层的数学了。
SHARED_MODS = {"core", "riglib", "rigcheck_util", "hair_arc", "shell_key", "registry",
               "slots", "paths", "assetrules", "verdict", "body_metrics"}


def atoms_of(path):
    try:
        src = io.open(path, encoding="utf-8", errors="replace").read()
        tree = ast.parse(src)
    except SyntaxError:
        return None
    # 注释必须先摘掉：`from core.eval import vert_array  # noqa: E402` 会把 "E402"
    # 当成导入的名字，画像里凭空多出一堆 core.*.E402 原子。
    src = re.sub(r"#[^\n]*", "", src)
    out = set()
    for m in CORE_FROM.finditer(src):
        mod, names = m.group(1), m.group(2)
        for nm in re.split(r"[,\s()]+", names):
            if nm.isidentifier() and nm not in ("as",) and not nm.isupper():
                out.add("core.%s.%s" % (mod, nm))
    for m in CORE_ATTR.finditer(src):
        out.add("core.%s.%s" % (m.group(1), m.group(2)))
    for m in OPS.finditer(src):
        out.add("op.%s.%s" % (m.group(1), m.group(2)))
    for m in MOD.finditer(src):
        out.add("mod.%s" % m.group(1))
    for m in EXT.finditer(src):
        out.add("out.%s" % m.group(1))
    for m in ARGS.finditer(src):
        out.add("arg.--%s" % m.group(1))
    # 量纲：只认出现在比较/格式化里的单位词
    for u, tag in ((r"\bmm\b", "unit.mm"), (r"\bpx\b", "unit.px"),
                   (r"degrees?\(", "unit.deg")):
        if re.search(u, src):
            out.add(tag)
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods.update(al.name.split(".")[0] for al in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])
    del tree
    return {a for a in out if a not in TRIVIAL}, mods


# 脚手架原子：任何"读一个 glb、改点东西、再存出去"的脚本都有，凭它们成簇说明的是
# 同一段管道，不是同一个能力。判"是不是同一件事"要先把这些剔掉看剩下的。
PLUMBING = re.compile(r"^(op\.(wm|import_scene|export_scene|object\.transform_apply|"
                      r"object\.mode_set|object\.select_all|object\.join|render\.render)\b|"
                      r"out\.|arg\.)")


def is_plumbing(atom):
    return bool(PLUMBING.match(atom))


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


# 能力族：一个脚本算"哪个能力"的，看它调的 core 模块优先，其次看文件名关键词。
# 用来回答"哪一片最碎"，而不是"哪两个能合"——后者是簇干的事。
FAMILY = [("skirt", ("core.skirt_bvh.", "skirt")), ("weight", ("core.weight.", "weight", "wprofile")),
          ("ik", ("core.ik.", "ik_")), ("pose_anim", ("core.pose.", "anim", "pose", "hinge")),
          ("hair", ("hair", "cap_", "spring")), ("uv", ("core.uv_island.", "uv_")),
          ("proportion", ("core.proportions.", "proportion", "anthropometr", "ruler")),
          ("topo", ("core.topo.", "topo", "densify", "subdivide")),
          ("mask_region", ("core.mask.", "hand_region", "mask")),
          ("rig_skin", ("core.rig.", "core.rigpick.", "rig_", "bind", "skin")),
          ("render_vrt", ("render", "shot", "vrt", "edge_diff", "sheet")),
          ("io_gate", ("unify", "gate", "ledger", "audit", "contract"))]


def family_of(rec):
    hay = " ".join(sorted(rec["atoms"])) + " " + rec["file"]
    for name, keys in FAMILY:
        if any(k in hay for k in keys):
            return name
    return "other"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-j", type=float, default=0.82)
    ap.add_argument("--min-shared", type=int, default=6)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--json", default=os.path.join(str(reports_root()), "capability.json"))
    a = ap.parse_args()

    files = []
    for p in script_paths(HERE):
        rel = os.path.relpath(str(p), HERE).replace(os.sep, "/")
        if rel.startswith("tests/") or os.path.basename(rel).startswith("test_"):
            continue          # 测试件的能力画像=被测件，会和被测件成簇，纯噪声
        got = atoms_of(str(p))
        if not got:
            continue
        at, mods = got
        if not at:
            continue
        files.append(dict(file=rel, mods=sorted(mods), loc=sum(1 for _ in io.open(p, encoding="utf-8",
                                                              errors="ignore")),
                          atoms=at))
    files.sort(key=lambda r: -r["loc"])

    # 贪心成簇：大件先当种子，口径是"像不像种子"，不做传递闭包——
    # 传递闭包会把一条链上首尾不相像的件并成一坨（批14 在 self_pairs 上吃过这个亏）。
    clusters, used = [], set()
    for i, f in enumerate(files):
        if i in used:
            continue
        grp = [i]
        for j in range(i + 1, len(files)):
            if j in used:
                continue
            g = files[j]
            sh = len(f["atoms"] & g["atoms"])
            if sh >= a.min_shared and jaccard(f["atoms"], g["atoms"]) >= a.min_j:
                grp.append(j)
        if len(grp) >= 2:
            for k in grp:
                used.add(k)
            shared = set.intersection(*(files[k]["atoms"] for k in grp))
            dom = {x for x in shared if not is_plumbing(x)}
            # 簇内两两最小 J：只报"像不像种子"会掩盖成员之间互不相像（种子贪心的老毛病）
            pair_min = min((jaccard(files[x]["atoms"], files[y]["atoms"])
                            for x in grp for y in grp if x < y), default=1.0)
            clusters.append(dict(
                members=[files[k]["file"] for k in grp],
                loc=sum(files[k]["loc"] for k in grp),
                shared=sorted(shared),
                domain=sorted(dom),
                pair_min=round(pair_min, 3),
                domain_share=round(len(dom) / float(max(1, len(shared))), 2),
                j=round(min(jaccard(files[grp[0]]["atoms"], files[k]["atoms"])
                            for k in grp[1:]), 3) if len(grp) > 1 else 1.0))
    clusters.sort(key=lambda c: (-len(c["members"]), -c["loc"]))

    fam = {}
    for r in files:
        # 共享层的**提供方**自己当然不 import 自己，不能算"裸脚本"
        r["provider"] = os.path.basename(r["file"])[:-3] in SHARED_MODS
        r["core_less"] = not r["provider"] and not (set(r["mods"]) & SHARED_MODS)
        f = fam.setdefault(family_of(r), dict(n=0, loc=0, sig=set(), files=[], cl=0, cl_loc=0))
        f["n"] += 1
        f["loc"] += r["loc"]
        f["sig"].add(frozenset(r["atoms"]))
        f["files"].append(r["file"])
        if r["core_less"]:
            f["cl"] += 1
            f["cl_loc"] += r["loc"]
    fam_rows = sorted((dict(name=k, n=v["n"], loc=v["loc"], sigs=len(v["sig"]),
                            coreless=v["cl"], coreless_loc=v["cl_loc"],
                            per_sig=round(v["n"] / float(max(1, len(v["sig"]))), 2))
                       for k, v in fam.items()), key=lambda r: -r["n"])
    sing = len(files) - len(used)
    n_cl = sum(1 for r in files if r["core_less"])
    n_pv = sum(1 for r in files if r["provider"])
    n_in = len(files) - n_cl - n_pv
    print("CAPABILITY files=%d atoms=%d clusters=%d singles=%d"
          % (len(files), len({x for f in files for x in f["atoms"]}), len(clusters), sing))
    for c in clusters[:a.top]:
        print("\n[%d 件 / %d 行 / j≥%.2f] %s" % (len(c["members"]), c["loc"], c["j"],
                                                " · ".join(c["members"][:6])
                                                + (" …" if len(c["members"]) > 6 else "")))
        print("   领域原子 %d/%d（domain_share %.2f）· 簇内两两最小 j %.2f"
              % (len(c["domain"]), len(c["shared"]), c["domain_share"], c["pair_min"]))
        print("   共同: " + ", ".join(c["shared"][:10]) + (" …" if len(c["shared"]) > 10 else ""))

    write_json(a.json, dict(files=len(files), coreless=n_cl, providers=n_pv, wired=n_in,
                            clusters=clusters, families=fam_rows, singles=sing,
                            min_j=a.min_j, min_shared=a.min_shared), indent=1)
    print("\nCORE files=%d 接共享层=%d (%.0f%%) 裸脚本=%d (%.0f%%) 共享层自身=%d"
          % (len(files), n_in, 100.0 * n_in / max(1, len(files)),
             n_cl, 100.0 * n_cl / max(1, len(files)), n_pv))
    print("\n— 能力族（n / sigs 不同签名数 / coreless 不接 core 的件数与行数 / per_sig=n/sigs）")
    for r in fam_rows:
        print("  %-12s n=%3d loc=%6d sigs=%3d per_sig=%.2f  coreless=%3d (%6d 行)"
              % (r["name"], r["n"], r["loc"], r["sigs"], r["per_sig"],
                 r["coreless"], r["coreless_loc"]))
    print("\nJSON %s" % a.json)
    return emit_rc(0, clusters=len(clusters), files=len(files), singles=sing)


if __name__ == "__main__":
    raise SystemExit(main())
