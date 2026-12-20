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
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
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

    # S-04 上方向轴：y 跨 1000mm、z 只跨 40mm 的模型，上方向必须是 y（五套生成源全 Y-up）
    tall = Path(tmp) / "tall.obj"
    tall.write_text("v 0 0 0\nv 0.4 0 0\nv 0.4 1 0\nv 0 1 0\n"
                    "f 1 2 3 4\n", encoding="utf-8")
    wide = Path(tmp) / "wide.obj"
    wide.write_text("v 0 0 0\nv 1 0 0\nv 1 0.02 0\nv 0 0.02 0\n"
                    "f 1 2 3 4\n", encoding="utf-8")
    t = PS.segment(tall, crease_deg=120.0, min_faces=1, focus=(0.0, 0.05))
    check(t["params"]["up_axis"] == "y", f"S-04 上方向轴取跨度最大轴（实得 {t['params']['up_axis']}）")
    check(t["focus"]["up_axis"] == "y" and abs(t["focus"]["up_mm"][1] - 50.0) < 1e-6,
          f"S-04 观察窗按上方向轴切（实得 {t['focus']['up_mm']} mm）")
    w = PS.segment(wide, crease_deg=120.0, min_faces=1, focus=(0.0, 0.5))
    check(w["params"]["up_axis"] == "x" and abs(w["focus"]["up_mm"][1] - 500.0) < 1e-6,
          f"S-04 换个朝向的模型不能被写死成 y（实得 {w['params']['up_axis']} / {w['focus']['up_mm']}）")

    # S-04b T-pose 横向开臂：x 跨度大于身高时，仍必须认出 y 是上方向（不能只看最大跨度）
    tpose = Path(tmp) / "tpose.obj"
    tpose.write_text("v -0.8 0 0\nv 0.8 0 0\nv 0.8 0 0.05\nv -0.8 0 0.05\n"
                     "v 0 1.0 0\nv 0 1.0 0.05\n"
                     "f 1 2 3 4\nf 5 2 3 6\n", encoding="utf-8")
    tp = PS.segment(tpose, crease_deg=120.0, min_faces=1)
    check(tp["params"]["up_axis"] == "y",
          f"S-04b 开臂宽 1.6m / 高 1.0m 仍判 y（实得 {tp['params']['up_axis']}）")
    au = tp["params"]["axis_audit"]
    check(au["inferred_up_axis"] == "y" and au["inferred_method"] == "min_plane_asymmetry"
          and au["vertical_extent_mm"] == 1000.0 and au["ground_coordinate_mm"] == 0.0,
          f"S-04b axis_audit 六字段（{au['inferred_method']} / {au['vertical_extent_mm']}mm / ground {au['ground_coordinate_mm']}）")

    # S-05 外观模式：两块相接、颜色不同的面，折角阈值放宽到 120° 也必须被颜色分成 2 块
    from PIL import Image
    tex = Path(tmp) / "two.png"
    im = Image.new("RGB", (64, 8), (200, 20, 20))
    for x in range(32, 64):
        for y in range(8):
            im.putpixel((x, y), (20, 20, 200))
    im.save(tex)
    col_obj = Path(tmp) / "colored.obj"
    col_obj.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 2 0 0\nv 2 1 0\n"
                       "vt 0.1 0.5\nvt 0.4 0.5\nvt 0.4 0.6\nvt 0.1 0.6\n"
                       "vt 0.6 0.5\nvt 0.9 0.5\nvt 0.9 0.6\nvt 0.6 0.6\n"
                       "f 1/1 2/2 3/3 4/4\nf 2/5 5/6 6/7 3/8\n", encoding="utf-8")
    ap = PS.segment(col_obj, crease_deg=120.0, min_faces=1, color={"texture": str(tex), "k": 2})
    check(len(ap["candidates"]) == 2, f"S-05 颜色不同的相接面切成 2 块（实得 {len(ap['candidates'])}）")
    check(ap["params"]["seam_source"] == "appearance", "S-05 params 标明缝源是外观")
    check(all(c["appearance_hex"] for c in ap["candidates"]), "S-05 每块带平均外观色，便于人复核")

    # S-06 颜色旁证：折角模式加 probe 时，块边界要能量出「多少长度同时是颜色边界」
    pr = PS.segment(col_obj, crease_deg=120.0, min_faces=1,
                    probe={"texture": str(tex), "k": 2})
    check(len(pr["candidates"]) == 1, "S-06 probe 不改变折角结果（仍是 1 块）")
    c0 = pr["candidates"][0]
    check(c0["boundary_on_color_edge_share"] is not None and len(c0["appearance_mix"] or {}) == 2,
          f"S-06 probe 给出颜色旁证（mix={c0['appearance_mix']}, share={c0['boundary_on_color_edge_share']}）")

    print(("\nPART SEG：全部通过" if not bad else f"\nPART SEG：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))