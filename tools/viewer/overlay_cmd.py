# -*- coding: utf-8 -*-
"""tools/viewer/overlay_cmd.py — `run.py overlay` 参考立绘叠加领域实现（从 run.py 下沉）。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import registry  # noqa: E402
from proc_io import py_argv, read_json, run_capture  # noqa: E402
from paths_hash import sha256_of  # noqa: E402
from rigcheck_util import write_json, asset_dir_candidates, repo_rel  # noqa: E402
from infrastructure.registry import status_scan  # noqa: E402
from infrastructure.registry import run_runtime as rt  # noqa: E402
from tools.viewer import shotlib as _shotlib  # noqa: E402  截图标注（annotate_cells 已上移到 shotlib）


def _overlay_asset_glb(ad: Path):
    """资产目录 → (asset.json 路径, 当前指针 GLB 路径, refs 登记, files.primary_outfit)

    账本可能住成品区（2026-12-03 分层：单一权威 asset.json 在 rigcheck-dist），
    资产根没有就跨根认；指针按账本所在根解析（dist 账本 → dist 相对）。
    **dist 有账就认 dist**：ledger_path 是「own 优先」，搬家过渡期 assets 侧还留着
    旧账副本（todo 7 才 git rm），那份的 `绑定成品/` 指针已随清仓作废——
    overlay 读它 = 恒「指针件不存在」假跳过（2026-12-04 实测 --check 0/0 的根因）。
    """
    if ad.is_dir():
        bind = status_scan.auto_bind_root(ad.parent)
        aj = status_scan.ledger_path(ad, bind)
        if bind is not None:
            dist_aj = Path(bind) / ad.name / "asset.json"
            if dist_aj.is_file():
                aj = dist_aj
    else:
        aj = ad
    if not aj.is_file():
        return None, None, {}, ""
    meta = read_json(aj)
    files = meta.get("files") or {}
    glb = files.get("glb", "")
    primary = files.get("primary_outfit") or files.get("gen_outfit") or ""
    if not glb:
        return aj, None, meta.get("refs") or {}, primary
    if not Path(glb).is_absolute():
        # 指针按账本所在根解析（与 status_scan._resolve_ptr 同一查序）：
        # dist 账本里 files.glb 是 dist 根相对（千恋万花-丛雨/和服/…/x.glb），
        # 账本根 = 账本父的父；老资产根账本则相对扫描根。取第一个真在盘上的。
        ledger_root = aj.parent.parent if ad.is_dir() and aj.parent != ad else rt.ROOT
        cands = [Path(glb), rt.ROOT / glb, (ad / glb) if ad.is_dir() else None,
                 ledger_root / glb,
                 (ledger_root / ad.name / glb) if ad.is_dir() else None]
        hit = next((c for c in cands if c and c.exists()), None)
        glb = str(hit or (ledger_root / glb))
    return aj, glb, meta.get("refs") or {}, primary


def _overlay_ref(ad: Path, refs: dict, explicit: str = "", outfit: str = "",
                 primary_outfit: str = "") -> str:
    """基准立绘的取法顺序：命令行 --ref > 指定服装 refs.outfits.<服装>.character_art
    > files.primary_outfit 对应的服装 refs（主服装在顶层时回退 refs.character_art）
    > asset.json 的 refs.character_art。

    为什么要有登记：基准立绘是**资产的事实**，不是谁在命令行里敲的路径。
    落在 shell 历史里，换个人/换台机器就找不到「当时到底拿哪张图量的」。
    """
    if explicit:
        p = Path(explicit)
        return str(p if p.is_absolute() else (rt.ROOT / p))
    base = ad if ad.is_dir() else ad.parent
    if outfit:
        od = (refs.get("outfits") or {}).get(outfit) or {}
        rel = od.get("character_art") or ""
        return str(base / rel) if rel else ""
    if primary_outfit:
        od = (refs.get("outfits") or {}).get(primary_outfit) or {}
        rel = od.get("character_art") or ""
        if rel:
            return str(base / rel)
        # 主服装常常只在顶层 refs.character_art（docs/716 的合法形状）
        from rigcheck_util import implicit_main_outfit
        if implicit_main_outfit(refs, str(base)) == primary_outfit:
            rel = (refs or {}).get("character_art", "")
            return str(base / rel) if rel else ""
    rel = (refs or {}).get("character_art", "")
    if not rel:
        return ""
    return str(base / rel)


def _overlay_run(glb: str, ref: str, outdir: Path, view: str = "front",
                 front: str = "") -> tuple:
    """跑一次叠加，返回 (returncode, 读数 dict 或 None, 打印行)

    view=front|back：白模背板对照入口（docs/223）；front=±X/±Y 手工登记正面轴，
    不给则工具自判（骨架件走脚趾骨、白模走几何判据，低置信拒出数）。
    默认 front 时输出文件名不变（ref_overlay_<stem>.json），--check/--all 兼容。
    """
    p = Path(glb)
    tag = p.stem if view == "front" else f"{p.stem}_{view}"
    out_png = outdir / f"ref_overlay_{tag}.png"
    out_json = outdir / f"ref_overlay_{tag}.json"
    cmd = ["--model", str(p), "--ref", str(ref), "--out", str(out_png),
           "--json", str(out_json), "--view", view]
    if front:
        cmd += ["--front", front]
    res = rt.run_py("ref_overlay", cmd, label="ref_overlay")
    data = None
    if out_json.is_file():
        try:
            data = read_json(out_json)
        except ValueError:
            data = None
    if res.returncode == 0 and out_png.is_file() and data:
        _shotlib.annotate_cells(out_png, [], note="IoU=%.4f · 长宽比=%.4f · 躯干带误差 均%.1f%%/峰%.1f%%" % (
            data.get("iou", 0.0), data.get("aspect_ratio_model_over_ref", 0.0),
            data.get("torso_width_err_mean", 0.0) * 100.0,
            data.get("torso_width_err_max", 0.0) * 100.0), pos="top")
    return res.returncode, data, (res.stdout or "")


def cmd_overlay(a) -> int:
    """设定图正视图 叠 模型正视图：轮廓对照 + 辅助读数（**不进闸门**，见 docs/127）"""
    if getattr(a, "outfit", "") and (a.check or a.all):
        rt._die("--outfit 只用于单资产/单件叠加；--check/--all 按各资产主服装基准")
    outdir = Path(a.outdir) if a.outdir else rt.REPORTS
    outdir.mkdir(parents=True, exist_ok=True)

    # ---- 只查新鲜度：不重渲，看现有读数还作不作废（纯读文件，不开 Blender）----
    if a.check:
        from core import ref_overlay as _ro
        cur_tool = _ro._tool_version()
        rows, seen = [], set()
        # 账本搬家（2026-12-03）：资产目录住 rigcheck-assets / rigcheck-dist，主仓根 iterdir
        # 够不着（实测 --check 恒 0/0「无过期读数」= 假绿）。改走候选根枚举、按名去重。
        for base in asset_dir_candidates(rt.ROOT):
            for ad in sorted(base.iterdir()):
                if not ad.is_dir() or ad.name in seen or ad.name.startswith(("_", ".")):
                    continue
                seen.add(ad.name)
                aj, glb, refs, primary = _overlay_asset_glb(ad)
                if aj is None or not glb or not Path(glb).exists():
                    continue
                ref = _overlay_ref(ad, refs, "", primary_outfit=primary)
                jf = rt.REPORTS / f"ref_overlay_{Path(glb).stem}.json"
                if not jf.is_file():
                    rows.append((ad.name, "无读数", "还没量过"))
                    continue
                try:
                    d = read_json(jf)
                except ValueError:
                    rows.append((ad.name, "读数损坏", str(jf)))
                    continue
                why = []
                if d.get("glb_sha256") and d["glb_sha256"] != (sha256_of(glb, short=16) or ""):
                    why.append("交付件已换")
                if d.get("ref_sha256") and ref and Path(ref).exists() and d["ref_sha256"] != (sha256_of(ref, short=16) or ""):
                    why.append("基准立绘已换")
                if d.get("tool_version") and d["tool_version"] != cur_tool:
                    why.append(f"工具已变({d['tool_version']}→{cur_tool})，跨版本读数不可比")
                rows.append((ad.name, f"IoU {d.get('iou')}", "、".join(why) if why else "FRESH"))
        print("== 设定图叠加 读数新鲜度 ==")
        for n, v, w in rows:
            print(f"{n:<26}{v:<12}{w}")
        fresh = [r for r in rows if r[2] == "FRESH"]
        stale = [r for r in rows if r[2] not in ("FRESH", "还没量过")]
        none = [r for r in rows if r[2] == "还没量过"]
        print("\n" + f"{len(fresh)}/{len(rows)} 件读数新鲜"
              + (f"；{len(stale)} 件过期 → 重跑 `run.py overlay --all`" if stale else "；无过期读数"))
        if none:
            print(f"     另有 {len(none)} 件没量过：" + "、".join(r[0] for r in none))
        return 1 if stale else 0

    # ---- 全树刷一遍：登记了基准立绘的件都重测，并标出「读数已过期」的 ----
    if a.all:
        rows, skips, seen = [], [], set()
        # 同 --check（2026-12-04）：主仓根 iterdir 够不着嵌套仓里的资产目录，
        # 走候选根枚举、按名去重；ref 路径改 repo_rel（账本/立绘可能指 dist 根）。
        for base in asset_dir_candidates(rt.ROOT):
            for ad in sorted(base.iterdir()):
                if not ad.is_dir() or ad.name in seen or ad.name.startswith(("_", ".")):
                    continue
                seen.add(ad.name)
                aj, glb, refs, primary = _overlay_asset_glb(ad)
                if aj is None or not glb:
                    continue
                if not Path(glb).exists():
                    skips.append((ad.name, f"指针件不存在 {glb}"))
                    continue
                ref = _overlay_ref(ad, refs, "", primary_outfit=primary)
                if not ref or not Path(ref).exists():
                    skips.append((ad.name, "没登记基准立绘（asset.json 的 refs.character_art）"))
                    continue
                rc, data, out = _overlay_run(glb, ref, outdir)
                if rc != 0 or not data:
                    last = [x for x in out.splitlines() if x.strip()][-1:] or ["（无输出）"]
                    skips.append((ad.name, f"拒出数/失败：{last[0][:70]}"))
                    continue
                cur = sha256_of(glb, short=16) or ""
                stale = bool(cur and data.get("glb_sha256") and cur != data["glb_sha256"])
                rows.append({"asset": ad.name, "iou": data.get("iou"),
                             "torso_mean": data.get("torso_width_err_mean"),
                             "torso_max": data.get("torso_width_err_max"),
                             "aspect": data.get("aspect_ratio_model_over_ref"),
                             "pad": data.get("canvas_pad_px"), "clipped": data.get("model_clipped"),
                             "tool_version": data.get("tool_version"),
                             "glb_sha256": data.get("glb_sha256"), "glb_sha256_now": cur,
                             "stale": stale, "ref": repo_rel(ref)})
        print("== 设定图叠加 全树刷新 ==")
        print(f"{'资产':<14}{'IoU':>7}  {'躯干均/峰':>12}  {'长宽比':>7}  {'补白':>6}  状态")
        for r in rows:
            st = "STALE(文件已换)" if r["stale"] else "OK"
            print(f"{r['asset']:<14}{r['iou']:>7.4f}  {r['torso_mean']*100:>5.1f}%/{r['torso_max']*100:>4.1f}%  "
                  f"{r['aspect']:>7.3f}  {r['pad']:>6}  {st}")
        for n, why in skips:
            print(f"{n:<14}{'—':>7}  {'—':>12}  {'—':>7}  {'—':>6}  跳过：{why}")
        summ = {"date": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "rows": rows, "skipped": [{"asset": n, "reason": w} for n, w in skips]}
        write_json(outdir / "ref_overlay_all.json", summ, indent=2)
        print("\n汇总 → " + str(outdir / "ref_overlay_all.json"))
        return 0

    glb = a.glb
    ad = Path(a.asset) if a.asset else None
    if ad is not None:
        aj, auto_glb, refs, primary = _overlay_asset_glb(ad)
        if aj is None:
            rt._die(f"找不到 {aj}")
        if not glb:
            if not auto_glb:
                rt._die(f"{aj} 里没有 files.glb")
            glb = auto_glb
            print(f"指针件: {glb}")
        if not a.ref and (a.outfit or not a.glb):
            a.ref = _overlay_ref(ad, refs, "", a.outfit, primary)
            if a.outfit and not a.ref:
                rt._die(f"asset.json 的 refs.outfits.{a.outfit}.character_art 未登记")
            if a.outfit:
                print(f"服装基准: {a.outfit} → {a.ref}")
    if not glb:
        rt._die("需要 --glb 或 --asset")
    p = Path(glb)
    r = Path(a.ref) if a.ref else None
    if not p.exists():
        rt._die(f"找不到 {p}")
    if not r or not r.exists():
        hint = "asset.json 的 refs.character_art"
        if a.outfit:
            hint = f"asset.json 的 refs.outfits.{a.outfit}.character_art"
        rt._die(f"需要 --ref（单张竖版立绘/设定图），或先在 {hint} 里登记")
    rc, data, out = _overlay_run(str(p), str(r), outdir,
                                 view=getattr(a, "view", "front") or "front",
                                 front=getattr(a, "front", "") or "")
    for ln in out.splitlines():
        print(ln)
    return rc
