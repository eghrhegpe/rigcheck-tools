# AI生成
"""test_part_adjudicate.py — G3.1 人工裁决状态机契约

证明的是「结论可签、可拒、可追溯」，而不是「标得对」：

- A-01 否决后原面回到 unknown，原面集整份进入 history（不是丢掉）。
- A-02 否决理由必须来自闭表，且第二次否决同一 region 是非法迁移。
- A-03 确认必须带齐 reviewer / at / 资产 SHA / 视图，缺一条就红。
- A-04 已 rejected 的 region 不能直接 confirm（否则历史被抹）。
- A-05 supersede 生成新 region_id，旧的进 history 并记 superseded_by。
- A-06 CLI 拒不覆盖已存在的 out（rc=3，目标文件一个字节不动）。
- A-07 draft 却已填 binding_role 的 region 判红（G4 前置纪律）。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_adjudicate as PA  # noqa: E402
import part_manifest as PM  # noqa: E402
import part_region as PR  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

SHA = "a" * 64


def _man(total=10):
    return {"asset": {"source_sha256": SHA, "source_face_count": total, "source_path": "/x.obj"},
            "components": [{"component_id": "shell_0001",
                            "face_runs": PM.encode_runs(list(range(total)))}]}


def _rec():
    def reg(rid, faces, sem, layer="garment"):
        return {"region_id": rid, "source_faces": PM.encode_runs(faces), "face_count": len(faces),
                "semantic": sem, "layer": layer, "parent": None, "confidence": 0.2, "binding_role": "unknown",
                "shells": ["shell_0001"], "shell_count": 1,
                "review": {"status": "draft"}, "evidence": {"method": "manual", "review_status": "draft"}}
    return {"schema_version": 1, "version": 1, "manifest_sha256": SHA,
            "regions": [reg("region_0001", range(4), "front_panel"),
                        reg("region_0002", range(4, 7), "back_panel")],
            "history": [], "decisions": [],
            "metrics": {"face_coverage": 1.0, "unknown_rate": 0.3}}


def _dec(**kw):
    d = {"action": "reject_region", "region_ids": ["region_0001"],
         "reason": "INVALID_GEOMETRIC_SPLIT", "reviewer": "human:test",
         "at": "2026-12-14T19:00:00+08:00", "views": ["+Z"]}
    d.update(kw)
    return d


def _apply(rec, man, dec):
    new = json.loads(json.dumps(rec))
    new["version"] = int(rec.get("version") or 1) + 1
    new["decisions"] = list(rec.get("decisions") or [])
    new["history"] = list(rec.get("history") or [])
    return PA.apply_decision(new, man, dec, new["history"])


def main() -> int:
    bad = []

    def check(cond, msg):
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    man = _man()

    # A-01 否决：面回到 unknown，历史留原面集
    new, probs = _apply(_rec(), man, _dec())
    ids = [r["region_id"] for r in new["regions"]]
    unk = [r for r in new["regions"] if r["region_id"] == "region_unknown"]
    check(not probs and ids == ["region_0002", "region_unknown"], f"A-01 否决后区域表 = {ids}")
    check(bool(unk) and unk[0]["face_count"] == 7, "A-01 被否的 4 面回到 unknown，与原有 3 面合并 = 7")
    h = new["history"][0] if new["history"] else {}
    check(h.get("region_id") == "region_0001" and (h.get("review") or {}).get("status") == "rejected",
          "A-01 旧 region 以 rejected 进 history")
    check(h.get("source_faces") == PM.encode_runs(range(4)), "A-01 history 保留原始面集（可复核）")

    # A-02 理由闭表 + 二次否决非法
    codes = [c for _, c, _ in PA.review_problems(
        {"region_id": "x", "review": {"status": "rejected", "reason": "because",
                                      "reviewer": "h", "at": "t"}}, SHA)]
    check("REJECTED_REASON" in codes, "A-02 自由文本理由判 REJECTED_REASON")
    v1 = _rec()
    v1["regions"][0]["review"] = {"status": "rejected", "reason": "INVALID_GEOMETRIC_SPLIT",
                                  "reviewer": "h", "at": "t"}
    _, p2 = _apply(v1, man, _dec())
    check(any(c == "TRANSITION" for c, _ in p2), "A-02 对已否决 region 再否决判 TRANSITION")

    # A-03 确认必须带证据
    v3, _ = _apply(_rec(), man, _dec(action="confirm_region", views=[], reviewer=None))
    codes3 = [c for r in v3["regions"] for (_, c, _) in PA.review_problems(r, SHA)]
    check("REVIEW_EVIDENCE" in codes3, "A-03 无 reviewer/视图的确认判 REVIEW_EVIDENCE")
    v3b, p3b = _apply(_rec(), man, _dec(action="confirm_region", views=["+Z", "−Z"]))
    r3 = [x for x in v3b["regions"] if x["region_id"] == "region_0001"]
    check(not p3b, "A-03 证据齐全时裁决本身无问题")
    check(bool(r3) and r3[0]["review"]["source_sha256"] == SHA,
          "A-03 确认记录绑定资产 SHA")

    # A-04 已否决不能直接确认
    v4 = _rec()
    v4["regions"][0]["review"] = {"status": "rejected", "reason": "OTHER", "note": "x",
                                  "reviewer": "h", "at": "t"}
    _, p4 = _apply(v4, man, _dec(action="confirm_region"))
    check(any(c == "TRANSITION" for c, _ in p4), "A-04 rejected → confirmed 判 TRANSITION")

    # A-05 supersede 生成新身份
    v5 = _rec()
    v5["regions"][0]["review"] = {"status": "confirmed", "reviewer": "h", "at": "t",
                                  "source_sha256": SHA, "views": ["+Z"]}
    v5b, p5 = _apply(v5, man, _dec(action="supersede", replacement={
        "semantic": "bodice", "source_faces": PM.encode_runs(range(4))}))
    old = [x for x in v5b["history"] if x["region_id"] == "region_0001"]
    check(not p5 and "region_0001" not in [r["region_id"] for r in v5b["regions"]],
          "A-05 supersede 后旧 id 不再出现在 regions")
    check(any(r["region_id"].startswith("region_0001_v") for r in v5b["regions"]),
          "A-05 新 region 用新身份（region_0001_v2）")
    check(bool(old) and old[0]["review"]["superseded_by"].startswith("region_0001_v"),
          "A-05 旧记录记 superseded_by，不覆盖")
    _, p5b = _apply(v5, man, _dec(action="supersede"))
    check(any(c == "DECISION" for c, _ in p5b), "A-05 supersede 缺 replacement 判 DECISION")

    # A-06 CLI 不覆盖已存在 out
    d = Path(tempfile.mkdtemp(prefix="adj_"))
    (d / "r_v1.json").write_text(json.dumps(_rec()), encoding="utf-8")
    (d / "m.json").write_text(json.dumps(man), encoding="utf-8")
    (d / "dec.json").write_text(json.dumps(_dec()), encoding="utf-8")
    out = d / "r_v2.json"
    out.write_text("{}", encoding="utf-8")
    rc = PA.main([str(d / "r_v1.json"), "--decision", str(d / "dec.json"),
                  "--manifest", str(d / "m.json"), "--out", str(out),
                  "--history-dir", str(d / "hist")])
    check(rc == 3 and out.read_text(encoding="utf-8") == "{}", "A-06 out 已存在 → rc=3 且目标未改动")
    out.unlink()
    rc2 = PA.main([str(d / "r_v1.json"), "--decision", str(d / "dec.json"),
                   "--manifest", str(d / "m.json"), "--out", str(out),
                   "--history-dir", str(d / "hist")])
    v2 = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    check(rc2 == 0 and v2.get("version") == 2 and (v2.get("supersedes") or {}).get("version") == 1,
          "A-06 合法落地：version=2 且 supersedes 指回 v1")
    check(os.path.exists(d / "hist" / "r_v1_v1.json"), "A-06 旧版整份留档到 history 目录")

    # A-07 draft 擅自填 binding_role
    codes7 = [c for _, c, _ in PA.review_problems(
        {"region_id": "x", "binding_role": "cloth_sim", "review": {"status": "draft"},
         "semantic": "skirt"}, SHA)]
    check("PREMATURE_BINDING" in codes7, "A-07 draft 带 binding_role 判 PREMATURE_BINDING")

    # A-08 add_region：全 unknown 切两块（蕾娜重划的真实形态）
    allunk = {"schema_version": 1, "version": 1, "manifest_sha256": SHA, "history": [], "decisions": [],
              "regions": [{"region_id": "region_unknown", "source_faces": PM.encode_runs(range(10)),
                           "face_count": 10, "semantic": "unknown", "layer": "unknown",
                           "parent": None, "confidence": 0.0,
                           "binding_role": "unknown", "shells": ["shell_0001"], "shell_count": 1,
                           "review": {"status": "draft"}, "evidence": {"review_status": "draft"}}],
              "metrics": {"face_coverage": 1.0, "unknown_rate": 1.0}}
    carve = _dec(action="add_region", region_ids=[], regions=[
        {"region_id": "region_0001", "semantic": "front_panel", "layer": "garment", "source_faces": [[0, 4]]},
        {"region_id": "region_0002", "semantic": "back_panel", "layer": "garment", "source_faces": [[5, 9]]}])
    v8, p8 = _apply(allunk, man, carve)
    ids8 = [(r["region_id"], r["semantic"], r["face_count"]) for r in v8["regions"]]
    check(not p8 and ids8 == [("region_0001", "front_panel", 5), ("region_0002", "back_panel", 5)],
          f"A-08 全 unknown 切两块 = {ids8}")
    check(v8["metrics"]["unknown_rate"] == 0.0, "A-08 切满后 unknown 归零（不留 0 面兜底桶）")
    check(not PR.check_reconciled(v8, man), "A-08 切完直接过 G3 契约")

    # A-09 借用别人的面
    v9, p9 = _apply(allunk, man, _dec(action="add_region", region_ids=[], regions=[
        {"region_id": "region_0001", "semantic": "front_panel", "layer": "garment",
         "source_faces": [[0, 4]], "from_region": "region_9999"}]))
    check(any(c == "DECISION" for c, _ in p9), "A-09 from_region 不存在判 DECISION")

    # A-10 语义不得是 unknown；A-11 id 不得复用
    _, p10 = _apply(allunk, man, _dec(action="add_region", region_ids=[], regions=[
        {"region_id": "region_0001", "semantic": "unknown", "layer": "unknown", "source_faces": [[0, 4]]}]))
    check(any(c == "DECISION" for c, _ in p10), "A-10 新 region 语义 unknown 判 DECISION")
    _, p11 = _apply(allunk, man, _dec(action="add_region", region_ids=[], regions=[
        {"region_id": "region_unknown", "semantic": "front_panel", "layer": "garment", "source_faces": [[0, 4]]}]))
    check(any(c == "DECISION" for c, _ in p11), "A-11 复用已存在 region id 判 DECISION")

    # A-12 confirm=true 缺视图 → 一条都不加
    v12, p12 = _apply(allunk, man, _dec(action="add_region", region_ids=[], views=[], regions=[
        {"region_id": "region_0001", "semantic": "front_panel", "layer": "garment", "source_faces": [[0, 4]], "confirm": True}]))
    check(any(c == "REVIEW_EVIDENCE" for c, _ in p12) and len(v12["regions"]) == 1,
          "A-12 想直接 confirmed 但缺视图 → 整条不加")
    v12b, p12b = _apply(allunk, man, _dec(action="add_region", region_ids=[], views=["+X", "−X"], regions=[
        {"region_id": "region_0001", "semantic": "front_panel", "layer": "garment", "source_faces": [[0, 4]], "confirm": True}]))
    r12 = [r for r in v12b["regions"] if r["region_id"] == "region_0001"]
    check(not p12b and bool(r12) and r12[0]["review"]["status"] == "confirmed",
          "A-12 证据齐全可一步 confirm（front_panel 5 面）")

    # A-13 只切一部分 → 剩余面留在 unknown
    v13, p13 = _apply(allunk, man, _dec(action="add_region", region_ids=[], regions=[
        {"region_id": "region_0001", "semantic": "front_panel", "layer": "garment", "source_faces": [[0, 3]]}]))
    unk13 = [r for r in v13["regions"] if r["region_id"] == "region_unknown"]
    check(not p13 and len(unk13) == 1 and unk13[0]["face_count"] == 6,
          "A-13 只切 4 面 → unknown 保留剩余 6 面")

    print(("\nPART ADJUDICATE：全部通过" if not bad else f"\nPART ADJUDICATE：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))