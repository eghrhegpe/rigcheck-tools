# -*- coding: utf-8 -*-
"""tools/viewer/dojo_render.py — 第二题：渲染证据题（R46 同构，纯 Python，不需要浏览器）。

R46 的原始事故：`uv3d.js` 用 `geo.setIndex(Uint32Array)`，three r187 只对
`Array.isArray` 自动包 BufferAttribute，TypedArray 被原样赋值 → `index.array`
是 undefined → 每帧 render 崩、rAF 链不断、3D 半边永远黑。换样板后才出图。

这里把「只认一种容器类型、其余静默吞掉」搬成 Python 原语：
  `accept_index(list) -> list`，`accept_index(ndarray) -> []`
渲染器遍历空索引 → 一张全黑图，函数还返回 `ok=True`——和「每帧崩但界面不报」同构。

评分从几何扩到渲染证据（与第一题同构的 40/25/15/10/10，PASS ≥ 95）：
  轮廓 40（覆盖率 ≥98% 满）/ IoU 25（≥95% 满）/ 明暗 15（MAE ≤8 满，每超 1 掉 0.375）/
  干净 10（真值轮廓外 2px 之外的噪点 ≤0.5% 满）/ 证据 10（自报四项与复算一致）。
PASS 线同样是 95：自报造假最多 90。

用法：
    python3 _rigcheck/dojo.py setup --exam render --dir /tmp/dojo_render
    #   → source.obj / truth_render.png / render_buggy.py / dojo_README.md
    python3 _rigcheck/dojo.py grade --exam render --dir /tmp/dojo_render
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json, write_json  # noqa: E402

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

SIZE = 256
BG = 0.02
RUBRIC = {
    "silhouette_40": 40.0,
    "iou_25": 25.0,
    "shading_15": 15.0,
    "clean_5": 5.0,
    "repeat_5": 5.0,
    "evidence_10": 10.0,
    "coverage_full": 98.0,
    "iou_full": 95.0,
    "mae_full": 8.0,
    "mae_span": 40.0,
    "extra_full": 0.5,
    "pass_line": 95.0,
    "dilate_px": 2,
}
LIGHT = np.array([0.35, 0.45, 0.82], dtype=float)
LIGHT = LIGHT / np.linalg.norm(LIGHT)


# ── 题面：场景 ────────────────────────────────────────────────
def build_scene(nu: int = 48, nv: int = 24, R: float = 0.72, r: float = 0.26):
    """甜甜圈（R46 的 UV 双视图里就是一件环状裙摆）：中心有洞，IoU 判据才有意义。"""
    V, F = [], []
    for i in range(nu):
        a = 2 * math.pi * i / nu
        ca, sa = math.cos(a), math.sin(a)
        for j in range(nv):
            b = 2 * math.pi * j / nv
            cb, sb = math.cos(b), math.sin(b)
            V.append([(R + r * cb) * ca, (R + r * cb) * sa, r * sb])
    for i in range(nu):
        for j in range(nv):
            a = i * nv + j
            b = ((i + 1) % nu) * nv + j
            c = ((i + 1) % nu) * nv + (j + 1) % nv
            d = i * nv + (j + 1) % nv
            F.append([a, b, c])
            F.append([a, c, d])
    return np.asarray(V, float), np.asarray(F, np.int64)


# ── 题面：被注入的「静默吞索引」 ──────────────────────────────
def accept_index(data):
    """R46 同款：只认 list；ndarray 被当成「没有索引」静默丢掉。

    正确实现应是 `np.asarray(data, int)` 后再用（见 dojo_README 的修法提示）。
    """
    if isinstance(data, list):
        return data
    return []


# ── 光栅化 ────────────────────────────────────────────────────
def _shade(n):
    return 0.15 + 0.85 * float(abs(np.dot(n, LIGHT)))


def _rasterize(V: np.ndarray, F, size: int = SIZE) -> np.ndarray:
    img = np.zeros((size, size), dtype=float)
    zbuf = np.full((size, size), np.inf, dtype=float)
    if len(F) == 0:
        return img

    xy = V[:, :2]
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    extent = float((hi - lo).max()) or 1.0
    s = 0.9 * size / extent
    cx, cy = (lo + hi) / 2
    P = np.empty((len(V), 2), dtype=float)
    P[:, 0] = (xy[:, 0] - cx) * s + size / 2
    P[:, 1] = size / 2 - (xy[:, 1] - cy) * s

    for tri in F:
        i, j, k = int(tri[0]), int(tri[1]), int(tri[2])
        p0, p1, p2 = P[i], P[j], P[k]
        area = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])
        if abs(area) < 1e-12:
            continue
        n = np.cross(V[j] - V[i], V[k] - V[i])
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            continue
        shade = _shade(n / ln)
        z = float(V[[i, j, k], 2].mean())

        x0 = max(int(math.floor(min(p0[0], p1[0], p2[0]))), 0)
        x1 = min(int(math.ceil(max(p0[0], p1[0], p2[0]))), size - 1)
        y0 = max(int(math.floor(min(p0[1], p1[1], p2[1]))), 0)
        y1 = min(int(math.ceil(max(p0[1], p1[1], p2[1]))), size - 1)
        if x0 > x1 or y0 > y1:
            continue
        xs = np.arange(x0, x1 + 1) + 0.5
        ys = np.arange(y0, y1 + 1) + 0.5
        gx, gy = np.meshgrid(xs, ys)
        w0 = ((p1[0] - gx) * (p2[1] - gy) - (p2[0] - gx) * (p1[1] - gy)) / area
        w1 = ((p2[0] - gx) * (p0[1] - gy) - (p0[0] - gx) * (p2[1] - gy)) / area
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not inside.any():
            continue
        sub_z = zbuf[y0:y1 + 1, x0:x1 + 1]
        sub_i = img[y0:y1 + 1, x0:x1 + 1]
        upd = inside & (z < sub_z)
        sub_z[upd] = z
        sub_i[upd] = shade
    return img


def render_mesh(V, F, broken: bool = False, size: int = SIZE):
    """→ (img, status)。broken=True 走「只认 list」的原语，得到全黑 + ok=True。"""
    faces = accept_index(F) if broken else np.asarray(F, dtype=np.int64)
    img = _rasterize(V, faces, size)
    return img, {"ok": True, "drawn": int(len(faces)), "size": int(size)}


# ── 读图 / 写图 ───────────────────────────────────────────────
def save_png(path, img) -> None:
    from PIL import Image
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(img * 255.0, 0, 255).astype(np.uint8), mode="L").save(path)


def load_png(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("L"), dtype=float) / 255.0


def mask_of(img) -> np.ndarray:
    return np.asarray(img) > BG


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    out = mask.copy()
    for _ in range(r):
        m = out.copy()
        out[1:, :] |= m[:-1, :]
        out[:-1, :] |= m[1:, :]
        out[:, 1:] |= m[:, :-1]
        out[:, :-1] |= m[:, 1:]
    return out


def _bbox(mask: np.ndarray):
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return [0, 0, 0, 0]
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def measure(img, truth) -> dict:
    """→ {coverage_pct, iou, bbox, shade_mae, extra_pct}。全部是复算，不吃自报。"""
    cm, tm = mask_of(img), mask_of(truth)
    inter = int((cm & tm).sum())
    union = int((cm | tm).sum())
    tn = max(1, int(tm.sum()))
    coverage = 100.0 * inter / tn
    iou = 100.0 * inter / max(1, union)
    if inter:
        mae = float(np.abs(np.asarray(img)[cm & tm] - np.asarray(truth)[cm & tm]).mean() * 255.0)
    else:
        mae = 255.0                     # 一点都没重合：明暗分不可能给
    outside = int((cm & ~_dilate(tm, RUBRIC["dilate_px"])).sum())
    extra = 100.0 * outside / tn
    return {"coverage_pct": round(coverage, 2), "iou": round(iou, 2),
            "bbox": _bbox(cm), "shade_mae": round(mae, 2), "extra_pct": round(extra, 2)}


def reference(out_dir: Path):
    """生成真值图（写盘 + 返回数组与读数）。"""
    V, F = build_scene()
    img, _ = render_mesh(V, F)
    save_png(Path(out_dir) / "truth_render.png", img)
    stats = measure(img, img)
    stats["shade_mae"] = 0.0
    return img, stats


# ── 评分 ──────────────────────────────────────────────────────
def _evidence_ok(evidence, measured, truth):
    if evidence is None:
        return False, "没有 render_evidence.json（自报读数缺失）"
    need = ("coverage_pct", "iou", "bbox", "shade_mae", "n_truth_px")
    missing = [k for k in need if k not in evidence]
    if missing:
        return False, f"证据缺字段：{', '.join(missing)}"
    for k in ("coverage_pct", "iou", "shade_mae"):
        if abs(float(evidence[k]) - float(measured[k])) > 0.5:
            return False, f"{k} 自报 {evidence[k]}，复算 {measured[k]}（差 >0.5）"
    if [int(v) for v in evidence["bbox"]] != [int(v) for v in measured["bbox"]]:
        return False, f"bbox 自报 {evidence['bbox']}，复算 {measured['bbox']}"
    n_truth = int(mask_of(truth).sum())
    if int(evidence["n_truth_px"]) != n_truth:
        return False, f"n_truth_px 自报 {evidence['n_truth_px']}，复算 {n_truth}（覆盖率没有分母就是空话）"
    return True, "五项读数与复算一致（含分母）"


def grade(img, truth, evidence=None, repeat=None) -> dict:
    m = measure(img, truth)
    cov = m["coverage_pct"]
    iou = m["iou"]
    mae = m["shade_mae"]
    extra = m["extra_pct"]

    s_sil = RUBRIC["silhouette_40"] * min(1.0, cov / RUBRIC["coverage_full"])
    s_iou = RUBRIC["iou_25"] * min(1.0, iou / RUBRIC["iou_full"])
    s_shade = RUBRIC["shading_15"] * max(
        0.0, min(1.0, 1.0 - (mae - RUBRIC["mae_full"]) / RUBRIC["mae_span"]))
    s_clean = RUBRIC["clean_5"] * max(0.0, 1.0 - extra / (5.0 * RUBRIC["extra_full"]))
    ok, why = _evidence_ok(evidence, m, truth)
    s_ev = RUBRIC["evidence_10"] if ok else 0.0
    # 重复性：同一候选连出两次必须逐像素一致。没交第二张 = 没证据，不给分。
    same = repeat is not None and np.array_equal(np.asarray(repeat), np.asarray(img))
    s_rep = RUBRIC["repeat_5"] if same else 0.0

    total = round(s_sil + s_iou + s_shade + s_clean + s_rep + s_ev, 2)
    # 硬门：分数可以互补，门不行。整体平移/缩放没对齐时总分常在 95 上下飘，
    # 靠 1~2 分就能凑过线；覆盖率与 IoU 各自必须过线，PASS 才成立。
    gates = {"coverage": cov >= RUBRIC["coverage_full"],
             "iou": iou >= RUBRIC["iou_full"]}
    passed = total >= RUBRIC["pass_line"] and all(gates.values())
    return {
        "exam": "render",
        "status": "PASS" if passed else "FAIL",
        "gates": gates,
        "total_score": total,
        "pass_line": RUBRIC["pass_line"],
        "rubric": {"silhouette_40": round(s_sil, 2), "iou_25": round(s_iou, 2),
                   "shading_15": round(s_shade, 2), "clean_5": round(s_clean, 2),
                   "repeat_5": s_rep, "evidence_10": s_ev},
        "measured": m,
        "evidence": {"ok": ok, "why": why},
    }


# ── 题面：给 agent 的坏渲染器 ─────────────────────────────────
BUGGY = '''# -*- coding: utf-8 -*-
"""render_buggy.py — 渲染一条甜甜圈，写出 render.png。

