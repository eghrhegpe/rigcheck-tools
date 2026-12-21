# -*- coding: utf-8 -*-
"""bind_pose_asset_inventory.py — 真实资产库的姿态扫描准入、去重与 split 清单。

用法（Blender 侧）：
  blender -b --python bind/bind_pose_asset_inventory.py -- \
      --paths-file assets.txt --out manifest.json [--sweep-bones DEF-upper_arm.L,DEF-thigh.L] \
      [--grid=-60,60,30] [--max-assets 16]

输入 `--paths-file` 每行 `asset_id|label|/abs/path.blend`（也接受纯路径，自动生成 id）。
输出每条资产：主骨架/绑定网格（core.bind_scope）、DEF 命中、顶点/边数、几何哈希、准入理由、
可选粗扫 worst；重复几何只保留第一条并记 duplicate_of；准入资产稳定分 train/dev/blind。
不修改任何 .blend；只读打开。
"""
import os, sys, json, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from paths_hash import bytes_digest
try:
    import bpy
except ModuleNotFoundError:  # 纯逻辑单测可 import
    bpy = None
from core import pose_sweep as ps
from core import bind_scope as bs
from core import rig_profile as rp

MIN_VERTICES = 1000
MIN_EDGES = 1000
MIN_DEF_MATCH = 1


def qualify_asset(rec):
    """单条资产准入判断（纯逻辑）：返回 (ok, reasons)。"""
    reasons = []
    if not rec.get("arm"):
        reasons.append("no_primary_armature")
    if int(rec.get("meshes") or 0) <= 0:
        reasons.append("no_bound_mesh")
    if int(rec.get("def_match") or 0) < MIN_DEF_MATCH:
        reasons.append("no_def_weight_match")
    if int(rec.get("vertices") or 0) < MIN_VERTICES:
        reasons.append("too_few_vertices")
    if int(rec.get("edges") or 0) < MIN_EDGES:
        reasons.append("too_few_edges")
    if rec.get("mods_ok") is False:
        reasons.append("no_armature_modifier")
    return (not reasons), reasons


def dedupe_manifest(rows):
    """按 geo_hash 去重，保留第一条；返回 (kept, duplicates)。"""
    kept, dups, seen = [], [], {}
    for r in rows:
        h = r.get("geo_hash") or ""
        if h and h in seen:
            d = dict(r)
            d["duplicate_of"] = seen[h]
            dups.append(d)
            continue
        if h:
            seen[h] = r.get("asset_id")
        kept.append(r)
    return kept, dups


def assign_splits(rows):
    """按 asset_id 排序后轮转分 train/dev/blind：确定性且数量均衡。"""
    order = {r["asset_id"]: i for i, r in enumerate(sorted(rows, key=lambda x: x["asset_id"]))}
    for r in rows:
        r["split"] = ("train", "dev", "blind")[order[r["asset_id"]] % 3]


