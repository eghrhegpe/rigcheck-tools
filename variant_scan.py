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
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import part_peek          # noqa: E402  analyze(path) -> dict
import obj_diff           # noqa: E402  diff_json(a, b) -> dict
import uv_peek            # noqa: E402  main(path, json_out=...)（OBJ 生成源 UV 归口，720 §三②）
import glb_uv_peek        # noqa: E402  main(path, json_out=...)
import variant_select     # noqa: E402  write_selection(root, rec, dups) -> Path | None
from status_scan import scan_tree   # noqa: E402
from rigcheck_util import duplicate_variant_scope, repo_rel, resolve, variant_readout_stem   # noqa: E402


def _want(dst: Path, src: Path, force: bool) -> bool:
    if force or not dst.exists():
        return True
    return dst.stat().st_mtime < src.stat().st_mtime   # 源件更新过才重算


def scan_asset(root: Path, rec: dict, force: bool, no_diff: bool) -> dict:
    adir = rec["dir"]
    out = {"asset": adir, "parts": 0, "glbs": 0, "diffs": 0, "uv": 0, "skipped": 0, "selection": 0}
    pdir = root / "_rigcheck" / "reports" / "part" / adir
    udir = root / "_rigcheck" / "reports" / "uv" / adir
    dups, inner = duplicate_variant_scope(rec)   # 多服饰/同源子目录重名：读数防互相覆盖（docs/714、715 B4）

    # ── 白模逐件：model_dirs（E1b 新字段）──
    for md in rec.get("model_dirs") or []:
        mdp = root / md["dir"]
        objs = sorted(mdp / n for n in md.get("objs") or [])
        glbs = sorted(mdp / n for n in md.get("glbs") or [])
        for o in objs + glbs:
            rel = str(o.relative_to(mdp)).replace("\\", "/")
            inner_dup = o.stem in inner.get(md["dir"], set())
            stem = variant_readout_stem(md["dir"], rel, o.stem in dups, inner_dup)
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
        # 同目录两两 Δ（119 §五）；>6 版只比相邻对，防组合爆炸
        if not no_diff and len(objs) >= 2:
            pairs = list(itertools.combinations(objs, 2)) if len(objs) <= 6 \
                else list(zip(objs, objs[1:]))
            for a, b in pairs:
                # 多服饰跨源同名件 / 同源不同子目录重名：Δ 文件名同样得带区分前缀
                sa = variant_readout_stem(
                    md["dir"], str(a.relative_to(mdp)).replace("\\", "/"),
                    a.stem in dups, a.stem in inner.get(md["dir"], set()))
                sb = variant_readout_stem(
                    md["dir"], str(b.relative_to(mdp)).replace("\\", "/"),
                    b.stem in dups, b.stem in inner.get(md["dir"], set()))
                dst = pdir / f"_diff_{sa}__{sb}.json"
                if not _want(dst, max(a, b, key=lambda p: p.stat().st_mtime), force):
                    out["skipped"] += 1
                    continue
                os.makedirs(pdir, exist_ok=True)
                dst.write_text(json.dumps(obj_diff.diff_json(str(a), str(b)),
                                          ensure_ascii=False, indent=1), encoding="utf-8")
                out["diffs"] += 1
        # 同批基准版线索（docs/717）：只读上面落盘的 parts.json 聚合，不重算几何、不给质量分。
        # 每次扫描都覆写——排序随新变体/重算读数变化时不需要额外缓存失效判断。
        # 注意顺序：write_selection 内部会读 UV 读数（uv_islands_of），所以 selection
        # 必须在下方 UV 循环**之后**跑——原来放这里，--force 重算读数时 selection 拿到的
        # 还是旧 UV json（freshness 判旧，评审 B4-#2 实测复现过一轮）。
        # 挪法：本循环只先落 parts/diffs，selection 统一延后到 UV 循环后（见 scan_asset 尾部）。

    # ── 生成源变体的 UV 读数（720 §三②「生成源 UV 读数没归口」收口）：
    #    OBJ 走 uv_peek（带 tool_rev+src_sha，2026-12-02 评审补指纹）、GLB 走 glb_uv_peek，
    #    统一落 reports/uv/<资产>/，stem 复用 variant_readout_stem（跨源同名防覆盖，715 B4）。
    for md in rec.get("model_dirs") or []:
        mdp = root / md["dir"]
        objs = sorted(mdp / n for n in md.get("objs") or [])
        glbs = sorted(mdp / n for n in md.get("glbs") or [])
        for o in objs + glbs:
            rel = str(o.relative_to(mdp)).replace("\\", "/")
            inner_dup = o.stem in inner.get(md["dir"], set())
            stem = variant_readout_stem(md["dir"], rel, o.stem in dups, inner_dup)
            udst = udir / (stem + "_uv.json")
            if not _want(udst, o, force):
                out["skipped"] += 1
                continue
            os.makedirs(udir, exist_ok=True)
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):   # 探针打印不进汇总
                if o.suffix.lower() == ".glb":
                    glb_uv_peek.main(str(o), json_out=str(udst))
                else:
                    uv_peek.main(str(o), json_out=str(udst))
            out["uv"] += 1

    # ── 同批基准版线索（docs/717）——UV 读数落定后再聚合，uv_islands/uv_freshness 才是现算的 ──
    if variant_select.write_selection(root, rec, dups, inner):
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
                glb_uv_peek.main(str(gp), json_out=str(dst))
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
            rows.append(scan_asset(root, rec, a.force, a.no_diff))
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
