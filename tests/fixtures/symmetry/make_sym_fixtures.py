# AI生成
"""make_sym_fixtures.py — 造「可判定」的左右不对称网格，用来检验 part_symmetry

    python3 tests/fixtures/symmetry/make_sym_fixtures.py

三份资产（单位 mm，Y-up，与真实生成源同向）：
  * sym.obj         两只镜像脚 + 两只镜像鞋面 → 真值：左右等量
  * asym_upper.obj  同上，但删掉右鞋面（模拟「一侧没生成出鞋面」）→ 真值：鞋面带不等量
  * asym_rot90.obj  同 asym_upper，但整体绕 Y 轴转 90°（左右轴变成 Z）→ 真值不变，
                    用来证明「左右轴不是写死的 x」

真值写在 labels.json 里，测试只比对这个文件，不读渲染、不读人工判断。
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent


def box(x0, x1, y0, y1, z0, z1):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(1, 2, 3, 4), (5, 8, 7, 6), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 8, 4), (4, 8, 5, 1)]
    return v, f


def merge(parts):
    verts, faces, off = [], [], 0
    for v, f in parts:
        verts += v
        faces += [tuple(i + off for i in face) for face in f]
        off += len(v)
    return verts, faces


def rot_y(v, deg=90.0):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(x * ca + z * sa, y, -x * sa + z * ca) for x, y, z in v]


def build(with_right_upper=True, rotate=0.0):
    parts = []
    # 两只脚：各 45×110×30mm（长在前，沿 Z），左右各偏 40mm
    parts.append(box(-70, -25, 0, 30, -55, 55))     # 左脚
    parts.append(box(25, 70, 0, 30, -55, 55))       # 右脚
    # 鞋底：比脚略大，10mm 厚
    parts.append(box(-75, -20, 0, 10, -60, 60))
    parts.append(box(20, 75, 0, 10, -60, 60))
    # 鞋面：15–45mm，只包住脚背（厚度 12mm 壳）
    parts.append(box(-78, -18, 15, 45, -58, 58))
    if with_right_upper:
        parts.append(box(18, 78, 15, 45, -58, 58))
    v, f = merge(parts)
    if rotate:
        v = rot_y(v, rotate)
    return v, f


def build_equiv_area():
    """等周长不等形：左右两侧侧面积相同（周长都 240mm），但俯视形状一个细长一个方正。
    面积判据会判 OK，形状判据必须判 FLAG——这是「面积相等 ≠ 形状相同」的最小证明。
    """
    parts = [
        box(-60, -40, 10, 60, -50, 50),   # 左：20×100，周长 240
        box(40, 100, 10, 60, -30, 30),    # 右：60×60，周长 240
    ]
    return merge(parts)


def build_one_side():
    """只有一侧有几何：用来检验脚本不会崩，且不会把「没东西可比」报成「对称」。"""
    return merge([box(40, 100, 0, 60, -30, 30)])


def build_ambiguous():
    """左右与前后跨度几乎相等（80×79）：轴推断应返回 INDETERMINATE_AXIS，不许强行选。"""
    return merge([box(-80, 0, 0, 60, -79, 0)])


def write_obj(path, verts, faces):
    with open(path, "w", encoding="utf-8") as fh:
        for x, y, z in verts:
            fh.write(f"v {x/1000.0:.6f} {y/1000.0:.6f} {z/1000.0:.6f}\n")
        for face in faces:
            fh.write("f " + " ".join(str(i) for i in face) + "\n")


def main():
    cases = {
        "sym.obj": build(True, 0.0),
        "asym_upper.obj": build(False, 0.0),
        "asym_rot90.obj": build(False, 90.0),
        "asym_equiv_area.obj": build_equiv_area(),
        "one_side.obj": build_one_side(),
        "ambiguous_axis.obj": build_ambiguous(),
    }
    for name, (v, f) in cases.items():
        write_obj(HERE / name, v, f)
        print(name, len(v), "verts", len(f), "faces")
    labels = {
        "note": "真值只描述几何。SCREEN_* 只表示筛查结论，不给语义、不代表对称已确认。",
        "sym.obj": {"verdict": "SCREEN_PASS", "flagged_bands_mm": []},
        "asym_upper.obj": {"verdict": "SCREEN_FLAG", "flagged_bands_mm": [[15, 45]]},
        "asym_rot90.obj": {"verdict": "SCREEN_FLAG", "flagged_bands_mm": [[15, 45]],
                           "side_axis": "z"},
        "asym_equiv_area.obj": {"verdict": "SCREEN_FLAG", "flagged_bands_mm": [[15, 45]],
                                "why": "两侧侧面积相同、形状不同：面积 delta 应小，形状远点应大"},
        "one_side.obj": {"verdict": "SCREEN_FLAG", "flagged_bands_mm": []},
        "ambiguous_axis.obj": {"verdict": "SCREEN_INDETERMINATE", "flagged_bands_mm": [],
                               "side_axis": None,
                               "why": "左右/前后跨度 80 vs 79，差 1.3% <5%，不许强猜轴"},
        "bands": [[0, 15], [15, 30], [30, 45], [45, 60]],
    }
    (HERE / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("labels.json 已写")


if __name__ == "__main__":
    main()