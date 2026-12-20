# -*- coding: utf-8 -*-
"""infrastructure/reports/brief.py — `run.py brief` 单资产简报实现（从 run.py 下沉）。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from paths_hash import VOLUME_ASSETS, VOLUME_DIST  # noqa: E402
from proc_io import read_json  # noqa: E402
from infrastructure.registry import status_scan  # noqa: E402
from infrastructure.docs.stage_docs import STAGE_DOCS, ASSET_SEG  # noqa: E402


def stage_reads(stage, stage_docs=None) -> list:
    """某阶段该读的 docs 条目（brief「该读」的唯一取数口）。
    值漏尾逗号时退化成字符串——`list("abc")` 会给 ['a','b','c']，故显式兜底成单元素列表，
    形状由 test_brief_reads.py 钉住。"""
    sd = (STAGE_DOCS if stage_docs is None else stage_docs).get(stage, ())
    return [str(sd)] if isinstance(sd, str) else list(sd)


def work_items(w: Path):
    """.work 可复用清单：(相对路径列表, 有脚本的私有子目录名)。
    **限深 2 层**：只扫顶层会把「脚本进子目录」的资产报成 0 个可复用
    （莲 .work 顶层 0 / 递归 46，分放 6 个私有子目录）——与 705 冷启动卡点①同族：
    派生层扫不到 ≠ 盘上没有。"""
    items = sorted(str(p.relative_to(w)).replace("\\", "/")
                   for p in w.rglob("*")
                   if p.suffix in (".py", ".md") and len(p.relative_to(w).parts) <= 2)
    subs = [p.name for p in sorted(w.iterdir())
            if p.is_dir() and any(g.suffix in (".py", ".md") for g in p.rglob("*"))]
    return items, subs


def next_step_text(d: Path) -> str:
    """说明.md「下一步」落点原文——判据单源在 status_scan._next_step_from_lines（搬家 2026-12-04）。

    本包装只负责「读这个目录的 说明.md」；权威日记在哪个树由 scan_asset 按账本落点判
    （见 rec["next_step"]），brief 优先取 rec 里的结果，不再拿 `root / rec["dir"]` 重拼目录。
    """
    sm = d / "说明.md"
    if not sm.exists():
        return ""
    return status_scan._next_step_from_lines(
        sm.read_text(encoding="utf-8", errors="replace").splitlines())


def run_brief(a) -> int:
    """单资产简报：进门一条命令拿到「在哪/有什么坑/该读什么/能复用什么」。"""
    root = Path(a.path)
    # 单资产模式（12-06）：给了 --asset 就只扫匹配件（12 件全扫 10.5s → 约 1~2s）；
    # 没给 / 拼错时只要一份目录名清单，走 asset_dir_names（列目录，不扫账、不读 GLB）。
    if not a.asset:
        print("用法：run.py brief --asset <目录名子串>（如 芦花 / luhua）。现有资产：")
        for name in status_scan.asset_dir_names(root):
            print("  " + name)
        return 2
    doc = status_scan.scan_tree(root, only=a.asset)
    assets = doc["assets"]
    q = a.asset.lower()
    cands = [x for x in assets if q in x["dir"].lower()]
    if not cands:
        print(f"没有匹配「{a.asset}」的资产。现有：")
        for name in status_scan.asset_dir_names(root):
            print("  " + name)
        return 2
    rec = cands[0]
    if len(cands) > 1:
        print(f"(「{a.asset}」匹配 {len(cands)} 个，取 {rec['dir']}，精确些可再指定)")
    # 目录真身（账本搬家 2026-12-04）：hub 根下资产住嵌套仓，`root / rec["dir"]` 拼不出真路径
    # ——旧版据此读 说明.md/.work，资产在 assets/dist 时静默丢「下一步」行（派生层假缺）。
    d = root / (rec.get("dir_path") or rec["dir"])
    if not d.is_dir():
        d = root / rec["dir"]
    print(f"== {rec['dir']} ==")
    ptr = f"S{rec['pointer']}" if rec.get("pointer") is not None else "—"
    _mat = rec.get("material")
    # 权威日记按「权威账本所在树」读（scan_asset 的 rec["diary"]），显示落点在哪本
    _diary = str(rec.get("diary") or (rec["dir"] + "/说明.md")).replace("\\", "/")
    _tag = "成品区" if _diary.startswith(f"{VOLUME_DIST}/") else ("资源区" if _diary.startswith(f"{VOLUME_ASSETS}/") else "")
    # 首屏判定（2026-12-05）：结构过闸 ≠ 可用；形变超线必须与结构判词分列，不再让 PASS 单独出现。
    _vd = rec.get("verdict")
    _df = rec.get("deform") or {}
    if _vd:
        if _df:
            _peak = (f" ｜ 峰值 {_df['peak_mm']:.1f}mm / gate {_df['gate_mm']:.2f}mm"
                     if _df.get("peak_mm") and _df.get("gate_mm") else "")
            print(f"判定: {_vd} ｜ 结构 {rec.get('gate_verdict') or '—'} ｜ "
                  f"形变 {_df['failed_poses']}/{_df['poses_run']} 判坏（{_df['fail_ratio']:.0%}）{_peak}")
        else:
            print(f"判定: {_vd} ｜ 结构 {rec.get('gate_verdict') or '—'} ｜ 形变 未测")
    _st_txt = rec.get("status") or ("素材（已标，不走验收）" if _mat else "—")
    if rec.get("status") and ptr != "—" and (rec.get("pointer") or 0) < 4:
        _st_txt += "（G1 出口体检闸，非交付判词）"
    print(f"阶段: 说明.md{f'（{_tag}）' if _tag else ''}→{ptr} | asset.json {_st_txt}"
          f" @ {str(rec.get('generated') or '')[:16]}")
    _g = rec.get("stage_gen")
    if _g:
        print(f"生成侧: {_g}（G0 参考图/G1 白模/G2 贴图/G3 焊死/G4 选版入库，ADR-007）"
              "——上面那行是绑定侧 S 指针，两条线独立推进")
    if _mat:
        print(f"素材标记: 有（{_mat.get('reason') or '无原因注记'}，{_mat.get('marked') or '?'} 标）"
              "——NOT_DELIVERED 已消音；出库先 `run.py material --asset ... --remove`")
    _st = rec.get("stage_ledger")
    _ost = rec.get("outfit_stages") or {}
    if _st or _ost:
        parts = [f"主服装={_st or '未固化'}"] + [f"{k}={v or '未固化'}" for k, v in sorted(_ost.items())]
        print("阶段台账: " + " | ".join(parts) + "（files.stage / files.outfits.<服装>.stage，1005 §七之二）")
    _gen = (rec.get("files") or {}).get("gen_obj") or {}
    if isinstance(_gen, dict) and _gen.get("path"):
        print(f"生成源: {str(_gen['path']).replace(chr(92), '/')}（files.gen_obj）")
    chain = " → ".join(f"{v['name']}(S{v['stage']})" for v in rec.get("versions") or [])
    if chain:
        print("版本链: " + chain)
    aj = status_scan.resolve(rec["ledger"]) if rec.get("ledger") else \
        status_scan.ledger_path(d, status_scan.auto_bind_root(d.parent))
    if aj.exists():
        try:
            kl = read_json(aj).get("known_limits") or []
        except Exception as e:  # noqa: BLE001
            # 空列表与「读不出来」打印效果一样（都是不列条目）——后者必须说一句（docs/1037）
            kl = []
            print(f"  （known_limits 读不出：{type(e).__name__}: {e}）")
        if kl:
            print(f"known_limits {len(kl)} 条（重跑 deliver 用 --note 带回，别被洗）:")
            for i, s in enumerate(kl, 1):
                s = " ".join(str(s).split())
                print(f"  {i}. {s[:150]}{'…' if len(s) > 150 else ''}")
    for f in rec["flags"]:
        print(f"[{'红' if f['level'] == 'red' else '黄'}] {f['code']}: {f['msg']}")
    stage = rec.get("pointer") or 0
    reads = stage_reads(stage)

    seg = next((sg for key, sg in ASSET_SEG if key in rec["dir"]), None)
    if seg:
        reads += [p.stem for p in sorted((root / "docs").glob(f"{seg // 100}[0-9][0-9]*.md"))]
    print("该读: " + (" ".join(reads) if reads else "—"))
    w = d / ".work"
    if w.is_dir():
        # 只扫顶层会把「脚本进子目录」的资产报成 0 个可复用（莲 .work 顶层 0 / 递归 46，
        # 6 个私有子目录）——705 冷启动卡点①的同一族：派生层扫不到 ≠ 没有。限深 2 层。
        items = sorted(str(p.relative_to(w)).replace("\\", "/")
                       for p in w.rglob("*")
                       if p.suffix in (".py", ".md") and len(p.relative_to(w).parts) <= 2)
        subs = [p.name for p in sorted(w.iterdir())
                if p.is_dir() and any(g.suffix in (".py", ".md") for g in p.rglob("*"))]
        print(f".work 可复用 {len(items)} 个（限深 2 层）: " + " ".join(items[:12]) +
              ("…" if len(items) > 12 else "") +
              (f" | 私有子目录 {len(subs)}: " + " ".join(subs[:8]) if subs else ""))

        # 705 冷启动卡点①的机器解法：生成批登记跑没跑过，brief 一眼可见（旧件只列顶层 .py/.md 看不见）
        gj = w / "variants" / "intake.json"
        if gj.is_file():
            print(f"已登记: .work/variants/intake.json（mtime {time.strftime('%m-%d %H:%M', time.localtime(gj.stat().st_mtime))}，"
                  "同包重跑 genintake = no-op；别闷头再来一轮）")
    # 下一步原文取 scan_asset 按权威日记算好的 rec["next_step"]（日记可能住成品区，
    # 拿 d/说明.md 重读会读到生成侧那本）；老读数没这字段才回退本地读。
    nxt = rec.get("next_step") or next_step_text(d)
    if nxt:
        print("下一步: " + nxt[:160])
    return 1 if any(f["level"] == "red" for f in rec["flags"]) else 0