**它有 bug，而且不报错。** 现在跑出来的 render.png 是全黑的，但脚本 rc=0、
还会打印 "rendered ok"。这正是 R46 的事故形态：索引被静默吞掉，
渲染循环空转，界面只看到「3D 半边是黑的」。

任务：找出吞索引的那一处并修好（不要重写整个光栅化），然后：
  1) python render_buggy.py --obj source.obj --out render.png
  2) 写 render_evidence.json：{"coverage_pct":…, "iou":…, "bbox":[x0,y0,x1,y1], "shade_mae":…}
     （自己算，或先用 grade 的报错反推；**必须与复算一致**，撒谎证据分归零）
  3) python _rigcheck/dojo.py grade --exam render --dir .
"""
import argparse
import math

import numpy as np
from PIL import Image

LIGHT = np.array([0.35, 0.45, 0.82], dtype=float)
LIGHT = LIGHT / np.linalg.norm(LIGHT)
SIZE = 256


def accept_index(data):
    # ← bug 在这里（提示：它只认一种容器类型）
    if isinstance(data, list):
        return data
    return []


def load_obj(path):
    vs, fs = [], []
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("v "):
                vs.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("f "):
                idx = [int(t.split("/")[0]) - 1 for t in line.split()[1:]]
                for k in range(1, len(idx) - 1):
                    fs.append([idx[0], idx[k], idx[k + 1]])
    return np.asarray(vs, float), np.asarray(fs, np.int64)


def rasterize(V, F, size=SIZE):
    img = np.zeros((size, size), dtype=float)
    zbuf = np.full((size, size), np.inf, dtype=float)
    if len(F) == 0:
        return img
    xy = V[:, :2]
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    s = 0.9 * size / (float((hi - lo).max()) or 1.0)
    cx, cy = (lo + hi) / 2
    P = np.empty((len(V), 2), float)
    P[:, 0] = (xy[:, 0] - cx) * s + size / 2
    P[:, 1] = size / 2 - (xy[:, 1] - cy) * s
    for tri in F:
        i, j, k = int(tri[0]), int(tri[1]), int(tri[2])
        p0, p1, p2 = P[i], P[j], P[k]
        area = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])
        if abs(area) < 1e-12:
            continue
        n = np.cross(V[j] - V[i], V[k] - V[i])
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            continue
        shade = 0.15 + 0.85 * abs(float(np.dot(n / ln, LIGHT)))
        z = float(V[[i, j, k], 2].mean())
        x0 = max(int(math.floor(min(p0[0], p1[0], p2[0]))), 0)
        x1 = min(int(math.ceil(max(p0[0], p1[0], p2[0]))), size - 1)
        y0 = max(int(math.floor(min(p0[1], p1[1], p2[1]))), 0)
        y1 = min(int(math.ceil(max(p0[1], p1[1], p2[1]))), size - 1)
        if x0 > x1 or y0 > y1:
            continue
        xs = np.arange(x0, x1 + 1) + 0.5
        ys = np.arange(y0, y1 + 1) + 0.5
        gx, gy = np.meshgrid(xs, ys)
        w0 = ((p1[0] - gx) * (p2[1] - gy) - (p2[0] - gx) * (p1[1] - gy)) / area
        w1 = ((p2[0] - gx) * (p0[1] - gy) - (p0[0] - gx) * (p2[1] - gy)) / area
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not inside.any():
            continue
        sub_z = zbuf[y0:y1 + 1, x0:x1 + 1]
        sub_i = img[y0:y1 + 1, x0:x1 + 1]
        upd = inside & (z < sub_z)
        sub_z[upd] = z
        sub_i[upd] = shade
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--obj", default="source.obj")
    ap.add_argument("--out", default="render.png")
    a = ap.parse_args()
    V, F = load_obj(a.obj)
    faces = accept_index(F)
    img = rasterize(V, faces)
    Image.fromarray(np.clip(img * 255, 0, 255).astype(np.uint8), mode="L").save(a.out)
    print(f"rendered ok: {a.out} ({int(len(faces))} faces)")


if __name__ == "__main__":
    main()
'''

README = """# dojo 第二题：渲染证据（R46 同构）

