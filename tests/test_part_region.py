# AI生成
"""test_part_region.py — G3 语义区域层的契约（含用户指定的 G3-01…G3-04）

这一层要证明的不是「标得对」，而是「标得可查、可拒、可追溯」：

- G3-01 单壳多语义：一个连通壳切成两个 region，面索引不丢、不重、可回指原始 OBJ。
- G3-02 多壳同语义：两个壳并成一个 region，壳列表由面集派生（不是身份）。
- G3-03 多 Object 无语义名：`o` 段名可以彻底撒谎，region 只认面号。
- G3-04 版本失效：源 OBJ 变一行，旧标注整份拒绝（PROVENANCE）。
另外拦住：重复面、区间越界、面数以少报多、parent 悬空、binding_role 越界、
rejected 语义复活、以及「拒绝认领未覆盖的面」。
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_manifest as PM  # noqa: E402
import part_region as PR  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402

CUBE_V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
          (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
CUBE_F = [(1, 2, 3, 4), (5, 8, 7, 6), (1, 5, 6, 2),
          (2, 6, 7, 3), (3, 7, 8, 4), (4, 8, 5, 1)]


def _w(path, offsets=((0, 0, 0),), names=None, dup=False):
    lines, nv = [], 0
    for i, (ox, oy, oz) in enumerate(offsets):
        if names:
            lines.append(f"o {names[i]}")
        for x, y, z in CUBE_V:
            lines.append(f"v {x + ox} {y + oy} {z + oz}")
        for f in CUBE_F:
            lines.append("f " + " ".join(str(v + nv) for v in f))
        nv += len(CUBE_V)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _ann(rid, faces, sem, sha, status="confirmed", parent=None, method="manual", role="unknown",
         layer="garment"):
    return dict(region_id=rid, source_faces=PM.encode_runs(faces), semantic=sem, parent=parent,
                layer=layer, confidence=1.0, binding_role=role,
                evidence=dict(method=method, review_status=status, reviewer_note="测试"))


def _ov(sha, anns):
    return dict(schema_version=1, asset_sha256=sha, manifest_sha256=sha, annotations=anns)


def main() -> int:
    bad = []

    def check(cond, msg):
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    tmp = Path(tempfile.mkdtemp(prefix="partregion_"))
    a = _w(tmp / "one.obj")
    man = PM.build_manifest(a)
    sha = man["asset"]["source_sha256"]

    # G3-01 单壳多语义：一个立方体（1 壳 6 面）切成两块
    ov = _ov(sha, [_ann("region_0001", [0, 1, 2], "front_panel", sha),
                   _ann("region_0002", [3, 4, 5], "back_panel", sha, parent="region_0001")])
    rec = PR.reconcile(man, ov)
    check(len(man["components"]) == 1 and len(rec["regions"]) == 2, "G3-01 单壳 → 两个 region（壳数仍为 1）")
    check(all(r["shell_count"] == 1 for r in rec["regions"]), "两个 region 都指回同一个壳")
    check(rec["metrics"]["face_coverage"] == 1.0 and rec["metrics"]["unknown_rate"] == 0.0,
          "面覆盖 100%、unknown 0（所有面都被认领）")
    check(not PR.check_reconciled(rec, man), "G3-01 PASS")

    # G3-02 多壳同语义：两个立方体并成一个 region
    b = _w(tmp / "two.obj", offsets=((0, 0, 0), (3, 0, 0)))
    man2 = PM.build_manifest(b)
    ov2 = _ov(man2["asset"]["source_sha256"],
              [_ann("region_0001", list(range(12)), "body_ring", man2["asset"]["source_sha256"],
                    status="draft", method="geometry_demo")])
    rec2 = PR.reconcile(man2, ov2)
    check(rec2["regions"][0]["shell_count"] == 2, "G3-02 两壳 → 一个 region（shell_count=2）")
    check(not PR.check_reconciled(rec2, man2), "G3-02 PASS（多对多关系成立）")

    # G3-03 多 Object 无语义名：o 段名撒谎也不影响面号裁决
    c = _w(tmp / "named.obj", offsets=((0, 0, 0), (3, 0, 0)),
           names=["front_panel", "back_panel"])       # 名字故意与预期相反
    man3 = PM.build_manifest(c)
    sha3 = man3["asset"]["source_sha256"]
    # 第二个壳（面 6–11）标成 front_panel，第一个壳标成 back_panel → 与 o 名正好相反
    ov3 = _ov(sha3, [_ann("region_0001", list(range(6)), "back_panel", sha3),
                     _ann("region_0002", list(range(6, 12)), "front_panel", sha3)])
    rec3 = PR.reconcile(man3, ov3)
    m = rec3["shell_region_map"]
    first_shell = sorted(m)[0]
    check(rec3["regions"][0]["shells"] == [first_shell] and rec3["regions"][0]["semantic"] == "back_panel",
          "G3-03 只认面号：o 名写 front_panel 的壳被标成 back_panel")
    check(not PR.check_reconciled(rec3, man3), "G3-03 PASS（不读 tripo_part_N / o 段名）")

    # G3-04 版本失效：源文件改了，旧标注整份拒绝
    c.write_text(c.read_text(encoding="utf-8") + "v 99 99 99\n", encoding="utf-8")
    probs = PR.check_reconciled(rec3, man3)
    check(any(p[0] == "PROVENANCE" for p in probs), "G3-04 源 OBJ 改动 → PROVENANCE FAIL（旧标注不得复用）")
    rec4 = PR.reconcile(man3, ov3)
    check(any(p["code"] == "PROVENANCE" for p in rec4["problems"]), "重新合并也会把旧标注判 PROVENANCE")

    # 冲突：同一面被两个 region 认领
    ov5 = _ov(sha, [_ann("region_0001", [0, 1, 2], "front_panel", sha),
                    _ann("region_0002", [2, 3], "back_panel", sha)])
    rec5 = PR.reconcile(man, ov5)
    check(any(p["code"] == "CONFLICT" for p in rec5["problems"]), "面 2 重复认领 → CONFLICT")

    # 面数以少报多
    rec6 = copy.deepcopy(rec)
    rec6["regions"][0]["face_count"] = 2
    check(any(p[0] == "COUNT" for p in PR.check_reconciled(rec6, man)), "face_count 少报 → COUNT")

    # rejected 语义复活
    ov7 = _ov(sha, [_ann("region_0001", [0, 1, 2], "front_panel", sha, status="rejected")])
    rec7 = PR.reconcile(man, ov7)
    check(any(p[0] == "REVIEW" for p in PR.check_reconciled(rec7, man)), "rejected 仍挂非 unknown → REVIEW")

    # parent 悬空
    ov8 = _ov(sha, [_ann("region_0001", [0, 1, 2], "front_panel", sha, parent="region_9999")])
    rec8 = PR.reconcile(man, ov8)
    check(any(p[0] == "PARENT" for p in PR.check_reconciled(rec8, man)), "parent 指向不存在的 region → PARENT")

    # binding_role 越界
    ov9 = _ov(sha, [_ann("region_0001", [0, 1, 2], "front_panel", sha, role="cloth_sim_v2")])
    rec9 = PR.reconcile(man, ov9)
    check(any(p[0] == "BINDING_ROLE" for p in PR.check_reconciled(rec9, man)), "binding_role 不在词表 → BINDING_ROLE")

    # 未认领的面必须自动兜进 region_unknown（漏面即 COVERAGE）
    ov10 = _ov(sha, [_ann("region_0001", [0, 1, 2], "front_panel", sha)])
    rec10 = PR.reconcile(man, ov10)
    check(any(r["region_id"] == "region_unknown" and r["face_count"] == 3 for r in rec10["regions"]),
          "未认领 3 面自动进 region_unknown")
    rec10b = copy.deepcopy(rec10)
    rec10b["regions"] = [r for r in rec10b["regions"] if r["region_id"] != "region_unknown"]
    check(any(p[0] == "COVERAGE" for p in PR.check_reconciled(rec10b, man)), "删掉 unknown 兜底 → COVERAGE FAIL")

    # provenance：overrides 绑旧 sha
    ov11 = _ov("0" * 64, [_ann("region_0001", [0, 1, 2], "front_panel", "0" * 64)])
    check(any(p["code"] == "PROVENANCE" for p in PR.reconcile(man, ov11)["problems"]),
          "overrides sha 与 manifest 不符 → PROVENANCE")

    # 确定性
    t1 = json.dumps(PR.reconcile(man, ov), ensure_ascii=False, sort_keys=True)
    t2 = json.dumps(PR.reconcile(man, ov), ensure_ascii=False, sort_keys=True)
    check(t1 == t2, "同输入同输出（确定性）")

    print(("\nPART REGION：全部通过" if not bad else f"\nPART REGION：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
