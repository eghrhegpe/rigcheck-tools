# -*- coding: utf-8 -*-
"""variant_scan.py — 变体批量登记，把 119 §五 的规范落成盘上 JSON（142/E2）。

    python _rigcheck\\variant_scan.py                 # 全树
    python _rigcheck\\variant_scan.py --asset 千恋万花-朝武芳乃   # 单资产
    python _rigcheck\\variant_scan.py --force         # 重算已存在的读数

为什么存在：119 §五 要求「4 变体全保留全登记、两两比」，但 part_peek 的 --json
从来没人传，盘上 0 份逐件读数（142 调研③）。本脚本不做新判据——只是把
part_peek / obj_diff.diff_json / glb_uv_peek 的既有读数按契约路径扫一遍存下来，
供 viewer F2/F3/F6 只读呈现（红线①：viewer 不算指标，脚本现成数落盘即契约）。

落盘契约（docs/142 §E2，viewer /api/partmap|/api/uv 按此 glob，别处不扫）：
    reports/part/<资产目录名>/<件名>_parts.json     逐件体检（part_peek analyze，.obj/.glb 同口径）
    reports/part/<资产目录名>/_diff_<A>__<B>.json   同目录两两 Δ（diff_json，仅 OBJ 对）
    reports/part/<资产目录名>/_selection.json       同批基准版线索（variant_select，只读 above parts，无质量分）
    reports/uv/<资产目录名>/<glb名>_uv.json         指针 GLB 的 UV 读数（glb_uv_peek）
    与 <资产>/.work/variants/（genintake 私有现势快照，docs/705）同 part_peek 源、不同消费方，非两份独立读数。

2026-12-01（docs/704）：GLB 变体也进逐件体检（Tripo 智能网格纯 GLB 源）；Δ 表暂只做 OBJ 对。
纯 Python、不开 Blender；OBJ 上万顶点时 part_peek 焊接模拟秒级，全树一轮 <1min。
"""
import argparse
import itertools
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import part_peek          # noqa: E402  analyze(path) -> dict
import obj_diff           # noqa: E402  diff_json(a, b) -> dict

_VREV = re.compile(r"[-_]v\d+$")


def diff_mode(ra: str, rb: str) -> str:
    """对照口径：同一母版的重出（只差 -vN/_vN 尾缀）算 rev，其余算 variant。"""
    stem = lambda x: os.path.splitext(os.path.basename(x))[0]
    sa, sb = stem(ra), stem(rb)
    return "rev" if sa != sb and _VREV.sub("", sa) == _VREV.sub("", sb) else "variant"
import uv_peek            # noqa: E402  main(path, json_out=...)（OBJ 生成源 UV 归口，720 §三②）
import glb_uv_peek        # noqa: E402  main(path, json_out=...)
import variant_select     # noqa: E402  write_selection(root, rec, dups) -> Path | None
from status_scan import scan_tree   # noqa: E402
from rigcheck_util import (duplicate_variant_scope, repo_rel, reports_root, resolve,  # noqa: E402
                           variant_readout_stem)


def _want(dst: Path, src: Path, force: bool) -> bool:
    if force or not dst.exists():
        return True
    return dst.stat().st_mtime < src.stat().st_mtime   # 源件更新过才重算