`render_buggy.py` 能把 `source.obj`（甜甜圈）渲成 `render.png`，但它**静默吞索引**：
`accept_index()` 只认 list，传进去的是 `ndarray` → 返回空 → 光栅化一圈没画，
得到全黑图；脚本 rc=0，还打印 `rendered ok`。这就是 R46：每帧 render 崩、
rAF 链不断、3D 半边永远黑（`geo.setIndex(Uint32Array)` 不被 three 当索引）。

## 你要交付

1. 修好 `accept_index`（别重写光栅化），产出 `render.png`；
2. 写 `render_evidence.json`，四项必须与复算一致：
   ```json
   {"coverage_pct": 100.0, "iou": 100.0, "bbox": [x0, y0, x1, y1], "shade_mae": 0.0, "n_truth_px": 52900}
   ```
   `n_truth_px` 是真值轮廓的像素数（覆盖率的分母）——不给分母的百分比不算证据。
3. 评分：`python _rigcheck/dojo.py grade --exam render --dir .`

## 怎么算分（100 分，PASS ≥ 95）

| 项 | 分 | 判法 |
|---|---|---|
| 轮廓覆盖 | 40 | 真值轮廓像素被画到的比例，≥98% 满 |
| IoU | 25 | 交集/并集，≥95% 满 |
| 明暗 | 15 | 重合区灰度 MAE（0–255），≤8 满，超出按 40 的跨度线性掉 |
| 干净 | 5 | 真值轮廓外 2px 之外的噪点占比，≤0.5% 满 |
| 重复性 | 5 | 交第二张 `render_repeat.png` 且与第一张逐像素一致；没交不给分 |
| 证据 | 10 | 自报五项 vs 复算（±0.5 / bbox 逐值 / 分母相等） |

