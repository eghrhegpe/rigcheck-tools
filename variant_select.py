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
- **每条名次带 `freshness`**（fresh/stale/missing/unpinned/rev_skew/rev_retyped，docs/720、1091）：靠 part_peek 的
  `src_sha`+`tool_rev` 判「读的是不是盘上这一份」。存量无指纹 = `unpinned`，**不判新鲜也不判陈旧**；
  冠军非 fresh 时写 `warn`，只标注、不改排名、不改指针。
- **同读数簇 `dup_n`/`dup_of`**（docs/720 §三）：同批里 `-uv / -2K / _副本 / 带动作` 这类派生件与本版
  排序键全等，会占掉多个名次；#1 有簇时写进 `warn`，说明「并列由文件名字典序决出」。不删条目。
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from rigcheck_util import (duplicate_variant_scope, reports_root, resolve, sha256_of,  # noqa: E402
                           variant_readout_stem, ledger_path, auto_bind_root)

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
          "基准版 = 当前批次加工起点，非最终版、非最优版，可替换（docs/717）。"
          "名次带 freshness 标注：非 fresh 的读数不参与「可信冠军」口径（docs/720、1091）。")

FRESH_STATES = ("fresh", "stale", "missing", "unpinned", "rev_skew", "rev_retyped")


def readout_freshness(rep: dict, cur_rev: int) -> tuple:
    """part_peek 读数 vs 盘上源件的关系——只描述，不改排名、不改指针（docs/720）。

    没有 `src_sha` 时代（TOOL_REV 之前）的存量读数只能判 `unpinned`：源件在盘且 v/f 数对得上
    也不等于同一份字节，别把它读成 fresh。
    """
    f = str(rep.get("file") or "")
    p = resolve(f) if f else None
    if not (p and p.is_file()):
        return "missing", "源件不在盘，这条排名不可追溯"
    if not rep.get("src_sha"):
        return "unpinned", "存量读数无源件指纹（part_peek 打指纹之前跑的），判不了新鲜"
    if sha256_of(p, short=16) != rep.get("src_sha"):
        return "stale", "盘上源件已换（sha 不符），读数是旧件的"
    old = int(rep.get("tool_rev") or 0)
    if old != cur_rev:
        from part import part_peek    # 换义表与 TOOL_REV 同源，别在别处手抄
        gap = part_peek.semantic_gap(old) if old < cur_rev else []
        if gap:
            return "rev_retyped", (f"读数 r{old} 的口径已换：{'；'.join(gap)}——"
                                   f"这些列不能与 r{cur_rev} 并排比")
        return "rev_skew", (f"判据版本 r{old} ≠ 现 r{cur_rev}，"
                            "同批混排不可比（docs/712 suspect 收紧即此类）")
    return "fresh", ""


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


def uv_islands_of(udir: Path, read_stem: str, src_path=None):
    """从归口 UV 读数（reports/uv/<资产>/<stem>_uv.json）取岛数；缺读数/零 UV 返回 None。

    返回 (岛数, 新鲜度, 口径) 三元组，口径 = "welded"（OBJ rev3 起）| "raw"（GLB/旧读数）。
    新鲜度沿用 docs/720 五态：uv_peek 带 `tool_rev`+`src_sha`
    （2026-12-02 评审 B4-#1 补）时同 part_peek 口径判 fresh/rev_skew；旧 OBJ 存量（无
    tool_rev，判读已随焊接感知翻转）判 unpinned，不参与「可信岛数」口径。GLB 读数（
    glb_uv_peek 落盘键同样是 `uv_islands`，`islands` 只在其 grade() 内存 dict 里——
    评审 B4-#4 实测 25 份 0 份有顶层 islands 键，旧注释的「GLB=islands」是错的）自带
    `rev`+`glb_sha256` 但没有 OBJ 源件指纹对应物，保守按「读数在盘即 unpinned」判。
    **岛数判别力只在同源内成立**（评审 B4-#3：混元 ≈31 面/岛逐面布线 vs Tripo ≈70 面/岛
    一致布线，跨源比岛数是不同量纲——混元批岛数高不是焊接碎片也不是质量差，是 UV 策略）。

    2026-12-02（uv_peek rev3）同口径收口：OBJ 读数同时带 `uv_islands`（原始导出口径）与
    `uv_islands_welded`（0.1mm 虚拟焊接口径）。**多版比较一律取焊后口径**——原始岛数会被
    同坐标重复顶点切碎虚高（茉子私服 v2/v3/v4 原始 2,257/2,207/2,039 → 焊后 562/630/629，
    「v4 岛最少」的旧结论在焊后口径下不成立）。GLB 读数没有 weld 概念，仍取 `uv_islands`。
    """
    jp = udir / (read_stem + "_uv.json")
    if not jp.is_file():
        return None, "missing", ""
    try:
        d = json.loads(jp.read_text(encoding="utf-8"))
    except Exception:
        return None, "missing", ""
    # OBJ rev3 起优先焊后口径；GLB/旧读数回落到原始键。口径随返回值一起透出，
    # 免得前端把「焊后 562」与「原始 2,257」并排比（这正是旧版选版错误的形态）。
    if isinstance(d.get("uv_islands_welded"), (int, float)):
        v, basis = d["uv_islands_welded"], "welded"
    else:
        v, basis = d.get("uv_islands"), "raw"
    if not isinstance(v, (int, float)):
        return None, "unpinned", basis   # 零 UV 件只有 {file,vt,verdict}，无岛数键
    from uv import uv_peek
    try:
        rev = int(d.get("tool_rev") or 0)   # 旧存量可能是日期串（'2026-12-01b'），判不了新鲜
    except ValueError:
        return int(v), "unpinned", basis
    if not d.get("tool_rev"):
        return int(v), "unpinned", basis   # 旧口径存量（2026-12-02 前）：判不了新鲜，别当现行判据
    if rev != uv_peek.UV_TOOL_REV:
        gap = uv_peek.uv_semantic_gap(rev)
        return int(v), ("rev_retyped" if gap else "rev_skew"), basis
    # R38-F20：原版只比 tool_rev 就判 fresh，漏了 src_sha——源件被替换/重导（同路径新内容）后
    # 岛数仍标 fresh 上屏，违反 docs/720「新鲜度靠 src_sha+tool_rev 判」。对齐 readout_freshness：
    # 有指纹且不符 → stale；无指纹 → unpinned（别把存量读成现行判据）。
    if d.get("src_sha"):
        p = Path(src_path) if src_path else None
        if not (p and p.is_file()):
            return int(v), "missing", basis
        if sha256_of(p, short=16) != d.get("src_sha"):
            return int(v), "stale", basis
    else:
        return int(v), "unpinned", basis
    return int(v), "fresh", basis


