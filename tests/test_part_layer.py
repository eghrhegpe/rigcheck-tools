# AI生成
"""test_part_layer.py — layer 轴与 LAYER_SEMANTIC_COMPATIBILITY 门禁（docs/912）

这层要挡住的是「几何上能写进去、语义上根本不是同一类对象」：
- L-01 layer=garment 用 skin_surface → 红
- L-02 layer=body 用 front_panel → 红
- L-03 layer=unknown 进 confirmed → 红
- L-04 layer 写成多值 → 红
- L-05 draft 暂挂（layer=unknown + 旧服装语义）允许存在，但永远签不成
- L-06 v1 缺 layer 的迁移只补 unknown，绝不按 semantic 反推 garment
- L-07 add_region 写了互斥的 layer/semantic → DECISION，不落盘
- L-08 needs_split 不给原因码 → SPLIT_REASON；给 CROSS_LAYER_REGION → 通过
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_adjudicate as PA  # noqa: E402
import part_manifest as PM  # noqa: E402
import part_region as PR  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

SHA = "d" * 64


def _man(total=12):
    return {"asset": {"source_sha256": SHA, "source_face_count": total, "source_path": "/x.obj"},
            "components": [{"component_id": "shell_0001", "face_runs": PM.encode_runs(range(total))}]}


def _rec(regions, version=1):
    return {"schema_version": 1, "version": version, "manifest_sha256": SHA,
            "regions": regions, "history": [], "decisions": [],
            "metrics": {"face_coverage": 1.0, "unknown_rate": 0.0}}


def _reg(rid, faces, sem, layer, status="draft"):
    return {"region_id": rid, "source_faces": PM.encode_runs(faces), "face_count": len(faces),
            "semantic": sem, "layer": layer, "parent": None, "confidence": 1.0,
            "binding_role": "unknown", "shells": ["shell_0001"], "shell_count": 1,
            "review": {"status": status}, "evidence": {"method": "manual", "review_status": status}}


def _unk(faces):
    return _reg("region_unknown", faces, "unknown", "unknown")


def _codes(rec, man):
    """check_reconciled 的条目是 (code, msg) 两元组（老接口），统一取 code。"""
    return [p[0] if len(p) == 2 else p[1] for p in PR.check_reconciled(rec, man)]


def main() -> int:
    bad = []

    def check(cond, msg):
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    man = _man()

    c = _codes(_rec([_reg("r1", range(4), "skin_surface", "garment", "confirmed"), _unk(range(4, 12))]), man)
    check("LAYER_SEMANTIC_COMPATIBILITY" in c, "L-01 garment 用 skin_surface 判红")

    c = _codes(_rec([_reg("r1", range(4), "front_panel", "body", "confirmed"), _unk(range(4, 12))]), man)
    check("LAYER_SEMANTIC_COMPATIBILITY" in c, "L-02 body 用 front_panel 判红")

    c = _codes(_rec([_reg("r1", range(4), "front_panel", "unknown", "confirmed"), _unk(range(4, 12))]), man)
    check("LAYER_SEMANTIC_COMPATIBILITY" in c, "L-03 layer=unknown 进 confirmed 判红")

    c = _codes(_rec([_reg("r1", range(4), "front_panel", ["garment", "body"], "draft"), _unk(range(4, 12))]), man)
    check("LAYER_SEMANTIC_COMPATIBILITY" in c, "L-04 layer 多值判红")

    c = _codes(_rec([_reg("r1", range(4), "body_ring", "unknown", "draft"), _unk(range(4, 12))]), man)
    check("LAYER_SEMANTIC_COMPATIBILITY" not in c, "L-05 draft 暂挂（unknown 层 + 旧服装语义）允许存在")

    # L-06 迁移：只补 unknown
    old = {"schema_version": 1, "version": 1, "manifest_sha256": SHA, "history": [],
           "regions": [{"region_id": "r1", "source_faces": PM.encode_runs(range(4)), "face_count": 4,
                        "semantic": "front_panel", "binding_role": "unknown",
                        "shells": ["shell_0001"], "shell_count": 1,
                        "review": {"status": "draft"},
                        "evidence": {"method": "manual", "review_status": "draft"}},
                       _unk(range(4, 12))]}
    mig, ids = PR.migrate_layers(json.loads(json.dumps(old)))
    check(mig["regions"][0]["layer"] == "unknown" and "r1" in ids,
          "L-06 v1 缺 layer → 迁移成 unknown（不推断 garment）")
    check(mig["region_schema_version"] == 2 and mig["schema_migrations"],
          "L-06 迁移留痕（region_schema_version=2 + schema_migrations）")
    c = _codes(mig, man)
    check("LAYER_SEMANTIC_COMPATIBILITY" not in c, "L-06 迁移后的暂挂 draft 不被误判红")

    # L-07 add_region 写互斥组合
    rec = _rec([_unk(range(12))])
    dec = {"action": "add_region", "at": "2026-12-14T23:00:00+08:00", "reviewer": "human:t",
           "views": ["+Z"], "regions": [
               {"region_id": "r1", "semantic": "front_panel", "layer": "body",
                "source_faces": [[0, 3]]}]}
    _, probs = PA.apply_decision(json.loads(json.dumps(rec)), man, dec)
    check(any(c == "DECISION" for c, _ in probs), "L-07 add_region 的 layer/semantic 互斥 → DECISION")

    # L-08 needs_split 原因码
    r = _reg("r1", range(4), "body_ring", "unknown", "needs_split")
    codes = [c for _, c, _ in PA.review_problems(r, SHA)]
    check("SPLIT_REASON" in codes, "L-08 needs_split 无原因码判 SPLIT_REASON")
    r2 = dict(r, review={"status": "needs_split", "reason": "CROSS_LAYER_REGION",
                         "note": "跨身体与服装", "reviewer": "human:t", "at": "t"})
    codes2 = [c for _, c, _ in PA.review_problems(r2, SHA)]
    check("SPLIT_REASON" not in codes2, "L-08 CROSS_LAYER_REGION 合法")

    # 占位迁移 CLI 不写盘（--dry-run）
    d = Path(tempfile.mkdtemp(prefix="layer_"))
    (d / "r.json").write_text(json.dumps(old), encoding="utf-8")
    (d / "m.json").write_text(json.dumps(man), encoding="utf-8")
    (d / "d.json").write_text(json.dumps({"action": "migrate_schema",
                                          "note": "v1→v2 只补 layer=unknown"}), encoding="utf-8")
    rc = PA.main([str(d / "r.json"), "--decision", str(d / "d.json"), "--manifest", str(d / "m.json"),
                  "--dry-run"])
    check(rc == 0, "L-06 migrate_schema 可 dry-run 通过（不写盘）")

    print(("\nPART LAYER：全部通过" if not bad else f"\nPART LAYER：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))