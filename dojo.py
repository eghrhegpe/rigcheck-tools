# -*- coding: utf-8 -*-
"""dojo.py — 资产修模练习场：程序化缺陷件 + 100 分制自动评分（对标 hello-3dneko 的 dojo）。

为什么要有：`_rigcheck` 有一整套「判」的工具（闸、台账、VRT），但缺一件东西——
**把「修得怎么样」变成一个可对比的分数**。没有分数，就只能说「这批过了/没过」，
说不了「这次比上次好多少」「A 方案和 B 方案谁强」。

考什么（与我们的质检口径一致，不是另起一套）：
  ① 缺陷清除 40：truth 里标定的缺陷面位置，候选件上还在不在（容差 0.05）；
  ② 保留 25：外裙等「必须留住」的面，候选件里还在不在（容差 0.05）；
  ③ 浮岛 15：壳体数是否等于真值（多一个扣 5）；
  ④ 干净 10：零面积/重复顶点的退化面，每处扣 2；
  ⑤ 证据 10：候选件自报的四个读数必须与复算一致（±0.5 / 整数相等）。

**证据分是为了防「假绿」**：自报 100 分而盘上没修，第⑤项直接归零；
PASS 线定在 95（不是 90）——撒谎的人最多拿 90，永远过不了。
这也是我们「证据信封」思路在评分上的落地：分数必须能被第二个人复算出来。

用法（真源是 OBJ，纯 Python，不依赖 Blender，CI 里可跑）：
    python3 _rigcheck/dojo.py setup --dir /tmp/dojo_skirt
    #    → source.obj（带内囊缺陷）/ truth.json / dojo_README.md
    #    agent 把 source.obj 修成 candidate.obj，并写 dojo_evidence.json
    python3 _rigcheck/dojo.py grade --dir /tmp/dojo_skirt --candidate candidate.obj
    #    → dojo_scorecard.json；PASS≥95 rc=0，FAIL rc=1，缺件/用法错 rc=2

设计取舍：
- 缺陷件是**程序化**的（圆柱裙 + 内囊球 + 两根连接面），没有外部资产，任何人 clone 下来都能跑；
- 判据只读几何，不读材质/贴图——与「先判形，再判色」的既有分层一致；
- 容差与扣分档写死在 `RUBRIC` 里，改口径必须同时改测试（tests/test_dojo.py）。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

RUBRIC = {
    "defect_full_pct": 0.98,     # 缺陷清除率到此值拿满 40
    "keep_full_pct": 0.95,       # 保留率到此值拿满 25
    "score_defect": 40.0,
    "score_keep": 25.0,
    "score_islands": 15.0,
    "score_clean": 10.0,
    "score_evidence": 10.0,
    "pass_line": 95.0,
    "island_penalty": 5.0,
    "degenerate_penalty": 2.0,
    "match_tol": 0.05,           # 面心距 ≤ 此值算「同一处」
}

SKIRT_SEG = 48
SKIRT_R = 1.0
SKIRT_RINGS = (0.0, 0.5, 1.0, 1.5, 2.0)


# ── 几何：写 / 读 ──────────────────────────────────────────────
def write_obj(path: Path, V, F, header: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if header:
        lines.extend(f"# {line}" for line in header.splitlines())
    lines.extend(f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in V)
    lines.extend("f " + " ".join(str(int(i) + 1) for i in t) for t in F)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _skirt():
    """开口圆柱侧壁：48 段 × 4 环带，384 个三角面。"""
    V, F = [], []
    for z in SKIRT_RINGS:
        for s in range(SKIRT_SEG):
            a = 2 * math.pi * s / SKIRT_SEG
            V.append([SKIRT_R * math.cos(a), SKIRT_R * math.sin(a), z])
    for r in range(len(SKIRT_RINGS) - 1):
        for s in range(SKIRT_SEG):
            s1 = (s + 1) % SKIRT_SEG
            a, b = r * SKIRT_SEG + s, r * SKIRT_SEG + s1
            c, d = (r + 1) * SKIRT_SEG + s1, (r + 1) * SKIRT_SEG + s
            F.append([a, b, c])
            F.append([a, c, d])
    return np.asarray(V, float), np.asarray(F, np.int64)


def _sphere(cx, cy, cz, r, lon=12, lat=4):
    """经纬球（北极 + 3 圈 + 南极）：12×(2+2×(lat-1)) = 72 个三角面。"""
    V = [[cx, cy, cz + r]]
    for i in range(1, lat):
        phi = math.pi * i / lat
        z = cz + r * math.cos(phi)
        rr = r * math.sin(phi)
        for j in range(lon):
            t = 2 * math.pi * j / lon
            V.append([cx + rr * math.cos(t), cy + rr * math.sin(t), z])
    V.append([cx, cy, cz - r])
    F = []
    ring = lambda i, j: 1 + (i - 1) * lon + (j % lon)
    north, south = 0, len(V) - 1
    for j in range(lon):
        F.append([north, ring(1, j), ring(1, j + 1)])
        F.append([south, ring(lat - 1, j + 1), ring(lat - 1, j)])
    for i in range(1, lat - 1):
        for j in range(lon):
            a, b = ring(i, j), ring(i, j + 1)
            c, d = ring(i + 1, j + 1), ring(i + 1, j)
            F.append([a, b, c])
            F.append([a, c, d])
    return np.asarray(V, float), np.asarray(F, np.int64)


def build_source():
    """→ (V, F, truth)。truth 里的面号是**全局面号**（写进 truth.json 才有意义）。"""
    sv, sf = _skirt()
    pv, pf = _sphere(0.0, 0.0, 1.0, 0.35)
    pf = pf + len(sv)
    V = np.vstack([sv, pv])

    # 两根连接面：把内囊「挂」在外裙顶环上——是连通的，所以浮岛判据抓不到它，
    # 只有「位置在内囊区域」这条判据能抓（这正是要考的：会连不等于对）。
    top0 = (len(SKIRT_RINGS) - 1) * SKIRT_SEG
    a, b = top0, top0 + 1
    c = pf[0][0]
    connectors = np.array([[a, b, c], [b, top0 + 2, c]], dtype=np.int64)
    F = np.vstack([sf, pf, connectors])

    defect = list(range(len(sf), len(sf) + len(pf) + len(connectors)))
    keep = list(range(0, len(sf)))
    truth = {
        "kind": "skirt-inner-pouch",
        "note": "外裙是开口圆柱（384 面）；内囊球 72 面 + 2 根连接面是缺陷（跑到裙内、朝向反）",
        "faces_total": int(len(F)),
        "defect_faces": [int(i) for i in defect],
        "keep_faces": [int(i) for i in keep],
        "expected_shells": 1,
    }
    return V, F, truth


# ── 几何：判据 ────────────────────────────────────────────────
def face_centroids(V, F):
    return V[F].mean(axis=1) if len(F) else np.zeros((0, 3))


def _present(target_c, cand_c, tol):
    """target 里每个面心，在候选里有没有落点（最近距离 ≤ tol）。→ bool 数组"""
    if len(cand_c) == 0:
        return np.zeros(len(target_c), dtype=bool)
    out = np.zeros(len(target_c), dtype=bool)
    chunk = 256
    for i in range(0, len(target_c), chunk):
        d = np.linalg.norm(target_c[i:i + chunk, None, :] - cand_c[None, :, :], axis=2)
        out[i:i + chunk] = d.min(axis=1) <= tol
    return out


def degenerate_faces(V, F):
    """零面积（<1e-10）或重复顶点索引的面数。"""
    bad = 0
    for t in F:
        i, j, k = int(t[0]), int(t[1]), int(t[2])
        if i == j or j == k or i == k:
            bad += 1
            continue
        if 0.5 * np.linalg.norm(np.cross(V[j] - V[i], V[k] - V[i])) < 1e-10:
            bad += 1
    return bad


def count_shells(V, F):
    """壳数（量化到 1e-4 的坐标键上做面→顶点连通）。只有计数，E1。

    口径保住两件事：① 键是 `np.round(V, 4)` 后的坐标（先焊后连通）；② 只数**有面的**
    连通块——孤立顶点不被算成壳（旧实现只从 `F` 里的首顶点取根）。
    """
    from core.topo import components
    if not len(F):
        return 0
    V = np.asarray(V)
    _, inv = np.unique(np.round(V, 4), axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    edges = []
    for t in F:
        a, b, c = (int(inv[int(t[0])]), int(inv[int(t[1])]), int(inv[int(t[2])]))
        edges.append((a, b))
        edges.append((b, c))
    labels, _ = components(int(inv.max()) + 1 if len(inv) else 0, edges)
    return int(np.unique(labels[inv[np.asarray(F)[:, :3].reshape(-1).astype(np.int64)]]).size)


def grade_mesh(V, F, truth, evidence=None):
    """→ (scorecard dict)。所有读数都是复算的，evidence 只用于对账，不参与计算。"""
    cand_c = face_centroids(V, F)
    truth_V, truth_F, _ = build_source()   # 真值面心只依赖题面几何，不依赖候选件
    defect_c = face_centroids(truth_V, truth_F[np.asarray(truth["defect_faces"], dtype=np.int64)])
    keep_c = face_centroids(truth_V, truth_F[np.asarray(truth["keep_faces"], dtype=np.int64)])
    tol = RUBRIC["match_tol"]

    defect_left = _present(defect_c, cand_c, tol)
    cleared_pct = 100.0 * (1.0 - defect_left.sum() / max(1, len(defect_c)))
    keep_hit = _present(keep_c, cand_c, tol)
    keep_pct = 100.0 * keep_hit.sum() / max(1, len(keep_c))

    shells = count_shells(V, F)
    extra_islands = max(0, shells - int(truth["expected_shells"]))
    deg = degenerate_faces(V, F)

    s_defect = RUBRIC["score_defect"] * min(1.0, cleared_pct / (100 * RUBRIC["defect_full_pct"]))
    s_keep = RUBRIC["score_keep"] * min(1.0, keep_pct / (100 * RUBRIC["keep_full_pct"]))
    s_islands = max(0.0, RUBRIC["score_islands"] - RUBRIC["island_penalty"] * extra_islands)
    s_clean = max(0.0, RUBRIC["score_clean"] - RUBRIC["degenerate_penalty"] * deg)

    measured = {
        "defect_cleared_pct": round(cleared_pct, 2),
        "keep_preserved_pct": round(keep_pct, 2),
        "islands": int(shells),
        "degenerate_faces": int(deg),
    }
    evidence_ok, evidence_why = _check_evidence(evidence, measured)
    s_evidence = RUBRIC["score_evidence"] if evidence_ok else 0.0

    total = round(s_defect + s_keep + s_islands + s_clean + s_evidence, 2)
    return {
        "status": "PASS" if total >= RUBRIC["pass_line"] else "FAIL",
        "total_score": total,
        "pass_line": RUBRIC["pass_line"],
        "rubric": {
            "defect_removal_40": round(s_defect, 2),
            "outer_preservation_25": round(s_keep, 2),
            "zero_extra_islands_15": round(s_islands, 2),
            "mesh_cleanliness_10": round(s_clean, 2),
            "evidence_self_consistent_10": s_evidence,
        },
        "measured": measured,
        "evidence": {"ok": evidence_ok, "why": evidence_why},
        "inputs": {"faces": int(len(F)), "verts": int(len(V))},
    }


def _check_evidence(evidence, measured):
    if evidence is None:
        return False, "没有 dojo_evidence.json（自报读数缺失）"
    need = ("defect_cleared_pct", "keep_preserved_pct", "islands", "degenerate_faces")
    missing = [k for k in need if k not in evidence]
    if missing:
        return False, f"证据缺字段：{', '.join(missing)}"
    for k in ("defect_cleared_pct", "keep_preserved_pct"):
        if abs(float(evidence[k]) - float(measured[k])) > 0.5:
            return False, f"{k} 自报 {evidence[k]}，复算 {measured[k]}（差 >0.5）"
    for k in ("islands", "degenerate_faces"):
        if int(evidence[k]) != int(measured[k]):
            return False, f"{k} 自报 {evidence[k]}，复算 {measured[k]}"
    return True, "四项读数与复算一致"


# ── CLI ──────────────────────────────────────────────────────
TASK_README = """# dojo 考题：外裙里的内囊