def registered_baseline(root: Path, adir: str) -> str:
    """asset.json 已登记的基准版 stem（files.gen_obj 优先，旧账回落 gen_fbx）；无指针返回 ''。"""
    ad = root / adir
    p = ledger_path(ad, auto_bind_root(root))   # 账本可能在 dist（2026-12-03）
    if not p.is_file():
        return ""
    try:
        f = (json.loads(p.read_text(encoding="utf-8")).get("files") or {})
    except Exception:
        return ""
    # 2026-12-06：gen_obj 是最终几何源；gen_fbx 可能还指智能网格旧动作件，不能优先。
    gen = f.get("gen_obj") or f.get("gen_fbx") or ""
    # 存量 asset.json 的 gen_* 是路径字符串，新写法可能包一层 {path:...}（两种都认）
    path = gen.get("path") if isinstance(gen, dict) else gen
    return os.path.splitext(os.path.basename(str(path or "")))[0]


def build(root: Path, rec: dict, dups: set | None = None, inner: dict | None = None,
          adir: str | None = None, tool_root: Path | None = None) -> dict | None:
    """按资产登记的生成源分组，聚合并排序；没有任何逐件读数时返回 None。

    `tool_root` 钉住读数所在的工具仓（reports 不随资产根漂）；省略时按单仓布局
    兼容老调用——生产 main 与 variant_scan 透传显式根。
    """
    adir = adir or rec.get("dir")
    if not adir:
        return None
    if dups is None or inner is None:
        _dups, _inner = duplicate_variant_scope(rec)
        dups = _dups if dups is None else dups
        inner = _inner if inner is None else inner
    rep = reports_root(tool_root or root)
    pdir = rep / "part" / adir
    udir = rep / "uv" / adir
    from part import part_peek    # TOOL_REV 单源：判据版本从探针本体读，别在这里手抄（docs/720）
    cur_rev = part_peek.TOOL_REV

    def _fresh(rep: dict) -> tuple:
        return readout_freshness(rep, cur_rev)

    variants = []
    for md in rec.get("model_dirs") or []:
        md_rel = str(md.get("dir") or "").replace("\\", "/")
        prefix = md_rel[len(adir) + 1:] if adir and md_rel.startswith(adir + "/") else md_rel
        inner_stems = inner.get(md["dir"], set())
        # R38-F61：与 variant_scan._iter_source_variants 对称——同 stem 双格式（v1.obj+v1.glb）
        # 的读数名带格式标记，读侧也要按同规则拼，否则找不到文件。
        stem_exts: dict[str, set[str]] = {}
        for _n in (md.get("objs") or []) + (md.get("glbs") or []):
            _s = os.path.splitext(os.path.basename(str(_n).replace("\\", "/")))[0]
            stem_exts.setdefault(_s, set()).add(os.path.splitext(str(_n).replace("\\", "/"))[1].lower())
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            base_stem = os.path.splitext(os.path.basename(n))[0]
            inner_dup = base_stem in inner_stems
            read_stem = variant_readout_stem(md["dir"], n, base_stem in dups, inner_dup)
            if len(stem_exts.get(base_stem, set())) > 1:
                read_stem = f"{read_stem}{os.path.splitext(str(n).replace(r'\\', '/'))[1].lower()}"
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
            # 生成源 UV 岛数（720 §三② 归口）：只随读数透出，不进 ORDER 排序——
            # 混元批与 Tripo 批有无 UV 的组合差太大，硬排序会把零 UV 件全排到尾部假赢。
            # 带新鲜度（uv_uv freshness）：旧口径/缺指纹的岛数标注 unpinned/rev_skew/rev_retyped，
            # **跨源比岛数是不同量纲**（评审 B4-#3），同源内比较才有效。
            src_full = root / md["dir"] / n   # 源件盘上路径：n 相对 md["dir"]，拼出真源件给 src_sha 判据
            isl, isl_fresh, isl_basis = uv_islands_of(udir, read_stem, src_full)
            if isl is not None:
                variants[-1]["uv_islands"] = isl
                variants[-1]["uv_freshness"] = isl_fresh
                variants[-1]["uv_islands_basis"] = isl_basis
            variants[-1]["freshness"], variants[-1]["freshness_note"] = _fresh(rep)
    if not variants:
        return None
    groups = {}
    for v in variants:
        groups.setdefault(v["group"], []).append(v)
    pointer = registered_baseline(root, adir)
    warn = []
    for group in groups:
        ordered = sorted(groups[group], key=lambda v: tuple(
            [v["metrics"][k] for k in ORDER] + [v["metrics"]["boundary"], v["name"]]))
        cand = os.path.splitext(os.path.basename(ordered[0]["name"]))[0]
        # 可信子集 = 读数额与盘上源件指纹对得上（fresh）。存量全是 unpinned，
        # 重跑 part_peek 才会转 fresh——这是「名次能不能信」的唯一判别路径（docs/720）。
        trusted = {id(v): i for i, v in enumerate(
            [x for x in ordered if x["freshness"] == "fresh"], 1)}
        if ordered[0]["freshness"] != "fresh":
            nxt = next((v for v in ordered if id(v) in trusted), None)
            warn.append(f"{group}: #1（{cand}）读数非新鲜（{ordered[0]['freshness']}）"
                        + (f"，可信榜首是 {os.path.splitext(os.path.basename(nxt['name']))[0]}" if nxt
                           else "，本组无可信读数——重跑 variant_scan 后再选版"))
        # 同读数簇（docs/720 §三）：-uv / -2K / _副本 / 带动作 这类派生件与本版排序键全等，
        # 会被当成「另一版」占掉名次，且并列时由文件名字典序决出冠军。只标注，不删条目、不改指针。
        sig_of = {id(v): tuple(v["metrics"][k] for k in ORDER) + (v["metrics"]["boundary"],)
                  for v in ordered}
        for v in ordered:
            twins = [x for x in ordered if sig_of[id(x)] == sig_of[id(v)]]
            v["dup_n"] = len(twins)
            v["dup_of"] = os.path.splitext(os.path.basename(min((x["name"] for x in twins),
                                                                key=lambda s: (len(s), s))))[0]
        if ordered[0]["dup_n"] > 1:
            sib = [os.path.splitext(os.path.basename(x["name"]))[0] for x in ordered
                   if sig_of[id(x)] == sig_of[id(ordered[0])] and x is not ordered[0]]
            warn.append(f"{group}: #1（{cand}）与 {'、'.join(sib[:6])}"
                        + (f" 等 {len(sib)} 件" if len(sib) > 6 else "")
                        + " 排序键全等（同版派生件/重导出）——本组并列，"
                          "名次实由文件名字典序决出，不是这些版互比出来的")
        # 指针只属于某生成源：gen_fbx 路径里没有该源目录就不标它（多服饰防串）
        hit = any(pointer and os.path.splitext(pointer)[0] ==
                  os.path.splitext(os.path.basename(v["name"]))[0] for v in ordered)
        for i, v in enumerate(ordered, 1):
            v["rank"] = i
            v["is_baseline"] = (i == 1)
            v["rank_trusted"] = trusted.get(id(v), 0)
            v["trusted"] = id(v) in trusted
            v["registered_baseline"] = pointer if hit else ""
            v["pointer_matches"] = bool(hit and v["is_baseline"] and cand == pointer)
            v["basis"] = "按 docs/119 §五.2 焊接健康次序：非流形→绕向→碎裂率→焊后块（同批互比，无质量分）"
    return {
        "schema": 2,
        "asset": adir,
        "level": "topology",
        "freshness_tally": {s: sum(1 for v in variants if v["freshness"] == s)
                            for s in FRESH_STATES},
        "warn": warn,
        "metrics": [{"key": k, "label": lab, "lower_better": True} for k, lab in METRICS],
        "order": list(ORDER),
        "tie_break": list(TIE_BREAK),
        "caveat": CAVEAT,
        "variants": variants,
    }


def write_selection(root: Path, rec: dict, dups: set | None = None,
                    inner: dict | None = None, tool_root: Path | None = None) -> Path | None:
    sel = build(root, rec, dups, inner, tool_root=tool_root)
    if not sel:
        return None
    pdir = reports_root(tool_root or root) / "part" / sel["asset"]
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
    sel = build(root, rec, tool_root=ROOT)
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
        dst = write_selection(root, rec, tool_root=ROOT)
        print(f"[variant_select] 已落盘 {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
