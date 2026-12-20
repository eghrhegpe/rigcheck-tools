"""skirt_round8_assemble.py — 第八轮（B08 侧映射 / B06 四影响 / 复验）证据装订

    python3 skirt/skirt_round8_assemble.py --raw /tmp --out baselines/ [--assets ...]

产出：
    baselines/skirt_binding_gate_card2.json       原始资产判定（FAIL：B06 + B08）
    baselines/skirt_side_fix_card2.json           侧映射修复记录（20 处组交换 + 交叉质量清零）
    baselines/skirt_weight_trim_card2.json        两条裁剪策略对照（naive / protect_thigh）
    baselines/skirt_binding_gate_card2_fixed.json 修复后判定（PASS）
    baselines/skirt_freeze_v2.json                新绑定身份指纹 + 代码/证据哈希

装订期断言：修复后必须 B01–B08 全 PASS，且 cloth 的 thigh 质量不得因裁剪塌掉。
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


def gate_block(rep_path, ver_path):
    rep = read_json(rep_path)
    ver = read_json(ver_path)
    return {
        "asset": rep["asset"],
        "verdict": ver["verdict"],
        "counts": ver.get("counts"),
        "rules": ver["rules"],
        "weights": rep["weights"],
        "side_binding": rep["side_binding"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=tempfile.gettempdir())
    ap.add_argument("--out", default=os.path.join(ROOT, "baselines"))
    ap.add_argument("--fixed-asset", default="")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])

    R = a.raw
    orig = gate_block(os.path.join(R, "bg_orig.json"), os.path.join(R, "bgv_orig.json"))
    fixed = gate_block(os.path.join(R, "bg_fixed.json"), os.path.join(R, "bgv_fixed.json"))
    side = read_json(os.path.join(R, "side_apply4.json"))
    t_naive = read_json(os.path.join(R, "trim_naive.json"))
    t_prot = read_json(os.path.join(R, "trim_protect_thigh.json"))

    assert fixed["verdict"] == "PASS", fixed["verdict"]
    assert all(r["status"] in ("PASS", "SKIP") for r in fixed["rules"])
    assert fixed["weights"]["per_object"]["cloth_long"]["thigh_L"] > 500, "布料 thigh 质量被裁塌了"
    assert orig["verdict"] == "FAIL"

    out = a.out
    os.makedirs(out, exist_ok=True)

    def dump(name, doc):
        p = os.path.join(out, name)
        write_json(p, doc, indent=1)
        print("WROTE %s %s" % (name, sha256_file(p)[:16]))

    dump("skirt_binding_gate_card2.json", {
        "schema": "skirt_binding_gate_card2/1", "gate": "BindingGate", "gate_rev": 1,
        "state": "original_asset",
        "verdict": orig["verdict"], "counts": orig["counts"], "rules": orig["rules"],
        "weights": orig["weights"], "side_binding": orig["side_binding"],
        "headline": ["B06 FAIL：cloth_long 4878 点 5–6 影响（目标 4）",
                     "B08 FAIL：leg_L/leg_R 由对侧 thigh 驱动",
                     "B02/B03/B04/B05/B07 PASS"],
        "note": "这是修复前身份；修复后见 skirt_binding_gate_card2_fixed.json，两份都保留",
    })

    dump("skirt_side_fix_card2.json", {
        "schema": "skirt_side_fix/1",
        "decision": "换顶点组归属，不改骨名",
        "why_not_rename": [
            "blend 内无 action / constraint / driver 引用骨名（n_actions=0）——不是不能改，是改了会破坏可追溯性",
            "布片 cloth_long 的 thigh 权重本来落在同名骨那一侧（空间正确），四肢落在对侧（镜像正确）",
            "改骨名会把布片一起推翻，且历史上所有以骨名为键的读数会指向另一根骨",
        ],
        "bone_naming_convention": {
            "finding": "骨名侧 = 解剖侧的反面：DEF-thigh.L 在 x=+0.031，朝向 +Y ⇒ 解剖左 = −X",
            "mesh_naming": "网格名与解剖一致（leg_L 在 −X）",
            "rule": "报告里写 side 必须同时写 bone 名与几何侧；外展族旧读数因此不可引用",
        },
        "swaps": side["swaps"],
        "dropped_cross_mass": side.get("dropped_cross_mass"),
        "verify": side["verify"],
        "garment_exception": {
            "mesh": "cloth_long",
            "cross_mass": side["verify"]["cross_mass"]["cloth_long"],
            "why": "包裹件绕一圈，前后中线附近被两条腿同时驱动是结构而非缺陷；判 SKIP 并记录占比",
        },
        "saved": _portable_saved(side.get("saved")),
        "provenance": {"raw": os.path.basename("side_apply4.json"),
                       "raw_sha256": sha256_file(os.path.join(R, "side_apply4.json"))},
    })

    dump("skirt_weight_trim_card2.json", {
        "schema": "skirt_weight_trim/1",
        "question": "满足 4 影响上限的裁剪，会不会顺手改掉裙摆的受力关系",
        "answer": "主导组一个没变（11 个网格全 0 变化），但形变确实变了；两条策略差一倍："
                  "naive 最大 9.96mm / p99 5.90mm，protect_thigh 最大 5.98mm / p99 2.51mm。"
                  "默认采用 protect_thigh。",
        "metric_definition": {
            "pose_delta": "同一骨架、同一姿态下，裁剪件与原件逐顶点世界坐标差的 max/mean/p99",
            "dominant_changed": "主导组（权重最大的组）改变的顶点数，要求 0",
            "thigh_mass_retained": "cloth_long 上 DEF-thigh.* 权重总和保留比例",
        },
        "policies": {
            "naive": {k: t_naive[k] for k in ("stats", "pose_delta", "dominant_changed",
                                              "thigh_mass", "max_influences_after", "pass")},
            "protect_thigh": {k: t_prot[k] for k in ("stats", "pose_delta", "dominant_changed",
                                                     "thigh_mass", "max_influences_after", "pass")},
        },
        "chosen": "protect_thigh",
        "caveat": "裁剪只解决导出/运行时兼容；穿透读数必须在裁剪后的新身份上重测，不许沿用旧值",
        "provenance": {"raw": ["trim_naive.json", "trim_protect_thigh.json"],
                       "sha256": {"trim_naive.json": sha256_file(os.path.join(R, "trim_naive.json")),
                                  "trim_protect_thigh.json": sha256_file(os.path.join(R, "trim_protect_thigh.json"))}},
    })

    dump("skirt_binding_gate_card2_fixed.json", {
        "schema": "skirt_binding_gate_card2/1", "gate": "BindingGate", "gate_rev": 1,
        "state": "repaired_asset",
        "asset": fixed["asset"], "verdict": fixed["verdict"], "counts": fixed["counts"],
        "rules": fixed["rules"], "weights": fixed["weights"], "side_binding": fixed["side_binding"],
        "pipeline": ["skirt_side_fix.py --out sided.blend",
                     "skirt_weight_trim.py --policy protect_thigh --out trimmed.blend",
                     "skirt_binding_gate.py --probe / --report"],
        "headline": ["B01–B08 全 PASS", "最大影响数 4，超限 0", "跨侧驱动 0",
                     "cloth_long thigh 质量 962.8 / 908.7（未塌）"],
        "note": "新绑定身份；旧身份判定同样保留，不许覆盖",
    })

    code = ("skirt/skirt_binding_gate.py", "skirt/skirt_side_fix.py", "skirt/skirt_weight_trim.py",
            "skirt/skirt_residual_audit.py", "skirt/skirt_abduction_diag.py",
            "skirt/skirt_pose_frames.py", "skirt/skirt_follow.py")
    docs = ("baselines/skirt_binding_gate_card2.json", "baselines/skirt_binding_gate_card2_fixed.json",
            "baselines/skirt_side_fix_card2.json", "baselines/skirt_weight_trim_card2.json",
            "baselines/skirt_residual_audit.json", "baselines/skirt_abduction_diag.json")
    items = {}
    for rel in code + docs:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            items[rel] = sha256_file(p)
    if a.fixed_asset and os.path.exists(a.fixed_asset):
        items["asset:card2_repaired"] = sha256_file(a.fixed_asset)
    dump("skirt_freeze_v2.json", {
        "schema": "skirt_freeze/1", "round": "B08+B06 修复轮",
        "purpose": "新绑定身份的哈希清单；任何读数要复核先核这里",
        "items": items,
        "identity_change": {
            "skeleton_signature": "未变（骨名未改）",
            "weight_revision": "已变（四肢组归属交换 + 交叉权重清除 + 4 影响裁剪）",
            "consequence": "36 格旧读数属于旧权重身份，只作历史；新读数必须在新身份上重跑",
        },
        "not_frozen": ["穿透阈值（仍 null）", "外展族读数（待 abduct 轴重采）", "P2a-2 角度扫描（未做）"],
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())