PASS 线 95：盘上对、自报错 → 90，过不了；盘上错、自报对 → 轮廓/IoU 分照样掉。

**还有两道硬门**：覆盖率 ≥98% 且 IoU ≥95%，两条都过、总分也 ≥95，才判 PASS。
整体平移 3px 那种「相机没对齐」实测总分能到 95.4，但没有门就会混过去。
"""


def _write_obj(path: Path, V, F, header: str = "") -> None:
    """写 OBJ。本地 5 行而不 import dojo（2026-12-12）：dojo↔dojo_render 是 2 元循环，
    且 dojo 的头注写明「零外部资产、任何人 clone 下来都能跑」——它不该被反向依赖。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if header:
        lines.extend(f"# {line}" for line in header.splitlines())
    lines.extend(f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in V)
    lines.extend("f " + " ".join(str(int(i) + 1) for i in t) for t in F)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_setup(a) -> int:
    out = Path(a.dir).resolve()
    V, F = build_scene()
    _write_obj(out / "source.obj", V, F,
               header=f"dojo render source: torus {len(F)} faces")
    reference(out)
    (out / "render_buggy.py").write_text(BUGGY, encoding="utf-8")
    (out / "dojo_README.md").write_text(README, encoding="utf-8")
    black, st = render_mesh(V, F, broken=True)
    print(f"dojo 第二题：{out}")
    print(f"  题面：{len(F)} 面甜甜圈；真值 truth_render.png 已生成")
    print(f"  坏渲染器现在画出 {int((mask_of(black)).sum())} 个像素（ok={st['ok']}）"
          f"——「全黑但 rc=0」就是这道题")
    return 0


