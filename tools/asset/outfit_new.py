# -*- coding: utf-8 -*-
"""outfit_new.py — 给已有资产新增一套服装层（G0 参考图 收件前，2026-12-16）。

把「建服装层 → 归位权威源立绘 → tools/asset/manifest.py --ref-view 登记 refs」这三步收成一条命令。
默认干跑，`--write` 才动盘。

用法：
    python _rigcheck/outfit_new.py 永不枯萎的世界与终焉之花-莲 休闲裙 \
        --art 常服/参考图/权威源立绘/莲-休闲裙.png \
        --extra 常服/参考图/权威源立绘/莲-休闲裙-A姿正面.png --write

约定（docs/138 / g0-intake）：
- 新建 `<服装>/参考图/{权威源立绘,三视图输入源}`，空槽位放 `.gitkeep`；
- `--art` 是选定的权威源立绘：相对路径按资产目录解析（也认 cwd / 绝对路径），
  若它还在别的服装层里会被搬进新层的 `参考图/权威源立绘/`，并经 manifest 同一写入点
  登记 `refs.outfits.<服装>.character_art`；
- `--extra` 可重复，落到新层的 `参考图/补充参考/`（同套备用视角/其它角度）；
- 账本有契约错（如旧 `checks.*_note` 是 str）时拒绝动手，提示先跑
  `tools/asset/manifest.py --asset <id> --out <asset.json> --repair-notes`。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import read_json  # noqa: E402
from infrastructure.registry import slots as SLOTS  # noqa: E402
from tools.asset import manifest as M  # noqa: E402
from tools.asset import ref_audit as RA  # noqa: E402
from rigcheck_util import default_asset_root, ledger_path, auto_bind_root  # noqa: E402


class OutfitError(ValueError):
    """输入/状态不满足，拒绝动手（rc 2）。"""


def check_outfit_name(name: str) -> None:
    if not name or name != name.strip():
        raise OutfitError("服装名不能为空或带首尾空白")
    if any(c in name for c in ("/", "\\", "..", ":", "*", "?", "<", ">", "|", '"')):
        raise OutfitError(f"服装名不能含路径分隔符或特殊字符：{name!r}")
    if name.startswith((".", "_")):
        raise OutfitError(f"下划线/点开头是工具区/隐藏目录保留前缀：{name!r}")
    if name in SLOTS.REF_MARKERS:
        raise OutfitError(f"参考图槽位名不能当服装名：{name!r}")
    if len(name) > 40:
        raise OutfitError(f"服装名过长（>40 字符）：{name!r}")


def _resolve_src(asset_dir: Path, raw: str) -> Path:
    p = Path(raw).expanduser()
    if p.is_absolute():
        if p.is_file():
            return p.resolve()
        raise OutfitError(f"找不到源图：{raw}")
    for base in (asset_dir, Path.cwd()):
        cand = (base / p)
        if cand.is_file():
            return cand.resolve()
    raise OutfitError(f"找不到源图：{raw}（相对路径按资产目录解析）")


def _show(path: Path, asset_dir: Path) -> str:
    try:
        return path.resolve().relative_to(asset_dir.resolve()).as_posix()
    except ValueError:
        return str(path)


def build_plan(asset_dir: Path, outfit: str, ledger: Path,
               art: str | None = None, extras=()) -> dict:
    """只读预检，返回执行计划；任何冲突都在动盘前抛出。"""
    check_outfit_name(outfit)
    asset_dir = Path(asset_dir).resolve()
    if not asset_dir.is_dir():
        raise OutfitError(f"资产目录不存在：{asset_dir}")
    target = asset_dir / outfit
    if target.exists():
        raise OutfitError(f"服装层已存在：{outfit}/（脚本不覆盖、不合并）")

    ledger = Path(ledger)
    if not ledger.is_file():
        raise OutfitError(f"找不到账本 asset.json：{ledger}（先跑 deliver/manifest 生成）")
    doc = read_json(ledger)
    errs, _warns = M.validate_ledger(doc, str(ledger), require_full=False)
    if errs:
        aid = doc.get("asset") or asset_dir.name
        raise OutfitError(
            "asset.json 不符合字段契约，未动手：\n  - "
            + "\n  - ".join(errs)
            + f"\n若报 checks.*_note 期望 dict：先跑 python _rigcheck/manifest.py "
              f"--asset {aid} --out {ledger} --repair-notes 再重试。")
    refs = doc.get("refs") if isinstance(doc.get("refs"), dict) else {}
    if outfit in (refs.get("outfits") or {}):
        raise OutfitError(f"refs.outfits 已登记此服装：{outfit!r}（脚本不覆盖）")

    ref_root = target / SLOTS.REF
    art_dir = ref_root / RA.ART
    view_dir = ref_root / RA.VIEW
    extra_dir = ref_root / RA.EXTRA
    dirs = [art_dir, view_dir]
    if extras:
        dirs.append(extra_dir)

    moves = []
    art_rel = None
    if art:
        src = _resolve_src(asset_dir, art)
        dst = art_dir / src.name
        if src != dst.resolve():
            if dst.exists():
                raise OutfitError(f"目标已存在，拒绝覆盖：{_show(dst, asset_dir)}")
            moves.append((src, dst))
        art_rel = dst.relative_to(asset_dir).as_posix()
    for raw in extras:
        src = _resolve_src(asset_dir, raw)
        dst = extra_dir / src.name
        if src != dst.resolve():
            if dst.exists():
                raise OutfitError(f"目标已存在，拒绝覆盖：{_show(dst, asset_dir)}")
            moves.append((src, dst))

    seen = set()
    for _src, dst in moves:
        if dst in seen:
            raise OutfitError(f"多个来源落到同一目标：{_show(dst, asset_dir)}")
        seen.add(dst)

    return {
        "asset_dir": asset_dir,
        "outfit": outfit,
        "target": target,
        "dirs": dirs,
        "moves": moves,
        "art_rel": art_rel,
        "ledger": ledger,
    }


def format_plan(plan: dict) -> list[str]:
    asset_dir = plan["asset_dir"]
    lines = [f"== 新增服装层：{asset_dir.name} / {plan['outfit']}"]
    for d in plan["dirs"]:
        lines.append(f"  [mkdir] {_show(d, asset_dir)}/")
    for src, dst in plan["moves"]:
        lines.append(f"  [move ] {_show(src, asset_dir)} -> {_show(dst, asset_dir)}")
    if plan["art_rel"]:
        lines.append(f"  [refs ] refs.outfits.{plan['outfit']}.character_art = {plan['art_rel']}")
    else:
        lines.append(f"  [refs ] 未给 --art：只建 {plan['outfit']}/ 槽位，不写 refs")
    return lines


def apply_plan(plan: dict) -> None:
    asset_dir = plan["asset_dir"]
    for d in plan["dirs"]:
        d.mkdir(parents=True, exist_ok=True)
    for src, dst in plan["moves"]:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    for d in plan["dirs"]:
        if d.is_dir() and not any(d.iterdir()):
            (d / ".gitkeep").write_text("", encoding="utf-8")
    if plan["art_rel"]:
        outfit = plan["outfit"]
        rel = plan["art_rel"]

        def _mut(doc):
            refs = doc.get("refs")
            if not isinstance(refs, dict):
                refs = {}
                doc["refs"] = refs
            M._apply_ref_edits(refs, "", [f"{outfit}.character_art={rel}"])

        M._rewrite_preserving(str(plan["ledger"]), _mut)


def run(asset_dir: Path, outfit: str, ledger: Path, art: str | None = None,
        extras=(), write: bool = False) -> int:
    plan = build_plan(asset_dir, outfit, ledger, art=art, extras=extras)
    print("\n".join(format_plan(plan)))
    if not write:
        print("（干跑：加 --write 落盘）")
        return 0
    apply_plan(plan)
    print(f"完成：{plan['target'].relative_to(plan['asset_dir']).as_posix()}/ 服装层已建")
    for f in RA.audit_asset(plan["asset_dir"]):
        print(f"  · [{f['code']}] {f['msg']}")
    if plan["art_rel"]:
        print(f"下一步（G0 参考图）：出拆单张三视图进 {outfit}/参考图/三视图输入源/，再登记 "
              f"--ref-view {outfit}.front=… / left / back / tpose")
    else:
        print(f"下一步：把权威源立绘放进 {outfit}/参考图/权威源立绘/，再登记 "
              f"--ref-view {outfit}.character_art=<相对资产目录路径>")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="给已有资产新增服装层（G0 参考图 收件前脚手架）")
    ap.add_argument("asset", help="资产目录名或资产目录路径")
    ap.add_argument("outfit", help="新服装名（不能是参考图槽位名）")
    ap.add_argument("--art", default=None,
                    help="权威源立绘路径（相对资产目录或绝对路径）；给了才登记 refs")
    ap.add_argument("--extra", action="append", default=[],
                    help="补充参考图路径（可重复），落 参考图/补充参考/")
    ap.add_argument("--root", default=str(default_asset_root()), help="资产根（默认探测资源区 rigcheck-assets）")
    ap.add_argument("--ledger", default=None, help="asset.json 路径（默认按 ledger_path 探测成品区）")
    ap.add_argument("--write", action="store_true", help="落盘（默认干跑）")
    a = ap.parse_args(argv)

    root = Path(a.root).resolve()
    asset = Path(a.asset)
    if not asset.is_dir():
        asset = root / a.asset
    if not asset.is_dir():
        print(f"拒绝：找不到资产目录：{a.asset}（root={root}）", file=sys.stderr)
        return 2
    ledger = Path(a.ledger).resolve() if a.ledger else ledger_path(asset.resolve(), auto_bind_root(root))
    try:
        return run(asset.resolve(), a.outfit, ledger, art=a.art, extras=a.extra, write=a.write)
    except OutfitError as e:
        print(f"拒绝：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
