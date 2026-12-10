# -*- coding: utf-8 -*-
"""chain_gate.py — 整链摊派口径的门禁读数（glb 交付口径）。

    blender -b chain_koharu_pin3.blend --python chain_gate.py -- \
        --totals 45,60,70 --joints 6 --influences 4 --limit 2.1 \
        --out reports/.../koharu_chain_gate.json

为什么（ADR §二十.50/.52）：闸门现行「单骨 ±70」在解剖上不存在；真人前屈由 5–7 节分摊。
这里把总角**均摊**到整条 DEF 脊柱链，在 glb（无约束）上量：
  p999 / ELS / abs p99.9 / max / 最大位移，并给出 vs limit 的判词。
只读：导出 glb 后量，不改 blend。

口径（§二十.52）：
  - `--influences 4`（默认）导出时 LIMIT TOTAL=4，对齐 glTF 规范下限与 UE Interchange；
    `all` 才带 5–9 骨（Blender 自见口径，引擎不认）。
  - `--parts` 同时出逐件读数，用于定位白牙/切缝落在哪件。
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
import mathutils

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import measure_metrics as mm  # noqa: E402
import pose_sweep as ps  # noqa: E402

SPINE = ["DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
         "DEF-spine.004", "DEF-spine.005", "DEF-spine.006"]


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"totals": "45,60,70", "joints": 6, "out": "chain_gate.json", "asset": "asset",
         "mode": "chain", "influences": "4", "limit": 2.1, "parts": False,
         "seams": False, "seam_mm": 2.0, "bones": ""}
    i = 0
    while i < len(argv):
        for k in ("--totals", "--out", "--asset", "--mode", "--influences"):
            if argv[i] == k:
                o[k[2:]] = argv[i + 1]; i += 2; break
        else:
            if argv[i] == "--joints":
                o["joints"] = int(argv[i + 1]); i += 2
            elif argv[i] == "--limit":
                o["limit"] = float(argv[i + 1]); i += 2
            elif argv[i] == "--bones":
                o["bones"] = argv[i + 1]; i += 2
            elif argv[i] == "--seams":
                o["seams"] = True; i += 1
            elif argv[i] == "--seam-mm":
                o["seam_mm"] = float(argv[i + 1]); i += 2
            elif argv[i] == "--parts":
                o["parts"] = True; i += 1
            else:
                i += 1
    return o


def pick_arm():
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a)) if arms else None


def meshes_of(arm, classes=("skin",)):
    return [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
            and ps.klass(m.name) in classes]


def apply_chain(arm, bones, deg_each):
    """绕骨的世界 X 轴各转 deg_each：R=Mpose·Mrest⁻¹ 再以 M⁻¹RM 落到 basis。

    与 ps._pose2 的区别是不 mute 单根——整链一起转，链上每节都自己动。
    """
    R = mathutils.Matrix.Rotation(np.radians(deg_each), 3, "X")
    for b in bones:
        pb = arm.pose.bones.get(b)
        if pb is None:
            continue
        m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (m.inverted() @ R @ m).to_quaternion()
    ps._flush()


def _rows(rest, edges, base, cur, part):
    l0s, l1s, disp = [], [], 0.0
    for n, e in edges.items():
        if not len(e):
            continue
        k = base[n] >= mm.MIN_EDGE
        if not k.any():
            continue
        l0s.append(base[n][k])
        l1s.append(np.linalg.norm(cur[n][e[k][:, 0]] - cur[n][e[k][:, 1]], axis=1))
        disp = max(disp, float(np.linalg.norm(cur[n] - rest[n], axis=1).max()))
    if not l0s:
        return None
    l0 = np.concatenate(l0s); l1 = np.concatenate(l1s)
    r = mm.report(l0, l1, min_edge=mm.MIN_EDGE)
    sp = int(((l1 / np.maximum(l0, 1e-9) > mm.SPIKE_RATIO)
              & (l1 - l0 > mm.SPIKE_ABS_MM * 1e-3)).sum())
    return {"part": part, "p999": round(float(r["p999"]), 3), "els": round(float(r["els"]), 4),
            "abs_p999_mm": round(float(r["abs_p999_mm"]), 1),
            "abs_max_mm": round(float(r["abs_max_mm"]), 1),
            "spike_rate": round(sp / max(len(l1), 1), 5),
            "max_disp_mm": round(disp * 1000, 1), "n": int(r["n"])}


def main():
    o = parse_argv()
    totals = [float(x) for x in o["totals"].split(",") if x.strip()]
    arm0 = pick_arm(); meshes0 = meshes_of(arm0, ("skin", "cloth", "hair"))
    bpy.ops.export_scene.gltf(
        filepath="/tmp/chain_gate_rest.glb", export_format="GLB",
        export_skins=True, export_all_influences=(o["influences"] == "all"),
        export_materials="NONE", use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath="/tmp/chain_gate_rest.glb")
    arm = pick_arm()
    meshes = meshes_of(arm, ("skin", "cloth", "hair"))
    has_extra = any(m.data.attributes.get("JOINTS_1") is not None for m in meshes)
    print("CHAIN glb %d 件｜%s｜skin+cloth+hair 顶点 %d"
          % (len(meshes), "含 JOINTS_1+（>4 骨）" if has_extra else "4 骨（只有 JOINTS_0）",
             sum(len(m.data.vertices) for m in meshes)))

    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}

    groups = {}
    for m in meshes:
        groups.setdefault(ps.klass(m.name), []).append(m.name)

    # 跨件贴合点（拆件切缝）：静止重合、权重不同 → 摆开就分缝，即「白牙」。
    # 逐件边集只有件内边，**永远看不见这条缝**（ADR §二十.54 的闸门盲区）。
    names_all = [m.name for m in meshes]
    seam_i0 = seam_i1 = None
    if o["seams"]:
        P = np.concatenate([rest[n] for n in names_all])
        owner = np.concatenate([np.full(len(rest[n]), k) for k, n in enumerate(names_all)])
        key = np.round(P * 10000).astype(np.int64)
        order = np.lexsort((key[:, 2], key[:, 1], key[:, 0]))
        ks, idx = key[order], order
        pr = np.where(np.all(ks[1:] == ks[:-1], axis=1))[0]
        a, b = idx[pr], idx[pr + 1]
        keep = owner[a] != owner[b]
        seam_i0, seam_i1 = a[keep], b[keep]
        print("CHAIN 切缝对 %d（跨件贴合点）" % len(seam_i0))

    def _seam(cur_all):
        if seam_i0 is None or not len(seam_i0):
            return {}
        d = np.linalg.norm(cur_all[seam_i0] - cur_all[seam_i1], axis=1) * 1000.0
        return {"seam_p99_mm": round(float(np.quantile(d, 0.99)), 2),
                "seam_max_mm": round(float(d.max()), 2),
                "seam_gt1": int((d > 1.0).sum()), "seam_n": int(len(d))}

    rows, part_rows = [], []
    for total in totals:
        for sgn in (+1, -1):
            if o["mode"] == "single":
                bones, each = ["DEF-spine.002"], total * sgn
            else:
                bones = ([b.strip() for b in o["bones"].split(",") if b.strip()]
                         if o["bones"] else SPINE[:o["joints"]])
                each = total * sgn / len(bones)
            ps._clear(arm)
            applied = [b for b in bones if b in arm.pose.bones]
            apply_chain(arm, applied, each)
            cur = {m.name: ps._co(m) for m in meshes}
            if o["parts"]:
                for m in meshes:
                    r = _rows({m.name: rest[m.name]}, {m.name: edges[m.name]},
                              {m.name: base[m.name]}, {m.name: cur[m.name]}, m.name)
                    if r:
                        r.update({"total_deg": total * sgn, "deg_each": round(each, 1),
                                  "class": ps.klass(m.name)})
                        part_rows.append(r)
            cls_rows = []
            for cls, names in groups.items():
                r = _rows({n: rest[n] for n in names}, {n: edges[n] for n in names},
                          {n: base[n] for n in names}, {n: cur[n] for n in names}, "*union*")
                if r:
                    r.update({"class": cls, "total_deg": total * sgn,
                              "joints": len(applied), "deg_each": round(each, 1)})
                    cls_rows.append(r)
            sm = _seam(np.concatenate([cur[n] for n in names_all]))
            bad = [r for r in cls_rows if r["p999"] > o["limit"]]
            seam_bad = bool(sm) and sm["seam_p99_mm"] > o["seam_mm"]
            parts_bad = [r["class"].upper() for r in bad] + (["SEAM"] if seam_bad else [])
            verdict = "FAIL " + "+".join(sorted(parts_bad)) if parts_bad else "PASS"
            for r in cls_rows:
                r.update(sm); r["verdict"] = verdict
                rows.append(r)
            w = max(cls_rows, key=lambda r: r["p999"]) if cls_rows else {"p999": 0, "els": 0,
                                                                        "abs_p999_mm": 0,
                                                                        "abs_max_mm": 0,
                                                                        "max_disp_mm": 0,
                                                                        "spike_rate": 0}
            print("CHAIN %-5s %5.1f° / %d 节，每节 %+.1f°  p999 %.2f（%s）ELS %.3f  abs %.1fmm  "
                  "max %.1fmm  disp %.1fmm  spike %.2f%%%s"
                  % (verdict, total * sgn, len(applied), each, w["p999"], w.get("class", "-"),
                     w["els"], w["abs_p999_mm"], w["abs_max_mm"], w["max_disp_mm"],
                     100 * w["spike_rate"],
                     ("  切缝 p99 %.1fmm max %.1fmm >1mm %d/%d"
                      % (sm["seam_p99_mm"], sm["seam_max_mm"], sm["seam_gt1"], sm["seam_n"])
                      if sm else "")))
            ps._clear(arm)

    if part_rows:
        worst = {}
        for r in part_rows:
            k = r["class"]
            if k not in worst or r["p999"] > worst[k]["p999"]:
                worst[k] = r
        for c, r in sorted(worst.items()):
            print("CHAIN part worst %-6s %-22s p999 %.2f  abs %.1fmm  @%+.0f°（每节 %+.1f°）"
                  % (c, r["part"], r["p999"], r["abs_p999_mm"], r["total_deg"], r["deg_each"]))

    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    data = {"asset": o["asset"], "mode": o["mode"], "joints": o["joints"],
            "influences": o["influences"], "rows": rows,
            "parts": part_rows, "limit": o["limit"]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("CHAIN -> %s" % out)


if __name__ == "__main__":
    main()
