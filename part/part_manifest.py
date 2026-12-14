# AI生成
"""part_manifest.py — GSD 第一阶段：面级资产基线（只读，不改资产）

    python3 _rigcheck/part/part_manifest.py <x.obj> [--out manifest.json] [--summary]
    python3 _rigcheck/part/part_manifest.py <manifest.json> --check [<x.obj>]

回答的不是「这是什么部件」，而是四个更基础的问题：
  每个原始面去了哪里 / 为什么在那里 / 这份记录属于哪个版本 / 记录还能不能无损还原。

五条设计约束（docs/903 §一，2026-12-14 定稿）：
  1. 唯一焊接入口：`rigcheck_util.weld_remap`（round4 = 0.1mm 量化）+ `uf_find/uf_union`
     单源并查集。本文件**不写**任何新的焊接/并查集实现。
  2. 壳体是区域基线：焊接后的连通壳（≈ Blender「P 键 By Loose Parts」）作为初始分组单位。
     原始松散块不做分组——实测 1400+ 块里 97% 是 UV/法线缝合假边界（docs/902）。
  3. 原始面索引不可变：`source_faces` 只指向**原始 OBJ 的面序号**，永不指向焊接后的临时索引。
     链条：原始顶点 →(weld_remap)→ 焊接顶点 →(并查集)→ 壳体 →(面首顶点)→ 原始面索引。
  4. 几何与语义分离：壳体存在 ≠ 语义成立。初始一律 `semantic=unknown / confidence=0 / binding_role=null`。
  5. 版本绑定：manifest 带 `source_sha256`；哈希不符即 STALE，拒绝把旧 manifest 静默绑到新网格。

三个本阶段禁区（防污染基线）：不自动命名、不按 `tripo_part_N` 猜语义、不引入视觉识别/BLENDER/asset_id 体系。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))        # 仓库根（rigcheck_util）
import rigcheck_util  # noqa: E402
from rigcheck_util import (ensure_utf8_stdio, load_obj_faces,  # noqa: E402
                           repo_rel, uf_find, uf_union, WELD_TOL_DIGITS)

SCHEMA_VERSION = 1
WELD_MM = 10 ** (3 - WELD_TOL_DIGITS)     # digits=4 → 0.1 mm（由单源常量推导，不硬写）


# ---------------------------------------------------------------- 基础：哈希 / 区间压缩
def sha256_of(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def encode_runs(faces) -> list:
    """升序面号 → [[first, last], ...] 连续区间（闭区间）。无损可还原（见 decode_runs）。"""
    runs, faces = [], sorted(faces)
    for f in faces:
        if runs and f == runs[-1][1] + 1:
            runs[-1][1] = f
        else:
            runs.append([f, f])
    return runs


def decode_runs(runs) -> list:
    """[[first,last],...] → 升序面号列表。不做容错——非法区间交给 check_manifest 报。"""
    out = []
    for a, b in runs:
        out.extend(range(a, b + 1))
    return out


# ---------------------------------------------------------------- 核心：原始面 → 壳体
def shells_of(path):
    """返回 (nv, faces, shells)。shells = [{"faces":[...]}]，按最小原始面号排序（确定性）。

    只有这一条链条：weld_remap（唯一焊接入口）→ uf_find/uf_union（单源并查集）→ 面首顶点定壳。
    不额外按坐标去重（那是 part_peek 的零容差壳读数，属另一个口径，本阶段不用）。
    """
    nv, (xs, ys, zs), faces, remap, _nq = load_obj_faces(path)
    if nv == 0:
        raise ValueError(f"{path}: 零顶点，无法建 manifest")
    wf = [[remap[v] for v in idx] for idx in faces]

    parent = list(range(nv + 1))
    for idx in wf:
        if len(idx) < 2:
            continue
        base = idx[0]
        for v in idx[1:]:
            uf_union(parent, base, v)

    groups, bad_faces = defaultdict(list), []
    for fi, idx in enumerate(wf):
        if not idx:
            bad_faces.append(fi)          # 空面（'f' 后面没顶点）：显式记为未归属，不静默丢
            continue
        groups[uf_find(parent, idx[0])].append(fi)

    order = sorted(groups.items(), key=lambda kv: kv[1][0])
    shells = []
    for root, fis in order:
        welded_verts = {v for fi in fis for v in wf[fi]}
        pts = [(xs[v - 1], ys[v - 1], zs[v - 1]) for v in welded_verts]
        lo = [round(min(p[k] for p in pts), 6) for k in range(3)]
        hi = [round(max(p[k] for p in pts), 6) for k in range(3)]
        shells.append({"faces": sorted(fis), "vertex_count": len(welded_verts),
                       "bbox_min": lo, "bbox_max": hi})
    return nv, faces, shells, bad_faces


def build_manifest(path, asset_id=None) -> dict:
    path = Path(path)
    nv, faces, shells, bad_faces = shells_of(path)
    comps = []
    for i, s in enumerate(shells, 1):
        comps.append({
            "component_id": f"shell_{i:04d}",
            "face_runs": encode_runs(s["faces"]),
            "face_count": len(s["faces"]),
            "vertex_count": s["vertex_count"],
            "bbox_min": s["bbox_min"],
            "bbox_max": s["bbox_max"],
            # 语义三件套：本阶段恒为初始态（约束 4）
            "semantic": "unknown",
            "confidence": 0.0,
            "binding_role": None,
        })
    assigned = sum(c["face_count"] for c in comps)
    unknown_faces = sum(c["face_count"] for c in comps if c["semantic"] == "unknown")
    if asset_id is None:
        # 路径派生标签（不是跨版本身份，见约束 5）；取「资产/服装」两级，供人对账用
        parts = path.parts
        for i, seg in enumerate(parts):
            if seg == "rigcheck-assets" and len(parts) >= i + 3:
                asset_id = "/".join(parts[i + 1:i + 3])
                break
        else:
            asset_id = "/".join(parts[-4:-2]) if len(parts) >= 4 else path.stem
    return {
        "schema_version": SCHEMA_VERSION,
        "generator": "part_manifest.py",
        "asset": {
            "asset_id": asset_id,
            "source_path": repo_rel(path) if path.exists() else str(path),
            "source_sha256": sha256_of(path),
            "weld_tolerance_mm": WELD_MM,
            "weld_quant_digits": WELD_TOL_DIGITS,
            "source_vertex_count": nv,
            "source_face_count": len(faces),
        },
        "components": comps,
        "coverage": {
            "source_face_count": len(faces),
            "assigned_face_count": assigned,
            "unknown_face_count": unknown_faces,
            "unassigned_face_count": len(bad_faces),
            "unassigned_faces": bad_faces,
        },
    }


# ---------------------------------------------------------------- G1 覆盖率断言
def check_manifest(manifest, obj_path=None) -> list:
    """G1 六项 + 版本绑定。返回 [(code, 说明)]，空表 = PASS。

    UNKNOWN 是合法显式状态；**未归属**才是违规（约束 §三）。
    """
    probs = []
    asset = manifest.get("asset") or {}
    cov = manifest.get("coverage") or {}
    comps = manifest.get("components") or []
    if manifest.get("schema_version") != SCHEMA_VERSION:
        probs.append(("SCHEMA_VERSION", f"schema_version={manifest.get('schema_version')} != {SCHEMA_VERSION}"))
    obj = obj_path or asset.get("source_path")
    if obj and Path(obj).exists():
        if sha256_of(obj) != asset.get("source_sha256"):
            probs.append(("STALE", f"源文件哈希已变（{obj}）：旧 manifest 不得绑新网格，请重建"))
        try:
            _, faces, _, _ = shells_of(obj)[0:4]
            if len(faces) != asset.get("source_face_count"):
                probs.append(("NO_LOSS", f"manifest 记 {asset.get('source_face_count')} 面，源文件现为 {len(faces)} 面"))
        except ValueError as e:
            probs.append(("NO_LOSS", str(e)))
    total = asset.get("source_face_count") or 0

    seen = {}
    for c in comps:
        runs = c.get("face_runs") or []
        rev = True
        last = -1
        for r in runs:
            if not (isinstance(r, list) and len(r) == 2 and isinstance(r[0], int) and isinstance(r[1], int)):
                probs.append(("REVERSIBILITY", f"{c.get('component_id')}: 区间不是 [first,last] 整数对：{r}"))
                rev = False
                continue
            a, b = r
            if a > b or a <= last:
                probs.append(("REVERSIBILITY", f"{c.get('component_id')}: 区间乱序/重叠/空 [{a},{b}]"))
                rev = False
            last = b
            if a < 0 or b >= total:
                probs.append(("IN_RANGE", f"{c.get('component_id')}: 面号 [{a},{b}] 越界（总数 {total}）"))
        for f in decode_runs(runs):
            if f in seen:
                probs.append(("DUPLICATE", f"面 {f} 同时被 {seen[f]} 与 {c.get('component_id')} 认领"))
            else:
                seen[f] = c.get("component_id")
        if rev and len(decode_runs(runs)) != c.get("face_count"):
            probs.append(("REVERSIBILITY", f"{c.get('component_id')}: face_count={c.get('face_count')} ≠ 区间展开数 {len(decode_runs(runs))}"))
        # 语义初始态
        if c.get("semantic") != "unknown" or c.get("confidence") != 0.0 or c.get("binding_role") is not None:
            probs.append(("SEMANTIC_INITIAL", f"{c.get('component_id')}: 本阶段应为 unknown/0/null，实为 "
                                            f"{c.get('semantic')}/{c.get('confidence')}/{c.get('binding_role')}"))

    missing = [f for f in range(total) if f not in seen]
    if missing:
        head = missing[:5]
        probs.append(("COVERAGE", f"未归属面 {len(missing)} 个（前 5：{head}）——不得静默丢弃"))
    assigned = sum(c.get("face_count") or 0 for c in comps)
    if assigned != cov.get("assigned_face_count"):
        probs.append(("COVERAGE", f"coverage.assigned={cov.get('assigned_face_count')} ≠ 组件求和 {assigned}"))
    if cov.get("source_face_count") != total:
        probs.append(("COVERAGE", "coverage.source_face_count 与 asset.source_face_count 不一致"))
    if len(seen) + cov.get("unassigned_face_count", 0) != total:
        probs.append(("COVERAGE", f"已归属 {len(seen)} + 未归属 {cov.get('unassigned_face_count')} ≠ 总数 {total}"))
    if cov.get("unknown_face_count") != assigned:
        probs.append(("SEMANTIC_INITIAL", f"unknown 面数 {cov.get('unknown_face_count')} ≠ 已归属 {assigned}"))
    return probs


def g1_report(manifest, obj_path=None, label="") -> str:
    probs = check_manifest(manifest, obj_path)
    cov = manifest.get("coverage") or {}
    tot = cov.get("source_face_count") or 0
    pct = (cov.get("assigned_face_count") or 0) / tot * 100 if tot else 0.0
    head = f"{label} " if label else ""
    if not probs:
        return (f"[G1 PASS] {head}壳 {len(manifest['components'])} / 面 {tot} / 覆盖 {pct:.1f}% / "
                f"unknown {cov.get('unknown_face_count')} / sha {manifest['asset']['source_sha256'][:12]}")
    lines = [f"[G1 FAIL] {head}{len(probs)} 项"]
    lines += [f"   - {c}: {m}" for c, m in probs]
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    path = argv[0]
    do_check = "--check" in argv
    out = None
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
    if do_check:
        man = json.loads(Path(path).read_text(encoding="utf-8"))
        obj = None
        if len(argv) > 1 and not argv[1].startswith("--"):
            obj = argv[1]
        print(g1_report(man, obj, label=path))
        return 0 if not check_manifest(man, obj) else 1
    man = build_manifest(path, asset_id=None)
    txt = json.dumps(man, ensure_ascii=False, indent=1, sort_keys=True)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(txt + "\n", encoding="utf-8")
    print(g1_report(man, path, label=repo_rel(path)))
    if out:
        print(f"   → {out}")
    return 0 if not check_manifest(man, path) else 1


if __name__ == "__main__":
    raise SystemExit(main())
