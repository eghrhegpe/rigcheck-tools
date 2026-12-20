# AI生成
"""test_part_manifest.py — GSD 第一阶段（面级基线）的六条 G1 契约

每条对应 docs/903 §三 的一行断言，也各对应一种会静默毁掉基线的错法：

1. **覆盖**：每个原始面必须归属某壳，或显式记进 `unassigned_faces`（UNKNOWN ≠ 未归属）。
2. **无重复**：同一面不得被两个壳认领（区间压缩写错就会重叠）。
3. **无越界**：面号必须落在 [0, 面总数)。
4. **无丢失**：manifest 的面总数要与源文件当前面数一致；焊接/连通分析不得吃面。
5. **可逆**：`face_runs` 解码后必须无损还原面集合（乱序、空区间、face_count 不符都算违规）。
6. **语义初始态**：本阶段一律 unknown / 0.0 / null。

外加两条工程纪律：同内容同输出（确定性）、改了源文件旧 manifest 必须 STALE 而不是静默绑定。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_manifest as M  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402


CUBE_V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
          (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
CUBE_F = [(1, 2, 3, 4), (5, 8, 7, 6), (1, 5, 6, 2),
          (2, 6, 7, 3), (3, 7, 8, 4), (4, 8, 5, 1)]


def _box(path, offset=(0, 0, 0), dup_per_face=False, extra=""):
    """写一个立方体 OBJ。dup_per_face=True 模拟 Tripo 的 UV/法线缝合重顶点（松 24 顶、焊后 1 壳）。"""
    lines = [f"v {x + offset[0]} {y + offset[1]} {z + offset[2]}" for x, y, z in CUBE_V] if not dup_per_face else []
    faces = []
    if dup_per_face:
        for f in CUBE_F:
            base = len(lines)
            for vi in f:
                x, y, z = CUBE_V[vi - 1]
                lines.append(f"v {x + offset[0]} {y + offset[1]} {z + offset[2]}")
            faces.append((base + 1, base + 2, base + 3, base + 4))
    else:
        faces = CUBE_F
    lines += ["f " + " ".join(str(i) for i in f) for f in faces]
    path.write_text("\n".join(lines + [extra]) + "\n", encoding="utf-8")
    return path


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    tmp = Path(tempfile.mkdtemp(prefix="partmanifest_"))

    # 1) 两壳分区 + 覆盖 100%：A 用逐面重顶点（焊后仍 1 壳），B 共享顶点
    pa = _box(tmp / "A.obj", dup_per_face=True)
    pb = _box(tmp / "B.obj", offset=(3, 0, 0))
    ma, mb = M.build_manifest(pa), M.build_manifest(pb)
    check(len(ma["components"]) == 1, "UV 假断裂件：24 顶点 / 6 面焊后仍是 1 壳（不是 6 块）")
    check(len(mb["components"]) == 1, "共享顶点立方体 = 1 壳")
    check(ma["coverage"]["assigned_face_count"] == 6 and ma["coverage"]["unassigned_face_count"] == 0,
          "面 6 全归属、零未归属")
    check(not M.check_manifest(ma, pa), "G1：单壳 PASS")

    # 2) 两件拼在一个文件里：壳按最小面号排序 → shell_0001/0002 可预期
    two = tmp / "two.obj"
    txt_a = pa.read_text(encoding="utf-8").strip().splitlines()
    txt_b = pb.read_text(encoding="utf-8").strip().splitlines()
    nva = sum(1 for l in txt_a if l.startswith("v "))
    shift_b = []
    for l in txt_b:
        if l.startswith("f "):
            shift_b.append("f " + " ".join(str(int(i) + nva) for i in l.split()[1:]))
        elif l.startswith("v "):
            shift_b.append(l)
    two.write_text("\n".join(txt_a + shift_b) + "\n", encoding="utf-8")
    m2 = M.build_manifest(two)
    check([len(c["face_count"] and M.decode_runs(c["face_runs"])) for c in m2["components"]] == [6, 6],
          "两件合并文件 → 2 壳各 6 面")
    check(m2["components"][0]["component_id"] == "shell_0001"
          and M.decode_runs(m2["components"][0]["face_runs"])[0] == 0, "壳号按最小原始面号排序（确定性）")

    # 3) 确定性：同内容跑两次、以及先建别的文件再回来，输出必须逐字相同
    t1 = json.dumps(M.build_manifest(two), ensure_ascii=False, sort_keys=True)
    M.build_manifest(pb)
    t2 = json.dumps(M.build_manifest(two), ensure_ascii=False, sort_keys=True)
    check(t1 == t2, "同内容同输出（无全局状态、与运行顺序无关）")

    # 4) STALE：改了源文件，旧 manifest 必须被拒
    two.write_text(two.read_text(encoding="utf-8") + "v 99 99 99\n", encoding="utf-8")
    stale = M.check_manifest(m2, two)
    check(any(c == "STALE" for c, _ in stale), "源文件改动 → STALE（不静默绑定新网格）")

    # 5) 无重复 / 无越界 / 可逆：手工篡改 manifest
    def tamper(fn):
        m = json.loads(json.dumps(m2))
        fn(m)
        return M.check_manifest(m, None)

    def _dup(m):
        m["components"][1]["face_runs"] = [[5, 8]]

    def _oob(m):
        m["components"][1]["face_runs"] = [[6, 99]]

    def _rev(m):
        m["components"][1]["face_runs"] = [[12, 10]]

    def _cnt(m):
        m["components"][1]["face_count"] = 3

    def _sem(m):
        m["components"][0]["semantic"] = "waist_band"

    check(any(c == "DUPLICATE" for c, _ in tamper(_dup)), "面 5 被两壳认领 → DUPLICATE")
    check(any(c == "IN_RANGE" for c, _ in tamper(_oob)), "面号越界 → IN_RANGE")
    check(any(c == "REVERSIBILITY" for c, _ in tamper(_rev)), "区间倒序 [12,10] → REVERSIBILITY")
    check(any(c == "REVERSIBILITY" for c, _ in tamper(_cnt)), "face_count 与区间不符 → REVERSIBILITY")
    check(any(c == "SEMANTIC_INITIAL" for c, _ in tamper(_sem)), "擅自写语义 → SEMANTIC_INITIAL")

    # 6) 空面（'f' 之后没顶点）必须显式进 unassigned，不许静默消失
    gap = _box(tmp / "gap.obj", extra="f ")   # "f" + 空格才进 faces，空 idx = 空面
    mg = M.build_manifest(gap)
    probs = M.check_manifest(mg, gap)
    check(any(c == "COVERAGE" for c, _ in probs), "空面 → COVERAGE FAIL（未归属是违规，UNKNOWN 不是）")
    check(mg["coverage"]["unassigned_face_count"] >= 1, "空面被显式记账，不静默丢")

    # 7) CLI：--check 读 manifest，rc 反映 PASS/FAIL
    out = tmp / "m.json"
    rc_ok = M.main([str(pa), "--out", str(out)])
    check(rc_ok == 0 and out.exists(), "CLI 建 manifest + G1 PASS → rc 0")
    check(M.main([str(out), "--check"]) == 0, "CLI --check 同一份 → rc 0")
    rc_stale = M.main([str(two), "--out", str(tmp / "m2.json")])
    two.write_text(two.read_text(encoding="utf-8") + "v 88 88 88\n", encoding="utf-8")
    check(M.main([str(tmp / "m2.json"), "--check"]) == 1, "CLI --check 源文件已改 → rc 1")

    print(("\nPART MANIFEST：全部通过" if not bad else f"\nPART MANIFEST：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
