# AI生成
"""test_part_seg.py — 结构候选切分契约

证明三件事，别的都不管：
- S-01 折角就是边界：两张 90° 相接的四边形，40° 阈值下切成 2 块，120° 阈值下必须并成 1 块。
- S-02 面号忠实：候选里的面号回原始 OBJ 文本序，不多不少不重。
- S-03 碎片与占比自洽：小于 min-faces 的块进 fragments，remaining + candidates 覆盖全部面。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
import part_manifest as PM  # noqa: E402
import part_seg as PS  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

# 两张 90° 相接的四边形，共享边 (1,2)
OBJ = """v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
v 1 0 1
v 0 0 1
f 1 2 3 4
f 1 2 5 6
"""


def _w(tmp):
    p = Path(tmp) / "bent.obj"
    p.write_text(OBJ, encoding="utf-8")
    return p


def main() -> int:
    bad = []

    def check(cond, msg):
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    tmp = tempfile.mkdtemp(prefix="seg_")
    obj = _w(tmp)

    a = PS.segment(obj, crease_deg=40.0, min_faces=1)
    check(len(a["candidates"]) == 2, f"S-01 90° 折角在 40° 阈值下切 2 块（实得 {len(a['candidates'])}）")
    check(all(c["face_count"] == 1 for c in a["candidates"]), "S-01 每块各 1 面")
    b = PS.segment(obj, crease_deg=120.0, min_faces=1)
    check(len(b["candidates"]) == 1 and b["candidates"][0]["face_count"] == 2,
          "S-01 阈值抬到 120° 必须并成 1 块 2 面")

    got = sorted(PM.decode_runs(c["faces"]) for c in a["candidates"])
    check(got == [[0], [1]], f"S-02 候选面号 = 原始面号（{got}）")
    check(sum(c["face_count"] for c in a["candidates"]) + a["fragments"]["faces"] == a["faces"],
          "S-03 候选面数 + 碎片面数 = 全部面")

    c = PS.segment(obj, crease_deg=40.0, min_faces=2)
    check(len(c["candidates"]) == 0 and c["fragments"]["count"] == 2,
          "S-03 min_faces 抬高后两块都进碎片，不偷偷当候选")
    check(c["unknown_faces_left"] == 2, "S-03 unknown_faces_left = 未被候选认领的面")

    r1 = PS.segment(obj, crease_deg=40.0, min_faces=1)
    r2 = PS.segment(obj, crease_deg=40.0, min_faces=1)
    check(r1["candidates"] == r2["candidates"], "S-03 同输入同输出（确定性）")

    print(("\nPART SEG：全部通过" if not bad else f"\nPART SEG：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))