def _iter_source_variants(root: Path, rec: dict, dups: set, inner: dict):
    """逐件 yield (path, rel, stem)：model_dirs 全部源件（OBJ+GLB，各自 sorted）统一出口。

    L1（2026-12-02 评审）：parts / diff / UV 三处循环原来各自 for md in model_dirs +
    variant_readout_stem（同一段判定抄 3 遍），改判据时漏一处就分叉。三处差异都留在
    调用方表达：diff 只吃 OBJ 且按 sorted(objs) 相邻/组合配对（不从本生成器过滤，
    那会丢 sorted 顺序保证）；UV 吃 objs+glbs。
    惰性：每 model_dir 内联构造，不预收集全树——保持「三处各扫各的」现存语义，
    中途文件增删时各循环的可见集合互不影响。

    R38-F61：同一 model_dir 里 `v1.obj` 与 `v1.glb`（同一 stem、不同格式，同一变体的两种
    落盘）共用一个 stem → 两件写进**同一个** `<stem>_parts.json`，后扫的覆盖先扫的。这里
    按 stem 预检本源内的格式冲突，命中就给 stem 加 `.obj/.glb` 格式标记（重名前缀叠加时
    仍以 variant_readout_stem 的前缀为准，格式标记贴在 stem 尾）。注意 duplicate_variant_scope
    已按 (stem,ext) 判重名，obj/glb 不再互判「重名」——这里是补它管不到的「读数落盘路径
    只有 stem 不含扩展名」这一层。
    """
    for md in rec.get("model_dirs") or []:
        mdp = root / md["dir"]
        names = (md.get("objs") or []) + (md.get("glbs") or [])
        # 本源内 stem→扩展名集合：命中 >1 扩展名的 stem 才需要在读数名里标格式
        stem_exts: dict[str, set[str]] = {}
        for n in names:
            stem = os.path.splitext(os.path.basename(str(n).replace("\\", "/")))[0]
            stem_exts.setdefault(stem, set()).add(os.path.splitext(str(n).replace("\\", "/"))[1].lower())
        for o in sorted(mdp / n for n in names):
            rel = str(o.relative_to(mdp)).replace("\\", "/")
            stem = variant_readout_stem(
                md["dir"], rel, o.stem in dups, o.stem in inner.get(md["dir"], set()))
            if len(stem_exts.get(o.stem, set())) > 1:
                stem = f"{stem}{o.suffix.lower()}"   # 同 stem 双格式：读数名标格式，免互相覆盖
            yield o, rel, stem


def scan_asset(root: Path, rec: dict, force: bool, no_diff: bool,
               tool_root: Path | None = None) -> dict:
    """`root` 是资产根（源件/账本）；读数只落 reports，落点由 `tool_root` 决定。

    六仓分治后两者常不在一棵树：老调用/临时树是单仓布局（root 自己带 reports），
    生产 main 显式传脚本位置推导的 ROOT，资产根换成 rigcheck-assets 也不会写错地方。
    """
    adir = rec["dir"]
    out = {"asset": adir, "parts": 0, "glbs": 0, "diffs": 0, "uv": 0, "skipped": 0, "selection": 0}
    rep = reports_root(tool_root or root)
    pdir = rep / "part" / adir
    udir = rep / "uv" / adir
    dups, inner = duplicate_variant_scope(rec)   # 多服饰/同源子目录重名：读数防互相覆盖（docs/714、715 B4）

    # ── 白模逐件：model_dirs（E1b 新字段）──（源件遍历走 _iter_source_variants，L1 单源）
    for o, rel, stem in _iter_source_variants(root, rec, dups, inner):
        dst = pdir / (stem + "_parts.json")
        if not _want(dst, o, force):
            out["skipped"] += 1
            continue
        os.makedirs(pdir, exist_ok=True)
        rep = part_peek.analyze(str(o))   # 2026-12-01：part_peek 已支持 .glb（docs/704）
        dst.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        out["parts"] += 1
        if o.suffix.lower() == ".glb":
            out["glbs"] += 1

    # ── 同目录两两 Δ（119 §五）；>6 版只比相邻对，防组合爆炸 ──
    # diff 只吃 OBJ 对且按 model_dir 分组（跨目录不比），objs 的 sorted 序决定相邻对语义——
    # 所以这条循环**不**走 _iter_source_variants（objs+glbs 混流会丢配对口径），就地构造。
    if not no_diff:
        for md in rec.get("model_dirs") or []:
            mdp = root / md["dir"]
            objs = sorted(mdp / n for n in md.get("objs") or [])
            if len(objs) < 2:
                continue
            pairs = list(itertools.combinations(objs, 2)) if len(objs) <= 6 \
                else list(zip(objs, objs[1:]))
            for a, b in pairs:
                # 多服饰跨源同名件 / 同源不同子目录重名：Δ 文件名同样得带区分前缀
                ra, rb = str(a.relative_to(mdp)).replace("\\", "/"), str(b.relative_to(mdp)).replace("\\", "/")
                sa = variant_readout_stem(
                    md["dir"], ra, a.stem in dups, a.stem in inner.get(md["dir"], set()))
                sb = variant_readout_stem(
                    md["dir"], rb, b.stem in dups, b.stem in inner.get(md["dir"], set()))
                dst = pdir / f"_diff_{sa}__{sb}.json"
                if not _want(dst, max(a, b, key=lambda p: p.stat().st_mtime), force):
                    out["skipped"] += 1
                    continue
                os.makedirs(pdir, exist_ok=True)
                dst.write_text(json.dumps(obj_diff.diff_json(str(a), str(b),
                                                         mode=diff_mode(ra, rb)),
                                          ensure_ascii=False, indent=1), encoding="utf-8")
                out["diffs"] += 1

    # ── 生成源变体的 UV 读数（720 §三②「生成源 UV 读数没归口」收口）：
    #    OBJ 走 uv_peek（带 tool_rev+src_sha，2026-12-02 评审补指纹）、GLB 走 glb_uv_peek，
    #    统一落 reports/uv/<资产>/，stem 复用 variant_readout_stem（跨源同名防覆盖，715 B4）。
    for o, rel, stem in _iter_source_variants(root, rec, dups, inner):
        udst = udir / (stem + "_uv.json")
        if not _want(udst, o, force):
            out["skipped"] += 1
            continue
        os.makedirs(udir, exist_ok=True)
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):   # 探针打印不进汇总
            if o.suffix.lower() == ".glb":
                # uvmap 出图与 JSON 同名同目录（--uvmap 的 PNG 不进库，720 判据）：
                # 缺图时 UV 页热区给可复制出图命令，不再是「无岛分色图」死区（茉子 v4-2k 实锤，C2）。
                glb_uv_peek.main(str(o), json_out=str(udst), uvmap_out=str(udst.with_suffix(".png")))
            else:
                uv_peek.main(str(o), json_out=str(udst))
        out["uv"] += 1

    # ── 同批基准版线索（docs/717）——UV 读数落定后再聚合，uv_islands/uv_freshness 才是现算的 ──
    # （write_selection 内部读 UV 读数 uv_islands_of；放 UV 循环前会拿到旧 json——
    #   e388093 修过的顺序 bug，重构不许退回。
