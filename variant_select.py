# -*- coding: utf-8 -*-
"""variant_select.py — 从已落盘的 part_peek 逐件读数聚合「基准版」线索（docs/717）。

    python _rigcheck\\variant_select.py --asset 千恋万花-朝武芳乃        # 只打印
    python _rigcheck\\variant_select.py --asset ... --write              # 落盘

口径（红线：viewer 不算指标，141 §三.1 / 155 §一.2）：
- 只读 reports/part/<资产>/*_parts.json（variant_scan.py 已落的 part_peek 读数），
  **不重算几何、不新增质量分**。排序键是既有读数的固定次序：
  可疑件 → 非流形边 → 绕向冲突边 → 焊后块 → 边界边 → 文件名（docs/717 §四的四项 + 末位兜底）。
- 每个生成源（model_dir）组内排序，跨源不混排（多服饰防串）。
- 排序按 docs/119 §五.2 的焊接健康次序（非流形→绕向→碎裂率→焊后块）；docs/717 §四
  在四项全低时同结论。2026-12-01 suspect 判据收紧（开壳薄片不再算可疑）后，
  1 件之差会翻盘，故以非流形为主序——这是展示排序，不是新判据。
- 同时读出 asset.json.files.gen_version/gen_fbx 的**已登记基准版**，与读数候选分叉时显式标注，
  不静默改指针（docs/717：基准版可替换，替换要同步改指针）。
- 输出的是「候选基准版」+ 名次，**不是最优/最终**（docs/148/717）；
  同批互比、碎≠碎的注记随 JSON 一起落盘，前端照抄不改写。
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from rigcheck_util import duplicate_variant_scope, variant_readout_stem  # noqa: E402

# (键, 展示名)。全部来自 part_peek 已落盘字段，lower_better 恒真（同批互比）。
METRICS = [
    ("n_suspect", "可疑件"),
    ("nonmanifold", "非流形边"),
    ("flip", "绕向冲突边"),
    ("components", "焊后块"),
    ("boundary", "边界边"),
]
ORDER = ("nonmanifold", "flip", "n_suspect", "components")
TIE_BREAK = ("boundary", "name")
CAVEAT = ("同批互比，不对其他资产外推；碎≠碎，可疑件多为发丝/裙褶薄壳（docs/712）。"
          "基准版 = 当前批次加工起点，非最终版、非最优版，可替换（docs/717）。")


def aggregate(rep: dict) -> dict:
    """从一份 part_peek 报告聚合五项读数——只求和，不判、不归一。"""
    parts = rep.get("parts") or []
    return {
        "parts": len(parts),
        "n_suspect": sum(1 for p in parts if p.get("suspect")),
        "nonmanifold": sum(int(p.get("nonmanifold_edges") or 0) for p in parts),
        "flip": sum(int(p.get("flip_edges") or 0) for p in parts),
        "boundary": sum(int(p.get("boundary_edges") or 0) for p in parts),
        "components": int(rep.get("raw_components") or 0),
        "verts": int(rep.get("verts") or 0),
        "faces": int(rep.get("faces") or 0),
    }


def registered_baseline(root: Path, adir: str) -> str:
    """asset.json 已登记的基准版 stem（files.gen_fbx 的文件名）；无指针返回 ''。"""
    p = root / adir / "asset.json"
    if not p.is_file():
        return ""
    try:
        f = (json.loads(p.read_text(encoding="utf-8")).get("files") or {})
    except Exception:
        return ""
    gen = f.get("gen_fbx") or f.get("gen_obj") or ""
    # 存量 asset.json 的 gen_* 是路径字符串，新写法可能包一层 {path:...}（两种都认）
    path = gen.get("path") if isinstance(gen, dict) else gen
    return os.path.splitext(os.path.basename(str(path or "")))[0]


def build(root: Path, rec: dict, dups: set | None = None, inner: dict | None = None,
          adir: str | None = None) -> dict | None:
    """按资产登记的生成源分组，聚合并排序；没有任何逐件读数时返回 None。"""
    adir = adir or rec.get("dir")
    if not adir:
        return None
    if dups is None or inner is None:
        _dups, _inner = duplicate_variant_scope(rec)
        dups = _dups if dups is None else dups
        inner = _inner if inner is None else inner
    pdir = root / "_rigcheck" / "reports" / "part" / adir
    variants = []
    for md in rec.get("model_dirs") or []:
        md_rel = str(md.get("dir") or "").replace("\\", "/")
        prefix = md_rel[len(adir) + 1:] if adir and md_rel.startswith(adir + "/") else md_rel
        inner_stems = inner.get(md["dir"], set())
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            base_stem = os.path.splitext(os.path.basename(n))[0]
            inner_dup = base_stem in inner_stems
            read_stem = variant_readout_stem(md["dir"], n, base_stem in dups, inner_dup)
            jp = pdir / (read_stem + "_parts.json")
            if not jp.is_file():
                continue
            try:
                rep = json.loads(jp.read_text(encoding="utf-8"))
            except Exception:
                continue
            if rep.get("error") or not isinstance(rep.get("parts"), list):
                continue
            variants.append({
                "name": f"{prefix}/{n}" if (base_stem in dups or inner_dup) else n,
                "group": md_rel,
                "source": "/_rigcheck/reports/part/" + adir + "/" + jp.name,
                "metrics": aggregate(rep),
            })
    if not variants:
        return None
    groups = {}
    for v in variants:
        groups.setdefault(v["group"], []).append(v)
    pointer = registered_baseline(root, adir)
    for group in groups:
        ordered = sorted(groups[group], key=lambda v: tuple(
            [v["metrics"][k] for k in ORDER] + [v["metrics"]["boundary"], v["name"]]))
        cand = os.path.splitext(os.path.basename(ordered[0]["name"]))[0]
        # 指针只属于某生成源：gen_fbx 路径里没有该源目录就不标它（多服饰防串）
        hit = any(pointer and os.path.splitext(pointer)[0] ==
                  os.path.splitext(os.path.basename(v["name"]))[0] for v in ordered)
        for i, v in enumerate(ordered, 1):
            v["rank"] = i
            v["is_baseline"] = (i == 1)
            v["registered_baseline"] = pointer if hit else ""
            v["pointer_matches"] = bool(hit and v["is_baseline"] and cand == pointer)
            v["basis"] = "按 docs/119 §五.2 焊接健康次序：非流形→绕向→碎裂率→焊后块（同批互比，无质量分）"
    return {
        "schema": 1,
        "asset": adir,
        "level": "topology",
        "metrics": [{"key": k, "label": lab, "lower_better": True} for k, lab in METRICS],
        "order": list(ORDER),
        "tie_break": list(TIE_BREAK),
        "caveat": CAVEAT,
        "variants": variants,
    }


def write_selection(root: Path, rec: dict, dups: set | None = None,
                    inner: dict | None = None) -> Path | None:
    sel = build(root, rec, dups, inner)
    if not sel:
        return None
    pdir = root / "_rigcheck" / "reports" / "part" / sel["asset"]
    os.makedirs(pdir, exist_ok=True)
    dst = pdir / "_selection.json"
    dst.write_text(json.dumps(sel, ensure_ascii=False, indent=1), encoding="utf-8")
    return dst


def main(argv=None) -> int:
    from status_scan import scan_tree
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--asset", required=True)
    ap.add_argument("--write", action="store_true", help="落 reports/part/<资产>/_selection.json")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    rec = next((r for r in scan_tree(root)["assets"] if r["dir"] == a.asset), None)
    if rec is None:
        print(f"[variant_select] status.json 无此资产：{a.asset}")
        return 1
    sel = build(root, rec)
    if not sel:
        print("[variant_select] 无逐件读数（先跑 variant_scan.py）")
        return 1
    for md in rec.get("model_dirs") or []:
        vs = sorted([v for v in sel["variants"] if v["group"] == md["dir"]],
                    key=lambda v: v["rank"])
        if not vs:
            continue
        note = ""
        if vs[0]["registered_baseline"]:
            note = (" ✓与指针一致" if vs[0]["pointer_matches"]
                    else f" ⚠已登记指针={vs[0]['registered_baseline']}（读数候选分叉，未改指针）")
        print(f"[variant_select] {md['dir']}：候选基准版 {vs[0]['name']}{note}")
        for v in vs:
            m = v["metrics"]
            print(f"  #{v['rank']} {v['name']}: 可疑{m['n_suspect']} 非流形{m['nonmanifold']} "
                  f"绕向{m['flip']} 焊后块{m['components']} 边界{m['boundary']}")
    if a.write:
        dst = write_selection(root, rec)
        print(f"[variant_select] 已落盘 {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
