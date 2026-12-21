# -*- coding: utf-8 -*-
"""bind_pose_evidence_export.py — 把 G6 正式判词 / 影子观察 / 定位证据导出为 Viewer 证据 JSON。

  python3 bind/pose_evidence_export.py --asset-id congyu --label 丛雨 \
      --gate raw/g6_congyu_base.json --shadow raw/g6_congyu_shadow.json --out pose_evidence.json

三层严格隔离：
  formal             正式判词（只读 gate.g6，不改写）；
  shadow             影子观察（gate.shadow；observation_only=true，不参与判词/退出码）；
  localization       正式最坏部位定位（gate.g6.parts）；shadow_localization 单独列出影子定位。
若传入 shadow 后正式 g6 判词与 baseline 不一致，直接拒绝写出（ValueError/退出码 2）。
"""
import argparse
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.evidence_version import version_kind  # noqa: E402
from core.pose_targets import target_from_part_row  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from paths_hash import sha256_file  # noqa: E402

SCHEMA = "pose_evidence_v1"


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _localization_from_parts(g6, limit=8, mesh_scope=None):
    rows = []
    for p in (g6.get("parts") or []):
        if not isinstance(p, dict):
            continue
        row = {
            "part": p.get("part") or "", "class": p.get("class") or "cloth",
            "p999": p.get("p999"), "spike_rate": p.get("spike_rate"),
            "bone": p.get("worst_bone") or "", "deg": p.get("deg"),
            "deg_z": p.get("deg_z"),
        }
        if p.get("part") == "*union*" and p.get("part_worst"):
            row["part"] = p.get("part_worst")
        target, _why = target_from_part_row(p, mesh_scope)
        if target is not None:
            row["target"] = target
        rows.append(row)
    rows.sort(key=lambda r: (-(r.get("p999") or 0.0), str(r.get("part"))))
    return rows[:limit]


def _shadow_localization(shadow):
    rows = []
    for cls, w in ((shadow or {}).get("worst_shadow") or {}).items():
        if not isinstance(w, dict):
            continue
        rows.append({
            "part": w.get("part") or "", "class": cls, "p999": w.get("p999"),
            "max": w.get("max"), "bone": w.get("bone") or "",
            "x": w.get("x"), "z": w.get("z"),
        })
    rows.sort(key=lambda r: (-(r.get("p999") or 0.0), str(r.get("part"))))
    return rows


def build_evidence(asset_id, label, gate_doc, shadow_doc=None, asset_dir=None,
                   source_path=None, geo_hash=None, source_kind=None):
    base_g6 = (gate_doc or {}).get("g6") or {}
    sh_g6 = (shadow_doc or gate_doc or {}).get("g6") or {}
    base_v = base_g6.get("verdict")
    sh_verdict = sh_g6.get("verdict")
    if shadow_doc is not None and sh_verdict != base_v:
        raise ValueError("formal g6 verdict changed when shadow enabled: %r -> %r"
                         % (base_v, sh_verdict))
    sh = sh_g6.get("shadow") or {}
    enabled = bool(sh) and shadow_doc is not None
    formal = {
        "verdict": base_v or "UNKNOWN",
        "raw": base_g6.get("verdict_raw") or base_v or "UNKNOWN",
        "is_formal_authority": True,
        "worst": base_g6.get("worst") or {},
    }
    shadow = {
        "enabled": enabled,
        "observation_only": True,
        "mode": sh.get("mode") if enabled else None,
        "verdict_shadow": sh.get("verdict_shadow") if enabled else None,
        "new_class_fail": list(sh.get("new_class_fail") or []) if enabled else [],
        "delta_p999": (sh.get("delta_p999") or {}) if enabled else {},
        "extra_poses": sh.get("extra_poses", 0) if enabled else 0,
        "extra_cells": sh.get("extra_cells", 0) if enabled else 0,
        "poses_scanned": sh.get("poses_scanned") if enabled else None,
        "elapsed_s": sh.get("elapsed_s") if enabled else None,
        "impact": "observation_only_never_changes_formal_verdict_or_exit_code",
    }
    isolation = {
        "formal_equal_when_shadow_on": (sh_verdict == base_v) if shadow_doc is not None else None,
        "shadow_never_changes_formal_verdict": True,
        "layers": ["formal", "shadow", "localization", "shadow_localization"],
    }
    asset_meta = {"id": asset_id, "label": label}
    if asset_dir:
        asset_meta["dir"] = asset_dir
    if source_path or geo_hash:
        version = {}
        if source_path:
            version["source_file"] = os.path.basename(source_path)
            version["source_sha256"] = sha256_file(source_path)
            version["source_kind"] = source_kind or version_kind({"source_file": source_path})
        if geo_hash:
            version["geo_hash"] = geo_hash
        asset_meta["version"] = version
    mesh_scope = gate_doc.get("mesh_scope") if isinstance(gate_doc, dict) else None
    loc_rows = _localization_from_parts(base_g6, mesh_scope=mesh_scope)
    with_target = sum(1 for r in loc_rows if isinstance(r.get("target"), dict))
    doc = {
        "schema": SCHEMA, "tool_rev": 2,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "asset": asset_meta,
        "formal": formal, "shadow": shadow,
        "localization": loc_rows,
        "localization_target_coverage": {
            "rows": len(loc_rows), "with_target": with_target,
            "rate": (round(with_target / len(loc_rows), 4) if loc_rows else 0.0),
        },
        "shadow_localization": _shadow_localization(sh) if enabled else [],
        "isolation": isolation,
    }
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset-id", required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--gate", required=True, help="shadow 关闭的 G6 JSON")
    ap.add_argument("--shadow", default="", help="可选：shadow 开启的 G6 JSON")
    ap.add_argument("--asset-dir", default="", help="可选：资产库目录名（与 Viewer status.dir 对拍）")
    ap.add_argument("--source", default="", help="可选：实际扫描的 .blend，写入来源 sha256 绑定版本")
    ap.add_argument("--geo-hash", default="", help="可选：清单里的几何去重指纹")
    ap.add_argument("--source-kind", default="", choices=["", "blend", "glb"],
                    help="可选：来源文件类型（默认按 --source 后缀推断）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    gate_doc = _read(a.gate)
    shadow_doc = _read(a.shadow) if a.shadow else None
    try:
        doc = build_evidence(a.asset_id, a.label or a.asset_id, gate_doc, shadow_doc,
                             asset_dir=a.asset_dir or None,
                             source_path=a.source or None,
                             geo_hash=a.geo_hash or None,
                             source_kind=a.source_kind or None)
    except ValueError as e:
        print("POSE-EVIDENCE 拒绝导出：%s" % e)
        return 2
    write_json(a.out, doc)
    print("POSE-EVIDENCE %s formal=%s shadow=%s -> %s"
          % (a.asset_id, doc["formal"]["verdict"],
             doc["shadow"]["verdict_shadow"] if doc["shadow"]["enabled"] else "off", a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
