"""四宫格视觉回归（VRT）报告。

同一机位、同一视图的两次渲染并排：
  左上 基线  右上 当前
  左下 差异热力图  右下 指标与判级

判据与 C2 record-only 口径一致：
  地板 FLOOR_PX（默认 2px，抗锯齿/亚像素余量）
  连续超差行数 >= RUN_MIN（默认 3）才判红；单行发丝/边缘尖峰不判红。

用法：
  python3 vrt_report.py --baseline DIR --current DIR --out DIR [--view front]
  python3 vrt_report.py --selfcheck
"""
from __future__ import annotations

import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -P 不把脚本目录放进 sys.path

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
import paths
from schema_constants import CONTACT_INDEX_SCHEMA, FAMILY_SCHEMA, VRT_INDEX_SCHEMA

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import view_selfcheck as V  # noqa: E402
import edge_diff as E  # noqa: E402
from core.geom import longest_run as core_longest_run

FLOOR_PX = 2
RUN_MIN = 3


def longest_run(dev: np.ndarray, threshold: int) -> int:
    return core_longest_run(dev, threshold)   # 唯一实现：core.geom.longest_run


def measure(baseline: Path, current: Path, view: str = "front") -> dict:
    b, _, _ = V.resolve_views(baseline)
    c, _, _ = V.resolve_views(current)
    if view not in b or view not in c:
        raise SystemExit(f"view {view} 不在 {baseline} / {current} 中")
    mb = V.load_mask(b[view])
    mc = V.load_mask(c[view])
    m = E.compare_masks(mb, mc, None)
    m.update({"view": view, "baseline": str(baseline), "current": str(current)})
    return m






