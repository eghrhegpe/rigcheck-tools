"""diagnostics/probes/criterion_probe.py — 判据方向与灵敏度的**受控扰动标定**（不碰真资产、不开 Blender）

为什么存在：`obj_diff` 的 `_METRICS` 给每条判据写死了 direction（+1 大=改善 / -1 大=恶化），
但这个正负号从来没有人验证过——它是人凭直觉填的常量。两件真实资产之间的差异**不带方向**
（今天实测 151/151 份对照都是不同变体），所以「改变后是变好还是变坏」无法从真实读数里
推出来。

唯一能定方向的实验是**受控扰动**：拿一个干净的合成网格，只做一件语义明确的事
（删一个面 → 边界边必然变多 = 变坏），再看判据怎么动。每条判据都该在自己的已知坏
扰动下亮 `worse=True`，在已知好的扰动下亮 False。这就是「基线」——不是资产之间的差，
而是**同一个体、已知方向的一步**。

顺带标定灵敏度：同一类扰动加大剂量（删 1/2/3/6 个面），看 Δ 是否单调——单调才说明
Δ 的大小能当严重度的排序依据。

    python _rigcheck/run.py raw criterion_probe -- --write

只读：在临时目录里造 .obj，读完即删。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(HERE))
from tools.geometry import obj_diff  # noqa: E402
from diagnostics.probes import obj_peek  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from proc_io import write_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源

REPORTS = reports_root()

ensure_utf8_stdio()


def _cube(ox: float = 0.0) -> tuple[list, list]:
    v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    v = [(x + ox, y, z) for x, y, z in v]
    f = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5),
         (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]
    return v, f


def _write(path: Path, v: list, f: list, uvs: list | None = None) -> str:
    lines = [f"v {x} {y} {z}" for x, y, z in v]
    if uvs:
        lines += [f"vt {u} {w}" for u, w in uvs]
    for fi in f:
        lines.append("f " + " ".join(f"{i}/{i}" if uvs else str(i) for i in fi))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


# (扰动名, 造法, 目标判据, 期望 worse)：期望值来自「这件事在语义上是不是变坏」
def _perturbations():
    v, f = _cube()
    yield ("删一个面（开口）", _write_vf(v, [x for i, x in enumerate(f) if i != 0]), "boundary_edges", True)
    yield ("翻一个面的绕向", _write_vf(v, [tuple(reversed(f[0]))] + f[1:]), "flip_edges", True)
    yield ("加一片鳍面（非流形）", _write_vf(v + [(2, 0, 0)], f + [(1, 2, 9)]), "nonmanifold_edges", True)
    yield ("复制顶点造裂缝", _write_vf(v + [v[0]], [(9, 4, 3, 2)] + f[1:]), "dup_verts", True)
    v2, f2 = _cube(3.0)
    yield ("拆成两块", _write_vf(v + v2, f + [(a + 8, b + 8, c + 8, d + 8) for a, b, c, d in f2]), "components", True)
    yield ("加一组 UV", _write_vf(v, f, [(0, 0)] * 8), "uv", False)
    # 薄片：一片开口平面（远离原点、不与立方体共点）。语义上是"碎薄片"，应算变坏。
    # `sheet_comps` 自 docs/1058 起按「最小主轴厚度 < 0.1mm」（PCA 最小特征值）认，
    # 与原点距离无关，所以远离原点也照样亮（旧口径「对原点体积≈0」在这里会报 0）。
    yield ("加一片开口薄片", _write_vf(v + [(2, 2, 2), (3, 2, 2), (2, 3, 2)],
                                 f + [(9, 10, 11)]), "sheet_comps", True)


def _write_vf(v, f, uvs=None):
    return ("vf", v, f, uvs)


class _Files:
    """把 (v, f, uv) 描述落成临时 obj，一个上下文一套目录。"""

    def __init__(self, td: Path):
        self.td = td

    def make(self, spec, name: str) -> str:
        _, v, f, uvs = spec
        return _write(self.td / f"{name}.obj", v, f, uvs)


def probe(td: Path) -> dict:
    base = _Files(td).make(_write_vf(*_cube()), "base")
    got = []
    for i, (label, spec, key, expect) in enumerate(_perturbations()):
        p = _Files(td).make(spec, f"p{i}")
        d = obj_diff.diff_json(base, p, judge_direction=True)
        m = {x["key"]: x for x in d["metrics"]}[key]
        got.append({"perturb": label, "key": key, "delta": m["delta"],
                    "worse": m["worse"], "expect_worse": expect,
                    "ok": bool(m["worse"]) == expect, "direction": m["direction"]})
    return {"rows": got}


def _grid_sheet(n: int = 4):
    """n×n 四边形平面片（开口）：去掉中心 k×k，洞的周长 = 4k。"""
    verts = [(i / n, j / n, 0.0) for j in range(n + 1) for i in range(n + 1)]
    def vid(i, j):
        return j * (n + 1) + i + 1
    faces = [(vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1))
             for j in range(n) for i in range(n)]
    return verts, faces


def ladder(td: Path) -> dict:
    """同一族扰动加剂量（中间挖 1×1 → 2×2 → 3×3 的洞）：Δ 必须随剂量单调增。

    非单调就说明 Δ 的大小不能当严重度排序依据——而「可排序」正是判定方向的前提。
    剂量必须落在同一族扰动上：先前的「删 1/2/3/6 个立方体面」把网格删空了，
    边界边归 0，那是测试写错，不是判据的问题（记在这里免得下次又踩）。
    """
    n = 6                              # 6×6 才放得下 3×3 的「内部」洞（4×4 的 3×3 会碰边）
    v, f = _grid_sheet(n)
    idx = [(i, j) for j in range(n) for i in range(n)]      # 与 _grid_sheet 的生成序一致
    base = _write(td / "l0.obj", v, f)
    steps = []
    for k in (1, 2, 3):
        i0 = (n - k) // 2
        hole = {(i, j) for j in range(i0, i0 + k) for i in range(i0, i0 + k)}
        keep = [q for (i, j), q in zip(idx, f) if (i, j) not in hole]
        p = _write(td / f"l{k}.obj", v, keep)
        m = {x["key"]: x for x in obj_diff.diff_json(base, p)["metrics"]}["boundary_edges"]
        steps.append({"holes": k, "quads_removed": len(hole), "delta": m["delta"]})
    mono = all(a["delta"] <= b["delta"] for a, b in zip(steps, steps[1:])) and steps[0]["delta"] > 0
    return {"steps": steps, "monotone": mono}


def translate(td: Path) -> dict:
    """同一片平面，只平移：判据不该变。`sheet_comps` 自 docs/1058 起与原点无关，应稳定。"""
    v, f = _cube()
    cases = {"过原点 z=0": [(5, 0, 0), (6, 0, 0), (5, 1, 0)],
             "平移 z+0.5": [(5, 0, 0.5), (6, 0, 0.5), (5, 1, 0.5)]}
    out = {}
    for i, (name, tri) in enumerate(cases.items()):
        p = _write(td / f"t{i}.obj", v + tri, f + [(9, 10, 11)])
        out[name] = obj_peek.peek(p)["sheet_comps"]
    vals = list(out.values())
    return {"cases": out, "stable": len(set(vals)) == 1}


def audit() -> dict:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        res = probe(tdp)
        res["ladder"] = ladder(tdp)
        res["translate"] = translate(tdp)
    bad = [r for r in res["rows"] if not r["ok"]]
    res["ok"] = not bad and res["ladder"]["monotone"] and res["translate"]["stable"]
    return res


def render(res: dict) -> str:
    out = ["== 判据方向标定（受控扰动） ==", "",
           f"  {'扰动（语义已知）':26}{'判据':20}{'Δ':>6}{'worse':>7}{'应':>4}  判定"]
    for r in res["rows"]:
        mark = "✓" if r["ok"] else "✗ 方向不符"
        out.append(f"  {r['perturb']:24}{r['key']:20}{r['delta']:+6}{str(r['worse']):>7}"
                   f"{str(r['expect_worse']):>6}  {mark}")
    bad = [r for r in res["rows"] if not r["ok"]]
    out.append("")
    out.append(("✓ 所有判据在已知坏扰动下都亮 worse，方向与语义一致"
                if not bad else
                f"× {len(bad)} 条判据方向与语义不符：" + "、".join(r["key"] for r in bad)))

    lad = res["ladder"]
    steps = " → ".join(f"{s['holes']}×{s['holes']}洞 Δ{s['delta']:+d}" for s in lad["steps"])
    out.append(f"  灵敏度阶梯 boundary_edges：{steps}  "
               + ("✓ 单调" if lad["monotone"] else "✗ 非单调（Δ 不能当严重度）"))

    tr = res["translate"]
    pairs = "；".join(f"{k}={v}" for k, v in tr["cases"].items())
    out.append(f"  平移不变性 sheet_comps：{pairs}  "
               + ("✓ 平移不敏感" if tr["stable"] else
                  "✗ 同一片平面只平移就改了结论（判据对平移敏感，不应发生，见 docs/1058）"))
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="判据方向/灵敏度受控扰动标定（只读，临时建 obj）")
    ap.add_argument("--write", action="store_true", help="写 checks/criterion_probe.json")
    a = ap.parse_args(argv)
    res = audit()
    print(render(res))
    if a.write:
        out = REPORTS / "checks" / "criterion_probe.json"
        write_json(out, res, indent=1)
        print(f"\n  → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
