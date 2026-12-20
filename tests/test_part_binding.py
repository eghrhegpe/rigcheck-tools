# AI生成
"""test_part_binding.py — G4 硬门禁契约

要点：G4 不是「计划里没 unknown 就算过」，而是每条都要能反查到
「已确认的 region + 完全相等的原始面集 + 同一份资产」，并且要能报出
「多少面真的有明确处理」。这里的每条反例都对应一种会被渲染掩盖的错绑。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_binding as PB  # noqa: E402
import part_manifest as PM  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

SHA = "b" * 64
OTHER = "c" * 64


def _reg(rid, faces, sem, status="confirmed"):
    rv = {"status": status}
    if status == "confirmed":
        rv.update(reviewer="human:test", at="2026-12-14T19:00:00+08:00",
                  source_sha256=SHA, views=["+Z"])
    return {"region_id": rid, "source_faces": PM.encode_runs(faces), "face_count": len(faces),
            "semantic": sem, "binding_role": "unknown", "shells": ["shell_0001"],
            "shell_count": 1, "review": rv, "evidence": {"review_status": status}}


def _rec():
    return {"manifest_sha256": SHA, "history": [],
            "regions": [_reg("region_0001", range(4), "bodice"),
                        _reg("region_0002", range(4, 7), "skirt", status="draft"),
                        _reg("region_unknown", range(7, 10), "unknown", status="draft")]}


def _plan(**kw):
    p = {"items": [{"region_id": "region_0001", "source_sha256": SHA,
                    "source_faces": list(range(4)), "binding_role": "deform"}]}
    p.update(kw)
    return p


def main() -> int:
    bad = []

    def check(cond, msg):
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    rec = _rec()
    man = {"asset": {"source_sha256": SHA, "source_face_count": 10}}

    check(not PB.validate_binding_plan(_plan(), rec, man), "B-01 合法计划（confirmed + 面集相等）放行")

    p = _plan()
    p["items"][0]["region_id"] = "region_0002"
    check("NOT_CONFIRMED" in [c for c, _ in PB.validate_binding_plan(p, rec)],
          "B-02 绑 draft region 判 NOT_CONFIRMED")

    p = _plan()
    p["items"][0]["region_id"] = "region_nope"
    check("UNKNOWN_REGION" in [c for c, _ in PB.validate_binding_plan(p, rec)],
          "B-03 绑不存在的 region 判 UNKNOWN_REGION")

    p = _plan()
    p["items"][0]["source_faces"] = [0, 1, 2]
    check("FACE_MISMATCH" in [c for c, _ in PB.validate_binding_plan(p, rec)],
          "B-04 面集少一个判 FACE_MISMATCH（不许绑一部分）")

    p = _plan()
    p["items"][0]["source_sha256"] = OTHER
    check("PROVENANCE" in [c for c, _ in PB.validate_binding_plan(p, rec)],
          "B-05 item sha 不是这份资产的判 PROVENANCE")

    p = _plan()
    check("PROVENANCE" in [c for c, _ in PB.validate_binding_plan(
        p, rec, {"asset": {"source_sha256": OTHER}})],
        "B-05 reconciled 与 manifest 不同产判 PROVENANCE")

    p = _plan()
    p["items"][0]["binding_role"] = "skin"
    check("BINDING_ROLE" in [c for c, _ in PB.validate_binding_plan(p, rec)],
          "B-06 binding_role 越界判 BINDING_ROLE")

    p = _plan()
    p["items"].append({"region_id": "region_unknown", "source_sha256": SHA,
                       "source_faces": list(range(7, 10)), "binding_role": "cloth_sim"})
    codes = [c for c, _ in PB.validate_binding_plan(p, rec)]
    check("UNKNOWN_BOUND" in codes, "B-07 unknown 语义进计划判 UNKNOWN_BOUND（无论状态）")

    p = _plan()
    p["items"].append({"region_id": "region_0002", "source_sha256": SHA,
                       "source_faces": [0, 1], "binding_role": "deform"})
    check("DUPLICATE_FACE" in [c for c, _ in PB.validate_binding_plan(p, rec)],
          "B-08 同一面被两个 region 绑定判 DUPLICATE_FACE")

    check("EMPTY_PLAN" in [c for c, _ in PB.validate_binding_plan({"items": []}, rec)],
          "B-09 空计划判 EMPTY_PLAN")

    # 覆盖统计：四类面数必须都能看见
    p = _plan()
    p["items"].append({"region_id": "region_0002", "source_sha256": SHA,
                       "source_faces": list(range(4, 7)), "binding_role": "none"})
    cov = PB.coverage(p, rec)
    check(cov["faces_confirmed_bound"] == 4 and cov["faces_confirmed_none"] == 0,
          f"B-10 confirmed 有绑定面 = {cov['faces_confirmed_bound']}（draft 的 none 不计数）")
    check(cov["faces_unconfirmed"] == 3, f"B-10 未确认面 = {cov['faces_unconfirmed']}（region_0002 的 3 面；unknown 单列不重复计）")
    check(cov["unknown_faces"] == 3, "B-10 unknown 面单列，不伪装成已处理")

    # 确认后再绑 —— 唯一被允许的路径
    rec2 = _rec()
    rec2["regions"][1]["review"] = {"status": "confirmed", "reviewer": "human:test",
                                    "at": "t", "source_sha256": SHA, "views": ["+Z"]}
    p2 = _plan()
    p2["items"].append({"region_id": "region_0002", "source_sha256": SHA,
                        "source_faces": list(range(4, 7)), "binding_role": "cloth_sim"})
    check(not PB.validate_binding_plan(p2, rec2, man), "B-11 人工确认后 cloth_sim 可放行")
    check(PB.gate_text(p2, rec2, man).startswith("[G4 PASS]"), "B-11 gate_text 输出 PASS 摘要")

    print(("\nPART BINDING：全部通过" if not bad else f"\nPART BINDING：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))