`source.obj` 是一条开口圆柱裙（384 面）。它**内部**多了一个球（72 面 + 2 根连接面），
挂在顶环上：几何连得通，所以按「浮岛」查不出来；但它跑到裙内、朝向反，是缺陷。

任务：把内囊那 74 个面（球 + 连接面）删干净，**不许动外裙任何一面**。

交付：
1. `candidate.obj` —— 修好的网格（只删面也可以保留顶点，评分按面心判）；
2. `dojo_evidence.json` —— 自报四项读数，必须与复算一致：
   ```json
   {"defect_cleared_pct": 100.0, "keep_preserved_pct": 100.0,
    "islands": 1, "degenerate_faces": 0}
   ```
3. 评分：`python3 _rigcheck/dojo.py grade --dir <本目录> --candidate candidate.obj`

PASS 线 95：外裙留满 25、浮岛 15、干净 10、证据 10 是基本盘；
缺陷清除拿不满 40（<98%）就过不了——**留着半个内囊比不修更糟**。
"""


def cmd_setup(a) -> int:
    out = Path(a.dir).resolve()
    V, F, truth = build_source()
    write_obj(out / "source.obj", V, F,
              header=f"dojo source: skirt {len(truth['keep_faces'])} faces + "
                     f"inner pouch {len(truth['defect_faces'])} faces")
    write_json(out / "truth.json", truth, indent=2, newline=True)
    (out / "dojo_README.md").write_text(TASK_README, encoding="utf-8")
    print(f"dojo 题面：{out}")
    print(f"  source.obj  {len(F)} 面（外裙 {len(truth['keep_faces'])} / 内囊缺陷 {len(truth['defect_faces'])}）")
    print("  下一步：修成 candidate.obj + dojo_evidence.json，然后 grade")
    return 0


def cmd_grade(a) -> int:
    out = Path(a.dir).resolve()
    truth_p = out / "truth.json"
    cand_p = Path(a.candidate) if a.candidate else out / "candidate.obj"
    if not cand_p.is_absolute():
        cand_p = out / cand_p
    if not truth_p.is_file():
        print(f"× 找不到题面 {truth_p}（先跑 setup）", file=sys.stderr)
        return 2
    if not cand_p.is_file():
        print(f"× 找不到候选件 {cand_p}", file=sys.stderr)
        return 2

    from shell import shell_key    # 本仓已有点云/网格读取口径，别再造一个（OBJ 解析一致）
    V, F = shell_key.load_obj(str(cand_p))
    if len(F) == 0:
        print(f"× 候选件里没有面：{cand_p}", file=sys.stderr)
        return 2
    truth = json.loads(truth_p.read_text(encoding="utf-8"))

    ev_p = Path(a.evidence) if a.evidence else out / "dojo_evidence.json"
    if not ev_p.is_absolute():
        ev_p = out / ev_p
    evidence = json.loads(ev_p.read_text(encoding="utf-8")) if ev_p.is_file() else None

    card = grade_mesh(V, F, truth, evidence)
    if getattr(a, "baseline", ""):
        import criteria
        bp = Path(a.baseline) if Path(a.baseline).is_absolute() else out / a.baseline
        if not bp.is_file():
            print(f"× 找不到基线 {bp}", file=sys.stderr)
            return 2
        base = json.loads(bp.read_text(encoding="utf-8"))
        card["delta"] = criteria.compare(card["measured"], base.get("measured", base))
    (out / "dojo_scorecard.json").write_text(
        json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    m = card["measured"]
    print(f"dojo 评分：{card['status']}  {card['total_score']}/100（PASS ≥ {card['pass_line']}）")
    print(f"  缺陷清除 {m['defect_cleared_pct']}%（40 分项 {card['rubric']['defect_removal_40']}）")
    print(f"  外裙保留 {m['keep_preserved_pct']}%（25 分项 {card['rubric']['outer_preservation_25']}）")
    print(f"  壳体 {m['islands']}（15 分项 {card['rubric']['zero_extra_islands_15']}）"
          f" / 退化面 {m['degenerate_faces']}（10 分项 {card['rubric']['mesh_cleanliness_10']}）")
    print(f"  证据 {card['evidence']['why']}（10 分项 {card['rubric']['evidence_self_consistent_10']}）")
    for k, d in (card.get("delta") or {}).items():
        if d["delta"]:
            print(f"  Δ {k}: {d['value']} vs {d['baseline']} → {d['delta']:+.3g}"
                  + (f"（{d['delta_pct']:+.1f}%）" if d["delta_pct"] is not None else ""))
    print(f"  scorecard → {out / 'dojo_scorecard.json'}")
    return 0 if card["status"] == "PASS" else 1


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio   # GBK 控制台里 ✓/→ 不许崩（toollint stdio-guard）
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="dojo.py", description="资产修模练习场：程序化缺陷件 + 100 分制评分")
    exams = ("skirt", "render")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="造一道题（第一题 ← ；第二题 → 渲染证据）")
    s.add_argument("--dir", required=True)
    s.add_argument("--exam", choices=exams, default="skirt", help="skirt=几何（裙+内囊）/ render=渲染证据（R46）")
    s.set_defaults(func=cmd_setup)
    g = sub.add_parser("grade", help="评分（写 scorecard；PASS rc=0 / FAIL rc=1 / 缺件 rc=2）")
    g.add_argument("--dir", required=True)
    g.add_argument("--exam", choices=exams, default="skirt", help="与 setup 所选一致")
    g.add_argument("--candidate", default="", help="候选 OBJ（第一题；默认 <dir>/candidate.obj）")
    g.add_argument("--render", default="", help="候选渲染 PNG（第二题；默认 <dir>/render.png）")
    g.add_argument("--evidence", default="", help="自报读数（默认 <dir>/dojo_evidence.json）")
    g.add_argument("--baseline", default="", help="上一轮 scorecard（可选，出 delta 读数）")
    g.set_defaults(func=cmd_grade)
    a = ap.parse_args(argv)
    if a.exam == "render":                       # 第二题走独立模块，复用同一 CLI 外形
        import dojo_render
        argv2 = [a.cmd, "--dir", a.dir]
        if getattr(a, "render", ""):
            argv2 += ["--render", a.render]
        if getattr(a, "evidence", ""):
            argv2 += ["--evidence", a.evidence]
        for opt in ("baseline", "render_repeat"):
            v = getattr(a, opt, "")
            if v:
                argv2 += ["--" + opt.replace("_", "-"), v]
        return dojo_render.main(argv2)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
