# -*- coding: utf-8 -*-
"""tools/asset/sheet_sunset.py — 四视图拼图/多视图只读扫描与移除提醒（2026-12-31）

为什么存在：
  `参考图/整件三视图/` 是旧流程「三视图拼一次出图、再裁单张」留下的合集槽（当年生图
  积分贵、分次出侧视易歪），语义上只作人眼核读，不是生成输入——喂图生 3D 的是
  `三视图输入源/` 里拆开的单张原图（每张独立、同姿势、最多 4 张），拼图不拆不传；
  任何闸门（ref_audit / layout）也不要求它存在。旧版 `refintake` 处理 Tripo 多视图入库时
  曾顺手拼一张落进该槽（2026-12-31 已删掉拼图逻辑，不再新增），但存量里同一服装层常
  拼图与单图双份并存。
  规则：同一服装层的 `三视图输入源/` 一旦已有「可用单图」（正视图 + 至少一张其它视角），
  `整件三视图/` 里的拼图就是冗余副本，应当提醒删除；清理方向是单行路——多视图 → 单视图，
  拼图只减不增。没有可用单图时拼图仍是唯一视图来源，保留不动。

用法：
  python _rigcheck\\run.py sheetsunset
  python _rigcheck\\tools\\asset\\sheet_sunset.py [--root <rigcheck-assets>] [--json out.json] [--list-limit N]

只读承诺：不删除、不改名、不写资源文件；除显式 `--json` 报告外不落盘。

分类口径（按服装层，读 `参考图/` 下的 三视图输入源（容忍旧名 views）与 整件三视图）：
  REMOVABLE          整件三视图/ 有拼图件，且 三视图输入源/ 有可用单图（front + ≥1 其它视角）
                     → 提醒删除拼图；单图已是生成输入，别回头再拼
  KEEP_NEED_SINGLE   有拼图件，但 三视图输入源/ 没有可用单图（缺正视，或不足 2 个视角）
                     → 拼图是唯一视图来源，保留
  SINGLE_IN_SLOT     整件三视图/ 里只有疑似单张（名称不含三视图/四视图/合集/sheet 且非横版）
                     → 只提示人工确认归属，不纳入可删提醒
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  path bootstrap
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import sys
import time
from pathlib import Path

from proc_io import atomic_write_text  # noqa: E402
from core import ref_audit as RA  # noqa: E402

REPORT_VERSION = 1
TOOL = "sheet_sunset"

# 单视图文件名 → 视角键（容忍中文与大小写；三视图输入源里合法的单张长这样）
VIEW_ALIASES = {
    "front": "front", "正面": "front", "正": "front", "前": "front",
    "left": "left", "左侧": "left", "左": "left",
    "right": "right", "右侧": "right", "右": "right",
    "back": "back", "背面": "back", "后": "back",
    "tpose": "tpose", "t-pose": "tpose",
}

# 拼图/合集文件名特征（与 ref_audit N2 对合集图的识别口径同向：名字带三视图/sheet）
SHEET_NAME_TOKENS = ("三视图", "四视图", "合集", "拼图", "sheet", "contact")
SHEET_MIN_ASPECT = 1.2   # 宽度/高度 ≥ 1.2 视为横版拼图（正视/侧视单张是竖版或方形）

STATUS_ORDER = ("REMOVABLE", "KEEP_NEED_SINGLE", "SINGLE_IN_SLOT")
STATUS_LABELS = {
    "REMOVABLE": "已有可用单图，可提醒删拼图/多视图",
    "KEEP_NEED_SINGLE": "缺可用单图，拼图是唯一视图来源，保留",
    "SINGLE_IN_SLOT": "整件三视图/ 里疑似单张（非拼图），人工确认归属",
}


class SheetSunsetError(RuntimeError):
    """扫描环境不满足（根目录不存在等），由 main 转成退出码 2。"""


def _default_root():
    try:
        from rigcheck_util import default_asset_root
        return default_asset_root()
    except Exception:  # noqa: BLE001
        return str(Path(_rc_ROOT).parent / "rigcheck-assets")


def view_key(name):
    """文件名 → 单视图视角键；不是可识别的单视图返回 None。"""
    stem = Path(name).stem.lower()
    return VIEW_ALIASES.get(stem)


def is_sheet_name(name):
    low = name.lower()
    return any(tok in low for tok in SHEET_NAME_TOKENS)


def img_dims(path):
    """(width, height)；读不了返回 None（不因为一张坏图中断扫描）。"""
    try:
        from PIL import Image
        with Image.open(path) as im:
            return int(im.width), int(im.height)
    except Exception:  # noqa: BLE001
        return None


def classify_slot_file(path):
    """整件三视图/ 里的一个图片：拼图件还是疑似单张。"""
    dims = img_dims(path)
    if is_sheet_name(path.name):
        kind = "sheet"
    elif dims and dims[1] > 0 and dims[0] / dims[1] >= SHEET_MIN_ASPECT:
        kind = "sheet"
    else:
        kind = "single_like"
    return {
        "kind": kind,
        "width": dims[0] if dims else None,
        "height": dims[1] if dims else None,
        "size": path.stat().st_size,
    }


def _rel(root, p):
    return str(Path(p).relative_to(root)).replace("\\", "/")


def scan(root, root_label=None):
    """只读扫描资产根：逐服装层给出 整件三视图/ 拼图的可删提醒。"""
    root = Path(root)
    if not root.is_dir():
        raise SheetSunsetError(f"资产根不存在：{root}")
    items = []
    n_outfits = 0
    n_clean = 0
    for ad in sorted(p for p in root.iterdir() if p.is_dir()):
        if ad.name.startswith((".", "_")):
            continue
        for od in sorted(p for p in ad.iterdir() if p.is_dir()):
            if not RA.is_outfit(od):
                continue
            ref = od / RA.slots.REF
            if not ref.is_dir():
                continue
            n_outfits += 1

            # 1) 输入源单图：只认拆开的单张（front/left/right/back/tpose 或别名）
            vdir = None
            for cand in (RA.VIEW, RA.VIEW_OLD):
                if (ref / cand).is_dir():
                    vdir = ref / cand
                    break
            view_keys, view_files = set(), []
            if vdir is not None:
                for p in RA._imgs(vdir):
                    k = view_key(p.name)
                    if k:
                        view_keys.add(k)
                        view_files.append({"name": p.name, "view": k})
            usable = ("front" in view_keys) and len(view_keys) >= 2
            missing = []
            if "front" not in view_keys:
                missing.append("front")
            if len(view_keys) < 2:
                missing.append("需≥2个不同视角")

            # 2) 整件三视图/：拼图件 vs 疑似单张
            sdir = ref / RA.SHEET
            sheet_files, single_like = [], []
            if sdir.is_dir():
                for p in RA._imgs(sdir):
                    info = classify_slot_file(p)
                    rec = {"path": _rel(root, p), "size": info["size"],
                           "width": info["width"], "height": info["height"]}
                    (sheet_files if info["kind"] == "sheet" else single_like).append(rec)
            if not sheet_files and not single_like:
                if usable:
                    n_clean += 1
                continue

            outfit_rel = _rel(root, od)
            if sheet_files and usable:
                status = "REMOVABLE"
                reason = "输入源已有可用单图（%s），拼图冗余可删：单图是生成输入，拼图只给人看" % "/".join(sorted(view_keys))
            elif sheet_files:
                status = "KEEP_NEED_SINGLE"
                reason = "输入源没有可用单图（现有：%s；缺：%s），删拼图会丢唯一视图来源，保留" % (
                    "/".join(sorted(view_keys)) or "无", "、".join(missing) or "front")
            else:
                status = "SINGLE_IN_SLOT"
                reason = "整件三视图/ 下不是横版拼图（疑似单张放错槽），不纳入可删提醒，人工确认归属"
            items.append({
                "path": outfit_rel,
                "asset": ad.name,
                "outfit": od.name,
                "status": status,
                "reason": reason,
                "row_bytes": sum(x["size"] for x in (sheet_files or single_like)),
                "sheets": sheet_files,
                "single_like": single_like,
                "views": view_files,
                "view_keys": sorted(view_keys),
                "usable_single": usable,
            })

    status_counts = {st: 0 for st in STATUS_ORDER}
    status_bytes = {st: 0 for st in STATUS_ORDER}
    for it in items:
        payload = it["sheets"] if it["sheets"] else it["single_like"]
        status_counts[it["status"]] = status_counts.get(it["status"], 0) + 1
        status_bytes[it["status"]] = status_bytes.get(it["status"], 0) + sum(x["size"] for x in payload)
    removable_total = status_counts.get("REMOVABLE", 0)
    removable_bytes = status_bytes.get("REMOVABLE", 0)
    sheet_bytes = sum(i["size"] for it in items for i in (it["sheets"] + it["single_like"]))
    summary = {
        "outfits_scanned": n_outfits,
        "outfits_clean_no_sheet": n_clean,
        "outfits_with_slot_files": len(items),
        "status_counts": status_counts,
        "status_bytes": status_bytes,
        "removable_outfits": removable_total,
        "removable_sheet_files": sum(len(it["sheets"]) for it in items if it["status"] == "REMOVABLE"),
        "removable_bytes": removable_bytes,
        "slot_bytes": sheet_bytes,
        "removable_pct": round(100.0 * removable_bytes / sheet_bytes, 1) if sheet_bytes else 0.0,
    }
    return {
        "tool": TOOL,
        "version": REPORT_VERSION,
        "read_only": True,
        "root": str(root_label if root_label is not None else root),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "summary": summary,
        "items": items,
    }


def _fmt_mb(n):
    return f"{n / 1048576:.1f} MB"


def render_text(report, list_limit=20):
    """终端摘要 + 分类清单（只读提醒）。"""
    s = report["summary"]
    lines = [
        "SHEET_SUNSET 只读扫描（不删除、不改名、不改资源）",
        f"root: {report['root']}",
        f"服装层 {s['outfits_scanned']} 个；整件三视图/ 有文件 {s['outfits_with_slot_files']} 个；"
        f"已干净（无拼图）{s['outfits_clean_no_sheet']} 个",
        "",
    ]
    for st in STATUS_ORDER:
        n = s["status_counts"].get(st, 0)
        b = s["status_bytes"].get(st, 0)
        lines.append(f"  {st:<18} {n:>3} 个服装层 / {_fmt_mb(b):>10}  {STATUS_LABELS[st]}")
    lines.append("")
    lines.append(
        f"可提醒删除（REMOVABLE）: {s['removable_outfits']} 个服装层 / {s['removable_sheet_files']} 张拼图 / "
        f"{_fmt_mb(s['removable_bytes'])}（占该槽字节 {s['removable_pct']}%）"
    )
    lines.append("提示：本工具只输出移除提醒，不执行删除；确认清单后请 git rm 拼图，并同步 说明.md。"
                 "方向是单行路：多视图→单视图，拼图只减不增。")

    by_status = {st: [] for st in STATUS_ORDER}
    for it in report["items"]:
        by_status.setdefault(it["status"], []).append(it)
    for st in STATUS_ORDER:
        rows = sorted(by_status.get(st, []), key=lambda x: (-x["row_bytes"], x["path"]))
        if not rows:
            continue
        lines.append("")
        lines.append(f"[{st}] {STATUS_LABELS[st]}（{len(rows)} 个服装层）")
        shown = rows if list_limit <= 0 else rows[:list_limit]
        for it in shown:
            files = it["sheets"] if it["sheets"] else it["single_like"]
            for f in files:
                dim = f" {f['width']}x{f['height']}" if f.get("width") else ""
                lines.append(f"  - {f['path']}  ({_fmt_mb(f['size'])}{dim})")
            if it["sheets"] and it["single_like"]:
                for f in it["single_like"]:
                    lines.append(f"  ! 疑似单张放槽（人工确认，非拼图）: {f['path']}")
            vs = ", ".join(v["name"] for v in it["views"]) or "无"
            lines.append(f"      单图({len(it['views'])}): {vs} | {it['reason']}")
        if len(shown) < len(rows):
            lines.append(f"  … 其余 {len(rows) - len(shown)} 个（--list-limit 0 显示全部）")
    return "\n".join(lines)


def build_parser():
    ap = argparse.ArgumentParser(
        description="四视图拼图/多视图只读扫描：输入源已有可用单图时提醒删 整件三视图/ 拼图（不删不改）")
    ap.add_argument("--root", default=str(_default_root()), help="资产根（默认 rigcheck-assets）")
    ap.add_argument("--json", dest="json_out", default=None, help="机读报告落盘路径（可选；不传不写文件）")
    ap.add_argument("--list-limit", type=int, default=20, help="终端每类最多列几个服装层（默认 20；0=全部）")
    return ap


def main(argv=None):
    import rigcheck_util
    rigcheck_util.ensure_utf8_stdio()
    if argv is None:
        argv = sys.argv[1:]
    a = build_parser().parse_args(argv)
    try:
        report = scan(a.root)
    except SheetSunsetError as exc:
        print(f"sheet_sunset: {exc}", file=sys.stderr)
        return 2
    print(render_text(report, list_limit=a.list_limit))
    if a.json_out:
        out = Path(a.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(str(out), json.dumps(report, ensure_ascii=False, indent=2))
        print(f"\n报告已写入: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
