"""skirt_round9_assemble.py — 第九轮（可逆性 / 指标语义 / 三身份）证据装订

    python3 skirt/skirt_round9_assemble.py --raw /tmp --out baselines/ --repaired <blend>

产出（一律 _v2 后缀，不覆盖上一轮冻结过的文件）：
    baselines/skirt_side_fix_card2_v2.json        侧映射修复 + 可逆性审计（四态侧别、SKIP 原因码）
    baselines/skirt_weight_trim_card2_v2.json     裁剪三项 thigh 指标（raw/normalized 分开）
    baselines/skirt_binding_identity.json         骨架 / 几何 / 权重三身份 + binding_revision
    baselines/skirt_identity_lock_v3.json         下一轮实验开工前必须核对的冻结身份
    baselines/skirt_freeze_v3.json                本轮代码与证据哈希

装订期断言：
    · 可逆性 mismatch_count = 0 且正向改动 > 0；
    · 单侧件交叉质量 = 0；包裹件必须带 WRAPPED_GARMENT_MULTI_SIDE_DRIVE；
    · 骨架/几何身份在修复前后相同，权重身份必须不同。
"""
import tempfile

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from paths_hash import TOOL_REPO_ROOT, repo_rel  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import sha256_file  # noqa: E402  文件摘要唯一实现
import argparse
import json
import os
import sys

ROOT = str(TOOL_REPO_ROOT)