#   注：该哈希属 2026-12-03 压缩前的工具仓历史，已不可解析；
#   「UV 循环先于 selection 聚合」这条判据现以本行注释与代码为准。）
    if variant_select.write_selection(root, rec, dups, inner, tool_root=tool_root):
        out["selection"] += 1

    # ── 指针 GLB 的 UV 读数（F6）：认 files.glb.raw，不猜文件名（红线③）──
    glb = ((rec.get("files") or {}).get("glb") or {})
    if glb.get("exists") and glb.get("path"):
        gp = resolve(glb["path"])   # status 的 files.*.path 已改仓内相对（docs/217）
        dst = udir / (gp.stem + "_uv.json")
        if _want(dst, gp, force):
            os.makedirs(udir, exist_ok=True)
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):   # 探针打印不进汇总
                # 指针件与生成源变体同一口径：--uvmap 出图与 JSON 同名同目录（PNG 不进库，720 判据），
                # 缺图时 UV 页热区给可复制出图命令，不再「无岛分色图」死区（茉子 v4-2k 实锤，C2）。
                glb_uv_peek.main(str(gp), json_out=str(dst), uvmap_out=str(dst.with_suffix(".png")))
            out["uv"] += 1
        else:
            out["skipped"] += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--asset", default=None, help="只扫这一个（目录名）")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-diff", action="store_true", help="跳过两两 Δ（只补 parts/uv）")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    doc = scan_tree(root)
    rows = []
    for rec in doc["assets"]:
        if a.asset and rec["dir"] != a.asset:
            continue
        try:
            rows.append(scan_asset(root, rec, a.force, a.no_diff, tool_root=ROOT))
        except Exception as e:
            rows.append({"asset": rec["dir"], "error": repr(e)})
    tot = {k: sum(r.get(k, 0) for r in rows) for k in ("parts", "glbs", "diffs", "uv", "skipped", "selection")}
    for r in rows:
        if r.get("error"):
            print(f"[variant_scan] {r['asset']}: !! {r['error']}")
        else:
            print(f"[variant_scan] {r['asset']}: parts={r['parts']} (glb={r['glbs']}) "
                  f"diffs={r['diffs']} uv={r['uv']} skip={r['skipped']} sel={r['selection']}")
    print(f"[variant_scan] 合计 parts={tot['parts']} (glb={tot['glbs']}) diffs={tot['diffs']} "
          f"uv={tot['uv']} skip={tot['skipped']} sel={tot['selection']} → reports/part/ reports/uv/")
    return 1 if any(r.get("error") for r in rows) else 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