def make_evidence_panel(current: Path, out: Path, view: str, boxes: list, title: str) -> dict:
    """无 baseline 的降级图：current + 红框；boxes=[{bbox:[x0,y0,x1,y1],px}]。"""
    c, _, _ = V.resolve_views(current)
    im = Image.open(c[view]).convert("RGB")
    dr = ImageDraw.Draw(im)
    for b in boxes[:3]:
        x0, y0, x1, y1 = [int(v) for v in b["bbox"]]
        dr.rectangle([x0, y0, x1, y1], outline="#ff0044", width=max(2, im.width // 512))
        dr.text((x0 + 3, max(0, y0 - 12)), f"{b.get('px', '')}px", fill="#ff0044")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{view}_evidence.png"
    im.save(path)
    meta = {"view": view, "title": title, "boxes": boxes[:3], "panel": str(path),
            "current": str(current)}
    (out / f"{view}_evidence.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    _write_vrt_index(out, asset=current.name)
    return meta




def index_violations(doc: dict) -> list[str]:
    """contact_index/v2 硬约束：几何只有一份。

    `info.selfcheck` 存在时 `info.views` 必须缺省；两者并存就是第二份几何副本，
    v2 一律判违反（写入时直接拒绝，audit 见同一函数报错）。
    """
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    out = []
    if info.get("selfcheck") and info.get("views"):
        out.append("info.selfcheck 与 info.views 并存（v2 只允许引用，不允许副本）")
    return out


def make_contact_sheet(shots: Path, out: Path, checks: list, title: str = "evidence sheet",
                      view_stats: dict | None = None, geometry_ref: Path | str | None = None) -> Path:
    """evidence sheet：4 视图 2×2、3 视图 3×1、2 视图 2×1；排版交给 sheet.py（index 模式）。

    view_stats 传入 `selfcheck.views` 时，contact 不再自己重算 bbox/fg/ncomp；
    只有 profiles 需要掩膜，属于展示层派生，不冒充 evidence。
    geometry_ref 指向 selfcheck.json 时，contact_index 不复制 views 几何，只记引用；
    sheet.py 渲染信息卡时从该文件读 views。独立调用没有 ref 时保留旧快照。
    """
    import sheet as CS
    import view_contract as VC
    paths, _, _ = V.resolve_views(shots)
    views = CS.diagnostic_order(VC.order(paths))
    if not views:
        # 空目录 / 只剩 facing.json 时旧代码直接 stats[views[0]] 崩成 IndexError，
        # 判词是「list index out of range」——看不出是「一张图都没有」。
        # 12-12 CI 实测：shots 没同步过来，红得像渲染 bug。
        raise ValueError(f"没有可排版的视图：{shots} 里没有 PNG（facing.json 不算视图）")
    # 3 视图 3×1；5 视图（四正交 + q34）按 3+2 一页；其余 2×N。
    # max_rows=2 下若 5 张走 2 列会切出第二页（contact_sheet_p2），而交付只认 contact_sheet.png。
    cols = 3 if len(views) in (3, 5) else 2
    masks = {v: V.load_mask(paths[v]) for v in views}
    stats = {v: (view_stats or {}).get(v) or V.view_stats(masks[v]) for v in views}
    profiles = {}
    for v, m in masks.items():
        rows_y = m.sum(axis=1).astype(float)
        edges = np.linspace(0, len(rows_y), 129).astype(int)
        profiles[v] = [round(float(rows_y[a:b].max()) / max(1, m.shape[1]), 3)
                       if b > a else 0.0 for a, b in zip(edges[:-1], edges[1:])]
    def _cv(cid):
        return next((c.get("values") or {} for c in checks or [] if c.get("id") == cid), {})

    tops = [stats[v]["bbox"][1] for v in views if np.isfinite(stats[v]["bbox"][1])]
    bots = [stats[v]["bbox"][3] for v in views if np.isfinite(stats[v]["bbox"][3])]
    top = int(np.median(tops)) if tops else 0
    bot = int(np.median(bots)) if bots else 0
    c1v, c2v, c3v, c4v, c6v = _cv("C1"), _cv("C2"), _cv("C3"), _cv("C4"), _cv("C6")
    side = {}
    try:
        sp = shots / "pose_sidecar.json"
        if sp.exists():
            side = json.loads(sp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        side = {}
    from shot import shot_meta as SMETA
    _verdict = ("FAIL" if any(c.get("level") == "fail" for c in checks or []) else
                "WARN" if any(c.get("level") == "warn" for c in checks or []) else "PASS")
    _when = side.get("rendered_at") or SMETA.when_string()
    _mf = SMETA.meta_fields(asset=side.get("source_name") or shots.name, verdict=_verdict,
                            key="%d images" % len(views), sha=side.get("source_sha8") or "",
                            tool="shot_turnaround", rev=str(side.get("tool_rev") or 6),
                            when=_when)
    info = {
        "view_order": list(views),
        "meta": SMETA.meta_line(asset=_mf["asset"], verdict=_mf["verdict"], key=_mf["key"],
                                sha=_mf["sha8"], tool=_mf["tool"], rev=_mf["rev"],
                                when=_mf["when"]),
        "meta_parts": _mf,
        "rig": side.get("rig") or {},
        "pose": {"hash": side.get("pose_hash"), "mode": side.get("pose_mode")},
        "subtitle": f"{stats[views[0]]['size'][0]}² · {len(views)} views · {len(checks or [])} checks",
        "verdict": ("FAIL" if any(c.get("level") == "fail" for c in checks or []) else
                    "WARN" if any(c.get("level") == "warn" for c in checks or []) else "PASS"),
        "size": stats[views[0]]["size"][0],
        "views": {v: {"bbox": stats[v]["bbox"], "fg_frac": stats[v]["fg_frac"],
                      "ncomp": stats[v]["ncomp"]} for v in views},
        "profiles": profiles,        "guides": {"top": top, "bottom": bot},
        "anchors": {"top": top, "bottom": bot, "height": bot - top,
                    "canvas": stats[views[0]]["size"][0],
                    "c1": {"dtop": c1v.get("dtop"), "dbot": c1v.get("dbot"), "tol": c1v.get("tol")},
                    "c3": {"iou": c3v.get("iou"), "iou_full": c3v.get("iou_full"),
                           "head_frac": c3v.get("head_frac_cropped")},
                    "c4": c4v.get("counts") or {},
                    "c6": {"deltae_max": c6v.get("deltae_max"),
                           "mean_color_deltae_max": c6v.get("mean_color_deltae_max")}},
        "checks": [{"id": c.get("id"), "level": c.get("level"),
                    "summary": c.get("summary") or c.get("cause") or ""} for c in checks or []],
        "edge": {"max_px": c2v.get("edge_max_px"), "max_run": c2v.get("edge_max_run"),
                 "flagged": c2v.get("edge_flagged_views") or []},
        "top_labels": True,
    }
    if geometry_ref:
        info["selfcheck"] = str(geometry_ref)
        info.pop("views", None)
    rows, status = [], {}
    for c in checks or []:
        if c.get("level") not in ("fail", "warn"):
            continue
        for e in c.get("evidence") or []:
            for v in (e.get("view"), *(e.get("views") or [])):
                if v:
                    status.setdefault(v, []).append(f"{c['id']} {c['level']} {c.get('cause','')}".strip())
        for v, d in ((c.get("values") or {}).get("edge_detail") or {}).items():
            if d.get("verdict") in ("FAIL", "WARN"):
                status.setdefault(v, []).append(f"{c['id']} {d['verdict']} edge_dev")
    for i in range(0, len(views), cols):
        chunk = views[i:i + cols]
        row = {"state": "", "tiles": {}, "labels": {},
               "allow_blank": len(chunk) < cols}   # 末行不满列 = 版式空位，不是缺证
        for j, v in enumerate(chunk):
            key = f"c{j}"
            row["tiles"][key] = str(paths[v])
            tags = status.get(v, [])
            row["labels"][key] = v + (" · " + " / ".join(tags[:2]) if tags else " · pass")
        rows.append(row)
    out.mkdir(parents=True, exist_ok=True)
    idx = out / "contact_index.json"
    verdict = "FAIL" if any(c.get("level") == "fail" for c in checks or []) else (
        "WARN" if any(c.get("level") == "warn" for c in checks or []) else "PASS")
    doc = {"schema": CONTACT_INDEX_SCHEMA,
           "generated": datetime.now().isoformat(timespec="seconds"),
           "asset": shots.name,
           "title": title, "verdict": verdict,
           "columns": [f"c{i}" for i in range(cols)],
           "rows": rows, "top_labels": True,
           "info": info}
    bad = index_violations(doc)
    if bad:
        # v2 写入时硬拒绝：宁可不产卡，也不产两套几何。
        raise ValueError(f"contact_index v2 违约：{'；'.join(bad)}")
    idx.write_text(json.dumps(doc, ensure_ascii=False, indent=2))
    panel = out / "contact_sheet.png"
    CS.main(["--index", str(idx), "--out", str(panel), "--cols", str(cols),
             "--tile-w", "560" if cols == 3 else "520",
             "--title", title, "--max-rows", "2", "--info-w", "430",
                "--caller", "vrt_report"])
    # contact 是派生证据，也必须进 raw manifest；否则 shot_audit 会把它判成“来历不明 PNG”。
    try:
        import shotlib as _S
        from PIL import Image as _Img
        w, h = _Img.open(panel).size
        _S.stamp(out, [str(panel)], "vrt_report", 1, view="contact", res=(w, h),
                 extra={"derived_from": [str(paths[v]) for v in views]})
    except Exception as e:
        print(f"CONTACT_STAMP_ERROR {e}")
    return panel


def make_family_sheet(family: str, members: list, out: Path) -> Path:
    """同源变体族表：一行一个变体，三列视图，右栏列全量成员/verdict。"""
    members = [Path(m) for m in members]
    rep_dir = members[0]
    rep_checks = []
    if (rep_dir / "selfcheck.json").exists():
        rep_checks = json.loads((rep_dir / "selfcheck.json").read_text()).get("checks") or []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        make_contact_sheet(rep_dir, tmp, rep_checks, title=family)
        info = json.loads((tmp / "contact_index.json").read_text())["info"]
    rows, variants = [], []
    for d in members:
        sc = json.loads((d / "selfcheck.json").read_text()) if (d / "selfcheck.json").exists() else {}
        verdict = sc.get("verdict") or "?"
        checks = {c.get("id"): c.get("level") for c in (sc.get("checks") or [])
                  if c.get("id")}
        paths, _, _ = V.resolve_views(d)
        row = {"state": d.name, "read": verdict, "tiles": {}, "labels": {}}
        for j, v in enumerate(("front", "right", "back")):
            if v in paths:
                row["tiles"][f"c{j}"] = str(paths[v])
                row["labels"][f"c{j}"] = f"{d.name} · {v}｜{verdict}"
        rows.append(row)
        variants.append({"name": d.name, "verdict": verdict, "checks": checks})
    info["family"] = family
    info["subtitle"] = f"{family} · {len(members)} variants · 3 views"
    info["verdict"] = ("FAIL" if any(v["verdict"] == "FAIL" for v in variants) else
                       "WARN" if any(v["verdict"] == "WARN" for v in variants) else "PASS")
    out.mkdir(parents=True, exist_ok=True)
    idx = out / "contact_index.json"
    idx.write_text(json.dumps({"schema": CONTACT_INDEX_SCHEMA,
                               "generated": datetime.now().isoformat(timespec="seconds"),
                               "asset": family,
                               "title": f"family {family}", "verdict": info["verdict"],
                               "columns": ["c0", "c1", "c2"], "rows": rows, "info": info},
                              ensure_ascii=False, indent=2))
    page_size = 6
    page_count = (len(rows) + page_size - 1) // page_size
    base = out / "contact_sheet.png"
    pages = ([base] if page_count == 1 else
             [out / f"contact_sheet_p{i}.png" for i in range(1, page_count + 1)])
    import sheet as CS                      # 同 make_contact_sheet：本函数自己取，别指望调用方的局部名
    for pi in range(page_count):
        start, end = pi * page_size, min(len(rows), (pi + 1) * page_size)
        chunk = rows[start:end]
        page_info = dict(info)
        page_info["page"] = {"index": pi + 1, "count": page_count,
                             "total": len(rows), "members": variants[start:end],
                             "next": os.path.basename(str(pages[pi + 1])) if pi + 1 < page_count else ""}
        page_idx = out / f"contact_index_p{pi + 1}.json"
        page_idx.write_text(json.dumps({"schema": CONTACT_INDEX_SCHEMA,
                                        "generated": datetime.now().isoformat(timespec="seconds"),
                                        "asset": family,
                                        "title": f"family {family}", "verdict": info["verdict"],
                                        "columns": ["c0", "c1", "c2"], "rows": chunk,
                                        "info": page_info}, ensure_ascii=False, indent=2))
        CS.main(["--index", str(page_idx), "--out", str(pages[pi]), "--cols", "3",
                 "--tile-w", "360", "--title", f"family {family}",
                 "--max-rows", "0", "--info-w", "430", "--caller", "vrt_report"])
    (out / "family.json").write_text(json.dumps({
        "schema": FAMILY_SCHEMA, "generated": datetime.now().isoformat(timespec="seconds"),
        "family": family, "view_order": ["front", "right", "back"],
        "members": variants, "pages": [str(p) for p in pages]},
        ensure_ascii=False, indent=2))
    return pages


def make_palette_panel(shots: Path, out: Path, checks: list) -> Path:
    """C6 色板证据：每视图 top 6 量化色 + 占比。"""
    paths, _, _ = V.resolve_views(shots)
    views = [v for v in ("front", "left", "right", "back") if v in paths]
    W, H = 1100, 90 + 84 * max(1, len(views))
    out.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (W, H), "white"); dr = ImageDraw.Draw(im)
    dr.text((12, 12), "C6 palette evidence (top 6 quantized colors / view)", fill="black")
    for r, v in enumerate(views):
        m = V.load_mask(paths[v]); rgb = np.asarray(Image.open(paths[v]).convert("RGB"))
        cols, frac = V.palette_profile(m, rgb)
        order = np.argsort(frac)[::-1]
        cols, frac = cols[order], frac[order]
        y = 50 + r * 84
        dr.text((12, y + 24), v, fill="black")
        for j in range(min(6, len(cols))):
            c = tuple(int(x) for x in cols[j]); x = 90 + j * 150
            dr.rectangle([x, y, x + 54, y + 54], fill=c)
            dr.text((x + 60, y + 18), f"{frac[j]*100:.1f}%", fill="black")
    path = out / "palette_panel.png"
    im.save(path)
    return path


def _write_vrt_index(out: Path, asset: str | None = None) -> Path:
    """把同目录的 per-view metrics / panel / zoom 收成一份可消费的索引。"""
    order = {"front": 0, "left": 1, "right": 2, "back": 3}
    entries = []
    for mp in sorted(out.glob("metrics_*.json")):
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except Exception as e:      # 半截 metrics 不该让整份索引消失，但要留痕
            print("VRT_INDEX_SKIP metrics %s: %s" % (mp.name, e))
            continue
        view = m.get("view") or mp.stem.removeprefix("metrics_")
        entries.append({
            "view": view, "verdict": m.get("verdict"),
            "baseline": m.get("baseline"), "current": m.get("current"),
            "max_edge_dev_px": m.get("max_edge_dev_px"),
            "metrics": str(mp), "panel": m.get("panel"), "zoom": m.get("zoom_path"),
        })
    entries.sort(key=lambda e: (order.get(e["view"], 99), e["view"]))
    evidence = []
    for ep in sorted(out.glob("*_evidence.json")):
        try:
            e = json.loads(ep.read_text(encoding="utf-8"))
        except Exception as e2:     # 同上：跳过要留痕
            print("VRT_INDEX_SKIP evidence %s: %s" % (ep.name, e2))
            continue
        evidence.append({"view": e.get("view"), "panel": e.get("panel"),
                         "title": e.get("title"), "boxes": e.get("boxes"),
                         "current": e.get("current"), "evidence_json": str(ep)})
    ordered = [e["view"] for e in entries]
    doc = {"schema": VRT_INDEX_SCHEMA, "asset": asset, "generated": datetime.now().isoformat(timespec="seconds"),
           "views": ordered, "view_order": ordered, "entries": entries,
           "evidence": evidence}
    ip = out / "vrt_index.json"
    ip.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return ip


def make_zoom(baseline: Path, current: Path, out: Path, view: str, row: int) -> Path:
    """三联放大带：baseline / current / diff，高度随分辨率 max(80,H/8)。"""
    b, _, _ = V.resolve_views(baseline)
    c, _, _ = V.resolve_views(current)
    im_b = Image.open(b[view]).convert("RGB")
    im_c = Image.open(c[view]).convert("RGB")
    H = im_b.height
    ch = max(80, round(H / 8))
    y0 = max(0, min(int(row) - ch // 2, H - ch))
    y1 = min(H, y0 + ch)
    cb, cc = im_b.crop((0, y0, im_b.width, y1)), im_c.crop((0, y0, im_c.width, y1))
    a = np.asarray(cb).astype(np.int16); d = np.asarray(cc).astype(np.int16)
    diff = np.abs(a - d).max(axis=2)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 3, figsize=(15, 2.6))
    ax[0].imshow(cb); ax[0].set_title(f"baseline rows {y0}-{y1-1}")
    ax[1].imshow(cc); ax[1].set_title(f"current rows {y0}-{y1-1}")
    ax[2].imshow(diff, cmap="hot", vmin=0, vmax=max(16, diff.max()))
    ax[2].set_title(f"diff (max {int(diff.max())} px)")
    for x in ax: x.axis("off")
    fig.suptitle(f"zoom {view} row {row}  (±{ch//2}px)", fontsize=11)
    fig.tight_layout()
    path = out / f"{view}_zoom.png"
    fig.savefig(path, dpi=140); plt.close(fig)
    return path


def make_panel(baseline: Path, current: Path, out: Path, view: str = "front") -> dict:
    b, _, _ = V.resolve_views(baseline)
    c, _, _ = V.resolve_views(current)
    metrics = measure(baseline, current, view)

    im_b = np.asarray(Image.open(b[view]).convert("RGB")).astype(np.int16)
    im_c = np.asarray(Image.open(c[view]).convert("RGB")).astype(np.int16)
    pix = np.abs(im_b - im_c).max(axis=2)

    out.mkdir(parents=True, exist_ok=True)
    import matplotlib                       # 本函数自取：别处的局部 import 传不过来
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(2, 2, figsize=(12, 12))
    ax[0, 0].imshow(im_b.astype(np.uint8)); ax[0, 0].set_title("baseline")
    ax[0, 1].imshow(im_c.astype(np.uint8)); ax[0, 1].set_title("current")
    heat = np.zeros((*pix.shape, 3), dtype=np.uint8)
    heat[..., 0] = np.clip(pix * 4, 0, 255)
    heat[..., 1] = np.clip(pix, 0, 255) // 2
    ax[1, 0].imshow(heat); ax[1, 0].set_title("pixel diff heatmap (red = changed)")
    for a in (ax[0, 0], ax[0, 1], ax[1, 0]):
        a.axis("off")
    # max_dev_row 水平线：人眼直接落到出问题的高度，不用在大图里找
    row = int(metrics.get("max_dev_row", 0))
    for a in (ax[0, 0], ax[0, 1], ax[1, 0]):
        a.axhline(row, color="#ff00aa", lw=1.2, ls="--", alpha=0.9)
        a.text(3, row - 4, f"row {row}", color="#ff00aa", fontsize=8)

    ax[1, 1].axis("off")
    color = "#b00020" if metrics["verdict"] == "FAIL" else "#0a7a32"
    lines = [
        f"view        {metrics['view']}",
        f"verdict     {metrics['verdict']}",
        f"max edge    {metrics['max_edge_dev_px']} px @ row {metrics.get('max_dev_row')} ({metrics.get('max_dev_side')})",
        f"p95 edge    {metrics['p95_edge_dev_px']} px",
        f"run > {metrics['floor_px']}px   {metrics['max_run_over_floor']} rows (need >= {metrics['run_min']})",
        f"shrink      {metrics['shrink_area_frac'] * 100:.2f}% of fg",
        f"shift       {metrics['centroid_shift_px']} px",
        "",
        "rule: |x_left/right current - baseline| per row;",
        f"FAIL on run >= {metrics['run_min']} rows or shift > {metrics['floor_px']}px.",
    ]
    ax[1, 1].text(0.02, 0.95, "\n".join(lines), va="top", fontsize=13, family="monospace",
                  color=color if metrics["verdict"] == "FAIL" else "black")
    fig.suptitle(f"VRT {view}: {Path(metrics['current']).name} vs {Path(metrics['baseline']).name}")
    fig.tight_layout()
    panel = out / f"{view}_panel.png"
    fig.savefig(panel, dpi=140)
    plt.close(fig)
    metrics["panel"] = str(panel)
    try:
        metrics["zoom_path"] = str(make_zoom(baseline, current, out, view, int(metrics.get("max_dev_row", 0))))
    except Exception as e:
        metrics["zoom_error"] = str(e)
    mp = out / f"metrics_{view}.json"
    metrics["metrics_path"] = str(mp)
    mp.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    legacy = out / "metrics.json"
    if not legacy.exists():
        legacy.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    metrics["vrt_index"] = str(_write_vrt_index(out, asset=current.name))
    return metrics


def selfcheck() -> int:
    base = paths.fixture_root("pose_std_base")
    m = measure(base, base, "front")
    assert m["max_edge_dev_px"] == 0 and m["verdict"] == "PASS", m
    print("selfcheck ok", json.dumps(m, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline")
    ap.add_argument("--current")
    ap.add_argument("--out")
    ap.add_argument("--view", default="front")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    if not (a.baseline and a.current and a.out):
        ap.error("需要 --baseline --current --out")
    m = make_panel(Path(a.baseline), Path(a.current), Path(a.out), a.view)
    print(json.dumps(m, ensure_ascii=False))
    return 0 if m["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