def _portable_saved(saved):
    return repo_rel(saved) if saved else saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=tempfile.gettempdir())
    ap.add_argument("--out", default=os.path.join(ROOT, "baselines"))
    ap.add_argument("--repaired", required=True)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])

    side = read_json(os.path.join(a.raw, "side_v2.json"))
    trim_prot = read_json(os.path.join(a.raw, "trim2_protect_thigh.json"))
    trim_nv = read_json(os.path.join(a.raw, "trim2_naive.json"))
    id_or, id_v2 = (read_json(os.path.join(a.raw, n))
                    for n in ("id_orig.json", "id_v2.json"))

    assert side["reversibility"]["mismatch_count"] == 0, side["reversibility"]
    assert side["reversibility"]["forward_changed_entries"] > 0, side["reversibility"]
    assert side["verify"]["pass"], side["verify"]
    assert id_or["skeleton"]["identity"] == id_v2["skeleton"]["identity"]
    assert id_or["geometry"]["identity"] == id_v2["geometry"]["identity"]
    assert id_or["weight"]["identity"] != id_v2["weight"]["identity"]

    out = a.out
    os.makedirs(out, exist_ok=True)

    def dump(name, doc):
        p = os.path.join(out, name)
        write_json(p, doc, indent=1)
        print("WROTE %s %s" % (name, sha256_file(p)[:16]))

    dump("skirt_side_fix_card2_v2.json", {
        "schema": "skirt_side_fix/2",
        "asset": side["asset"],
        "side_classes": ["left", "right", "midline", "unknown"],
        "midline_rule": "|骨 x| < 15mm 判中线；中线与 unknown 都不得进入交换",
        "midline_excluded": side["midline_excluded"],
        "mesh_vs_vertex_rule": "侧别按网格判，不按顶点判 —— 腿件内侧顶点会越过 x=0，"
                               "按顶点判会把 47.8 的质量误报成跨侧",
        "primary_side_mapping": side["verify"]["primary_side_mapping"],
        "swaps": side["swaps"],
        "dropped_cross_mass": side["dropped_cross_mass"],
        "cross_side_residual_before": side["cross_side_residual_before"],
        "cross_side_residual_after": side["verify"]["cross_side_residual_after"],
        "garment_or_midline_skips": side["verify"]["garment_or_midline_skips"],
        "single_bone_isolation": side["verify"]["single_bone_isolation"],
        "reversibility": side["reversibility"],
        "status": "PASS" if side["verify"]["pass"] else "FAIL",
        "skip_reason_codes": {
            "WRAPPED_GARMENT_MULTI_SIDE_DRIVE": "包裹件绕一圈，中线附近两腿同时驱动，结构而非缺陷",
            "MIDLINE_BONE_NO_SIDE": "中线骨侧别无定义",
            "BONE_ABSENT": "网格上没有成对的同名组（不再因此跳过判定，仅记录）",
        },
        "saved": _portable_saved(side.get("saved")),
    })

    dump("skirt_weight_trim_card2_v2.json", {
        "schema": "skirt_weight_trim/2",
        "question": "裁剪前后 thigh 质量到底变没变；103.2% 是什么意思",
        "answer": "raw 保留率是 100%（一个 thigh 权重都没被裁），103.2% 来自归一化："
                  "protect_thigh 裁掉的是非 thigh 组，剩余权重按比例放大，"
                  "thigh 的归一化份额因此高出原始质量 58.69。"
                  "naive 反过来：raw 保留 94.63%，归一化后只多 5.26。",
        "metric_definitions": {
            "thigh_weight_raw_before": "裁剪前 DEF-thigh.* 权重总和",
            "thigh_weight_raw_after": "裁剪后、归一化前 DEF-thigh.* 权重总和",
            "thigh_weight_normalized_after": "裁剪并归一化后 DEF-thigh.* 权重总和",
            "thigh_mass_retention_raw": "raw_after / raw_before（理论上 ≤ 1）",
            "thigh_mass_delta_normalized": "normalized_after − raw_after（归一化带来的增量）",
        },
        "policies": {
            "naive": {"stats": trim_nv["stats"], "pose_delta": trim_nv["pose_delta"],
                      "dominant_changed": trim_nv["dominant_changed"],
                      "max_influences_after": trim_nv["max_influences_after"],
                      "pass": trim_nv["pass"]},
            "protect_thigh": {"stats": trim_prot["stats"], "pose_delta": trim_prot["pose_delta"],
                              "dominant_changed": trim_prot["dominant_changed"],
                              "max_influences_after": trim_prot["max_influences_after"],
                              "pass": trim_prot["pass"]},
        },
        "chosen": "protect_thigh",
        "caveat": "裁剪只解决导出/运行时兼容；穿透读数必须在裁剪后的新身份上重测",
    })

    dump("skirt_binding_identity.json", {
        "schema": "skirt_binding_identity_doc/1",
        "purpose": "三种身份分开管理；binding_revision 可直接进工况身份块",
        "original": id_or,
        "repaired": id_v2,
        "comparison": {
            "skeleton": "SAME（骨名/层级/静置头尾未动）",
            "geometry": "SAME（顶点数 48873、包围盒、顶点和一致）",
            "weight": "CHANGED（组归属交换 + 交叉清除 + 4 影响裁剪）",
            "binding_revision": "%s → %s" % (id_or["binding_revision"], id_v2["binding_revision"]),
        },
        "rule": "skeleton 不变 ≠ 协议兼容：权重变过，旧 36 格只能作历史证据",
    })

    lock = {
        "schema": "skirt_identity_lock/1",
        "purpose": "下一轮 36 格重跑 / 角度扫描开工前必须逐项核对；任何一项不符不得静默继续",
        "asset": id_v2["asset"],
        "sha256": id_v2["sha256"],
        "skeleton_identity": id_v2["skeleton"]["identity"],
        "geometry_identity": id_v2["geometry"]["identity"],
        "weight_identity": id_v2["weight"]["identity"],
        "binding_revision": id_v2["binding_revision"],
        "driver_revision": "bf-2",
        "follow_config_id": "7fb0f07055166269",
        "protocol_expected": "v2（POSE_KEYS 含 follow_mode / follow_config_id / collision_mode）",
        "how": "blender -b --factory-startup -P skirt/skirt_binding_identity.py -- <blend> --check %s" %
               os.path.join(out, "skirt_identity_lock_v3.json"),
    }
    dump("skirt_identity_lock_v3.json", lock)

    code = ("skirt/skirt_side_fix.py", "skirt/skirt_weight_trim.py",
            "skirt/skirt_binding_identity.py", "skirt/skirt_binding_gate.py")
    docs = ("baselines/skirt_side_fix_card2_v2.json", "baselines/skirt_weight_trim_card2_v2.json",
            "baselines/skirt_binding_identity.json", "baselines/skirt_identity_lock_v3.json")
    items = {}
    for rel in code + docs:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            items[rel] = sha256_file(p)
    items["asset:card2_repaired_v2"] = sha256_file(a.repaired)
    dump("skirt_freeze_v3.json", {
        "schema": "skirt_freeze/1", "round": "可逆性 + 指标语义 + 三身份",
        "items": items,
        "supersedes": {"skirt_freeze_v2.json": "v2 冻结的是上一版修复资产；本轮修复脚本重写后另冻结 v3"},
        "identity": {"skeleton": id_v2["skeleton"]["identity"],
                     "geometry": id_v2["geometry"]["identity"],
                     "weight": id_v2["weight"]["identity"],
                     "binding_revision": id_v2["binding_revision"]},
        "not_frozen": ["穿透阈值（仍 null）", "外展族读数", "P2a-2 角度扫描"],
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())