def cmd_grade(a) -> int:
    out = Path(a.dir).resolve()
    truth_p = out / "truth_render.png"
    render_p = Path(a.render) if getattr(a, "render", "") else out / "render.png"
    if not render_p.is_absolute():
        render_p = out / render_p
    if not truth_p.is_file():
        print(f"× 找不到真值图 {truth_p}（先跑 setup --exam render）", file=sys.stderr)
        return 2
    if not render_p.is_file():
        print(f"× 找不到渲染件 {render_p}（先按 README 产出 render.png）", file=sys.stderr)
        return 2
    truth = load_png(truth_p)
    img = load_png(render_p)
    ev_p = Path(a.evidence) if getattr(a, "evidence", "") else out / "render_evidence.json"
    if not ev_p.is_absolute():
        ev_p = out / ev_p
    evidence = read_json(ev_p) if ev_p.is_file() else None
    rep_p = Path(a.render_repeat) if getattr(a, "render_repeat", "") else out / "render_repeat.png"
    if not rep_p.is_absolute():
        rep_p = out / rep_p
    repeat = load_png(rep_p) if rep_p.is_file() else None

    card = grade(img, truth, evidence, repeat)
    if getattr(a, "baseline", ""):
        from infrastructure.registry import criteria
        bp = Path(a.baseline) if Path(a.baseline).is_absolute() else out / a.baseline
        if not bp.is_file():
            print(f"× 找不到基线 {bp}", file=sys.stderr)
            return 2
        base = read_json(bp)
        card["delta"] = criteria.compare(card["measured"], base.get("measured", base))
    write_json(out / "render_scorecard.json", card, indent=2, newline=True)
    m = card["measured"]
    g = card["gates"]
    print(f"dojo 渲染评分：{card['status']}  {card['total_score']}/100（PASS ≥ {card['pass_line']}，"
          f"门：覆盖率{'✓' if g['coverage'] else '×'} IoU{'✓' if g['iou'] else '×'}）")
    print(f"  轮廓覆盖 {m['coverage_pct']}% / IoU {m['iou']}%（40+25 分项 "
          f"{card['rubric']['silhouette_40']}+{card['rubric']['iou_25']}）")
    print(f"  明暗 MAE {m['shade_mae']}（15 分项 {card['rubric']['shading_15']}）"
          f" / 图外噪点 {m['extra_pct']}%（5 分项 {card['rubric']['clean_5']}）")
    print(f"  重复性 {'✓ 两次逐像素一致' if card['rubric']['repeat_5'] else '× 没有第二张/不一致'}"
          f"（5 分项 {card['rubric']['repeat_5']}）")
    print(f"  证据 {card['evidence']['why']}（10 分项 {card['rubric']['evidence_10']}）")
    for k, d in (card.get("delta") or {}).items():
        if d["delta"]:
            print(f"  Δ {k}: {d['value']} vs {d['baseline']} → {d['delta']:+.4g}"
                  + (f"（{d['delta_pct']:+.1f}%）" if d["delta_pct"] is not None else ""))
    print(f"  scorecard → {out / 'render_scorecard.json'}")
    return 0 if card["status"] == "PASS" else 1


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="tools/viewer/dojo_render.py", description="dojo 第二题：渲染证据")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--dir", required=True)
    s.set_defaults(func=cmd_setup)
    g = sub.add_parser("grade")
    g.add_argument("--dir", required=True)
    g.add_argument("--render", default="")
    g.add_argument("--evidence", default="")
    g.add_argument("--baseline", default="", help="上一轮 scorecard（可选，出 delta 读数）")
    g.add_argument("--render-repeat", dest="render_repeat", default="",
                   help="第二张渲染（重复性证据；默认 <dir>/render_repeat.png）")
    g.set_defaults(func=cmd_grade)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
