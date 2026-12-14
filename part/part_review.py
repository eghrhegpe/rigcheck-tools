# AI生成
"""part_review.py — GSD Review Workbench 的 P0/P1（面号保真门 + 只读 proxy）

    # P0：面号保真门（原始 OBJ 文本 ↔ 加载器 ↔ proxy ↔ reconciled 四处对齐）
    python3 _rigcheck/part/part_review.py <x.obj> --reconciled <r.json> --audit [--sample 100] [--seed 0]
    # P1：生成只读 proxy（不焊接、不重排、不三角化，face_id 即原始面号）
    python3 _rigcheck/part/part_review.py <x.obj> --reconciled <r.json> --proxy <proxy.json>
    # 校验已有 proxy
    python3 _rigcheck/part/part_review.py <proxy.json> --reconciled <r.json> --check

为什么单独一道门（docs/906）：
  审核工作台全部价值都压在 `region.source_faces → 原始 OBJ 面号` 这条链上。
  Blender 导入的三角化/顶点合并/面重排只要错一位，人工确认就变成「确认了一份错的图」。
  本机无 Blender，所以先把**不依赖 Blender**的那半段焊死：原始文本解析 == 加载器 == proxy == region 查找；
  等有 bpy 的环境，再用同一份 proxy 的 face_id 对照 Blender polygon 序号（P0-b，见 docs/906 §五）。

铁律：proxy 是**只读派生件**，绝不写回资产；人工结论只写 override/reconciled。
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
import part_manifest as PM  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, load_obj_faces, repo_rel  # noqa: E402

PALETTE = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948",
           "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac", "#8cd17d", "#86bcb6"]


def raw_faces(path):
    """原始 OBJ 文本 → 逐面顶点号（1-based 正索引，负索引按当时顶点数归一）。

    这是唯一「按文本顺序」的读数：任何下游重排都必须与它逐面相等。
    f 行支持 `v`、`v/vt`、`v//vn`、`v/vt/vn` 四种写法；空面保留为 []（不能静默丢）。
    """
    out, nv = [], 0
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                nv += 1
            elif line.startswith("f "):
                idx = []
                for tok in line.split()[1:]:
                    v = int(tok.split("/")[0])
                    idx.append(v if v > 0 else nv + v + 1)
                out.append(idx)
    return out


def region_map(rec):
    """面号 → region_id（先反查，后逐面查，避免 O(F*R)）。"""
    m = {}
    for r in rec["regions"]:
        for f in PM.decode_runs(r["source_faces"]):
            m[f] = r["region_id"]
    return m


def build_proxy(obj, rec):
    """只读 proxy：顶点不焊接不重排，面不三角化不重排，attrs 逐面挂 source_face_id。"""
    nv, (xs, ys, zs), faces, _remap, _nq = load_obj_faces(obj)
    f2r = region_map(rec)
    rid_meta = {r["region_id"]: r for r in rec["regions"]}
    colors = {rid: PALETTE[i % len(PALETTE)] for i, rid in enumerate(sorted(rid_meta))}
    attrs = []
    for i in range(len(faces)):
        rid = f2r.get(i)
        meta = rid_meta.get(rid) or {}
        attrs.append({
            "source_face_id": i,
            "region_id": rid,
            "semantic": meta.get("semantic"),
            "review_status": (meta.get("evidence") or {}).get("review_status"),
            "color": colors.get(rid),
        })
    return {
        "schema_version": 1,
        "generator": "part_review.py",
        "asset": {
            "source_path": repo_rel(obj),
            "source_sha256": PM.sha256_of(obj),
            "manifest_sha256": rec.get("manifest_sha256"),
            "weld": None,
            "note": "只读派生件：不焊接/不重排/不三角化，face index 即原始 OBJ 面号（1-based 顶点号，0-based 面号）",
        },
        "vertices": [[round(x, 6), round(y, 6), round(z, 6)] for x, y, z in zip(xs, ys, zs)],
        "faces": faces,
        "face_attrs": attrs,
        "regions": {rid: {"color": colors[rid], "semantic": m.get("semantic"),
                          "review_status": (m.get("evidence") or {}).get("review_status"),
                          "face_count": m.get("face_count"), "shells": m.get("shells")}
                    for rid, m in rid_meta.items()},
        "coverage": {"face_count": len(faces), "attributed": sum(1 for a in attrs if a["region_id"])},
    }


def check_proxy(proxy, obj, rec):
    """P0 门：六项对齐。返回 [(code, msg)]，空表 = PASS。"""
    probs = []
    if proxy.get("asset", {}).get("source_sha256") != PM.sha256_of(obj):
        probs.append(("STALE", "proxy 绑的源 sha 与当前 OBJ 不一致"))
    if proxy.get("asset", {}).get("manifest_sha256") != rec.get("manifest_sha256"):
        probs.append(("PROVENANCE", "proxy 的 manifest sha 与 reconciled 不一致"))
    rf = raw_faces(obj)
    pf = proxy.get("faces") or []
    lf = load_obj_faces(obj)[2]
    if not (len(rf) == len(pf) == len(lf)):
        probs.append(("COUNT", f"面数 文本 {len(rf)} / proxy {len(pf)} / 加载器 {len(lf)} 不一致"))
    for i, (a, b) in enumerate(zip(rf, lf)):
        if a != b:
            probs.append(("LOADER", f"面 {i}: 文本 {a} ≠ 加载器 {b}"))
            if len(probs) > 8:
                break
    for i, (a, b) in enumerate(zip(pf, lf)):
        if a != b:
            probs.append(("ORDER", f"面 {i}: proxy {a} ≠ 加载器 {b}（面序被改过）"))
            if len(probs) > 8:
                break
    attrs = proxy.get("face_attrs") or []
    if len(attrs) != len(pf):
        probs.append(("ATTR_COUNT", f"face_attrs {len(attrs)} ≠ faces {len(pf)}"))
    f2r = region_map(rec)
    for i, a in enumerate(attrs):
        if a.get("source_face_id") != i:
            probs.append(("ATTR_INDEX", f"第 {i} 条 attr 的 source_face_id={a.get('source_face_id')}（必须等于面号）"))
            if len(probs) > 8:
                break
        exp = f2r.get(i)
        if a.get("region_id") != exp:
            probs.append(("REGION", f"面 {i}: proxy region={a.get('region_id')} ≠ reconciled {exp}"))
            if len(probs) > 8:
                break
    if any(a.get("region_id") is None for a in attrs):
        probs.append(("UNATTRIBUTED", "存在没有 region 的面（G3 覆盖已被破坏）"))
    return probs


def audit(obj, rec, sample=100, seed=0):
    """P0：四处对齐 + 随机面抽样。返回报告 dict。"""
    rf, lf = raw_faces(obj), load_obj_faces(obj)[2]
    proxy = build_proxy(obj, rec)
    probs = check_proxy(proxy, obj, rec)
    n = len(lf)
    rng = random.Random(seed)
    picked = rng.sample(range(n), min(sample, n))
    f2r = region_map(rec)
    samples = [{"source_face_id": i, "raw_vertices": rf[i], "loader_vertices": lf[i],
                "proxy_vertices": proxy["faces"][i],
                "region_id": proxy["face_attrs"][i]["region_id"],
                "expected_region": f2r.get(i),
                "match": rf[i] == lf[i] == proxy["faces"][i]} for i in picked]
    bad = [s for s in samples if not s["match"] or s["region_id"] != s["expected_region"]]
    return {
        "asset": repo_rel(obj),
        "source_sha256": PM.sha256_of(obj),
        "manifest_sha256": rec.get("manifest_sha256"),
        "faces": n,
        "sample_size": len(samples),
        "seed": seed,
        "sample_bad": len(bad),
        "full_face_match": not any(p[0] in ("LOADER", "ORDER", "COUNT") for p in probs),
        "problems": [{"code": c, "message": m} for c, m in probs],
        "verdict": "PASS" if not probs and not bad else "FAIL",
        "samples": samples,
    }


def audit_report(rep, label="") -> str:
    head = f"{label} " if label else ""
    if rep["verdict"] == "PASS":
        return (f"[P0 PASS] {head}面 {rep['faces']} / 抽样 {rep['sample_size']}（seed {rep['seed']}）全对 / "
                f"全文件面序一致 / sha {rep['source_sha256'][:12]}")
    lines = [f"[P0 FAIL] {head}坏样本 {rep['sample_bad']}"] + \
            [f"   - {p['code']}: {p['message']}" for p in rep["problems"][:8]]
    return "\n".join(lines)


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    path = argv[0]
    rec_path = argv[argv.index("--reconciled") + 1] if "--reconciled" in argv else None
    rec = json.loads(Path(rec_path).read_text(encoding="utf-8")) if rec_path else None
    if "--check" in argv:
        proxy = json.loads(Path(path).read_text(encoding="utf-8"))
        obj = str(Path.cwd() / proxy["asset"]["source_path"])
        probs = check_proxy(proxy, obj, rec)
        if probs:
            print(f"[P0 FAIL] {len(probs)} 项")
            for c, m in probs[:10]:
                print(f"   - {c}: {m}")
            return 1
        print(f"[P0 PASS] proxy 面 {len(proxy['faces'])} / 面序号与原始 OBJ 逐面一致 / 属性齐")
        return 0
    if rec is None:
        print("需要 --reconciled <r.json>（面→region 的唯一来源）")
        return 2
    if "--proxy" in argv:
        out = argv[argv.index("--proxy") + 1]
        proxy = build_proxy(path, rec)
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(proxy, ensure_ascii=False) + "\n", encoding="utf-8")
        probs = check_proxy(proxy, path, rec)
        print(f"[P1 {'PASS' if not probs else 'FAIL'}] proxy {len(proxy['faces'])} 面 → {out}")
        return 0 if not probs else 1
    sample = int(argv[argv.index("--sample") + 1]) if "--sample" in argv else 100
    seed = int(argv[argv.index("--seed") + 1]) if "--seed" in argv else 0
    rep = audit(path, rec, sample, seed)
    print(audit_report(rep, label=repo_rel(path)))
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"   → {out}")
    return 0 if rep["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