def _parse_paths(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split("|")
        if len(parts) >= 3:
            aid, label, fp = parts[0].strip(), parts[1].strip(), "|".join(parts[2:]).strip()
        else:
            fp = ln
            aid = os.path.splitext(os.path.basename(fp))[0]
            label = aid
        rows.append((aid, label, fp))
    return rows


def _inspect_one(aid, label, fp, sweep_bones, xs, zs):
    rec = {"asset_id": aid, "label": label, "path": fp}
    if not os.path.exists(fp):
        rec.update({"eligible": False, "reasons": ["missing_file"]})
        return rec
    try:
        bpy.ops.wm.open_mainfile(filepath=fp)
    except Exception as e:
        rec.update({"eligible": False, "reasons": ["open_error:" + str(e)]})
        return rec
    arm, meshes = ps.select_arm_meshes(bpy.data.objects)
    mesh_recs = []
    all_vg = set()
    vcount = ecount = 0
    mods_ok = True
    h_parts = []
    for m in sorted(meshes, key=lambda x: x.name):
        mv, me = len(m.data.vertices), len(m.data.edges)
        vcount += mv
        ecount += me
        all_vg.update(vg.name for vg in m.vertex_groups)
        tgt = bs.armature_target(m)
        if tgt is not arm:
            mods_ok = False
        mesh_recs.append({"name": m.name, "v": mv, "e": me,
                          "class": ps.klass(m.name),
                          "mods": [md.type for md in m.modifiers]})
        h_parts.append(m.name.encode("utf-8"))
        h_parts.append(str(mv).encode())
        coords = sorted((round(v.co.x, 3), round(v.co.y, 3), round(v.co.z, 3))
                        for v in m.data.vertices[:4000])
        h_parts.append(repr(coords).encode("utf-8"))
    bones = [b.name for b in arm.data.bones] if arm is not None else []
    defb = [b for b in bones if b.startswith("DEF-")]
    rec.update({
        "arm": getattr(arm, "name", None),
        "bones": len(bones),
        "def_bones": len(defb),
        "def_match": len([b for b in defb if b in all_vg]),
        "vg_match_total": len([b for b in bones if b in all_vg]),
        "meshes": len(mesh_recs),
        "vertices": vcount,
        "edges": ecount,
        "mods_ok": bool(mesh_recs) and mods_ok,
        "geo_hash": bytes_digest(b"".join(h_parts), "sha1", short=16),
        "mesh_parts": mesh_recs[:12],
    })
    ok, reasons = qualify_asset(rec)
    rec["eligible"] = ok
    rec["reasons"] = reasons
    if ok and sweep_bones:
        limits = {"skin": rp.ACCEPT_STRETCH_SKIN, "hair": rp.ACCEPT_STRETCH_HAIR,
                  "cloth": rp.ACCEPT_STRETCH_CLOTH}
        have = [b for b in sweep_bones if b in set(bones)]
        if have:
            stats = {}
            rows = ps.sweep(arm, meshes, have, xs, zs, refine=0,
                            limits=limits, stats=stats)
            worst, verdict = ps.verdict(rows, limits)
            rec["sweep"] = {"bones": have, "stats": stats, "verdict": verdict,
                            "worst_p999": {c: (worst[c]["p999"] if worst.get(c) else None)
                                           for c in ("skin", "hair", "cloth")},
                            "worst_ratio": {c: (worst[c]["ratio"] if worst.get(c) else None)
                                            for c in ("skin", "hair", "cloth")}}
        else:
            rec["sweep"] = {"bones": [], "skipped": "none_of_requested_bones"}
    return rec


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = ps.parse_kv_argv(["--"] + argv)
    paths_file = o.get("paths-file") or ""
    out = o.get("out") or ""
    if not paths_file or not out:
        print("用法: --paths-file FILE --out JSON [--sweep-bones b1,b2] [--grid=-60,60,30]")
        return 2
    bones = [b.strip() for b in str(o.get("sweep-bones", "")).split(",") if b.strip()]
    xs = ps.parse_range(o.get("grid", "-60,60,30"), (-60, 60, 30))
    zs = xs
    max_assets = int(o.get("max-assets", 0) or 0)
    rows = []
    for aid, label, fp in _parse_paths(paths_file):
        rows.append(_inspect_one(aid, label, fp, bones, xs, zs))
    elig = [r for r in rows if r.get("eligible")]
    kept, dups = dedupe_manifest(elig)
    if max_assets > 0:
        kept = kept[:max_assets]
    assign_splits(kept)
    doc = {
        "tool": "bind_pose_asset_inventory", "tool_rev": 1,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "criteria": {"min_vertices": MIN_VERTICES, "min_edges": MIN_EDGES,
                     "min_def_match": MIN_DEF_MATCH},
        "counts": {"scanned": len(rows), "eligible": len(elig),
                   "accepted": len(kept), "duplicates": len(dups),
                   "rejected": len(rows) - len(elig)},
        "assets": kept, "duplicates": dups,
        "rejected": [r for r in rows if not r.get("eligible")],
    }
    from rigcheck_util import write_json
    write_json(out, doc)
    print("INVENTORY scanned=%d eligible=%d accepted=%d dups=%d rejected=%d -> %s"
          % (len(rows), len(elig), len(kept), len(dups), len(rows) - len(elig), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
