# -*- coding: utf-8 -*-
"""magnitude.py — 形变判词的「量级」侧（docs/738 方案 B / R39-F2）

**它做什么**：把形变读数里三个**有 mm 量纲**的量摆到可横向比的位置——
`peak_mm`（最坏峰值）、`over_total`（超线边全量）、`over_total/千面`（跨件比必须先归一面数）。

**它不做什么**（三条硬约束，改动前先读）：

1. **不用「率」**。`failed_poses/poses_run` 是失败率，`docs/149:33` 明文「量纲不与 mm 共享的
   （IoU、失败率、拉伸比）一律只做横向比较，不进验收」。8 件失败率中位 53%、
   ×1.5 = 79.6% ⇒ 0/8 触发，**零区分力**。本模块没有 `--threshold` 那种东西，是刻意的。
2. **不跨资产排名成判词**。跨件只做**量级展示**（附面数分母）；
   「回归」判定只走**同资产 vs 上一版**（`docs/223:70`「同批」= 同一资产的多个版本，
   `docs/717:52`「同批四版互比，不是跨资产排名」）。
3. **不新增硬红闸**（`docs/181` §四④）。只出**报告项**；`status` 的结论不因本模块改变。

**为什么要有它**：`docs/001:506-509` 的原话——失败率不能用来判「绑得好不好」，
否则所有资产都是 PASS_WITH_LIMITS。而现在唯一能判的又只剩「超线姿态 >0 即不合格」
（零区分力）。`docs/001` §五给的判别量是**最坏 mm + 超线边数**——本模块就是把它落到机读。

**读数从哪来**：
- **当前值** = 资产 `asset.json` 的 `checks.deform_probe`（`over_total` / `peak_mm` / `probe_generated` /
  `src_report`）；
- **上一版** = `_rigcheck/reports/` 下同一资产的其它探针读数（`all_poses` 全量真值），
  归属判定：**读数里的 `blend` 路径含资产目录名**，或**文件名以资产目录名开头**。
  读数里没有 `all_poses` 的（裁剪过的）不参与——那没有全量真值。

用法：
    python _rigcheck\\magnitude.py                 # 全树表 + 回归项
    python _rigcheck\\magnitude.py --asset 丛雨     # 单资产
    python _rigcheck\\magnitude.py --json out.json
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import read_json, write_json  # noqa: E402
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
from rigcheck_util import ledger_path, auto_bind_root, REPO_ROOT  # noqa: E402  跨根认 dist 账本（2026-12-03）
ROOT = REPO_ROOT
from rigcheck_util import reports_root, effective_tool_root  # noqa: E402  形变读数在工具仓（docs/753）

from rigcheck_util import repo_rel, ensure_utf8_stdio  # noqa: E402

# 回归倍数：同一资产的当前版峰值比「历史最好一版」差这么多倍 ⇒ 报回归。
# 与 docs/223:70 的「本版 ≥ 其余三版中位 ×1.5」同量级，但这里比的是**历史最好**而非中位——
# 中位会被更差的版本拉高、比中位更容易漏；「比最好的差 1.5 倍」才是「我把它做坏了」的语义。
REGRESS_RATIO = 1.5

# 归一化用：超线边 ÷ 千面。跨件比 over_total 前先看面数分母（docs/721:121-123）。
PER_K = 1000.0


def _peak_over(doc: dict) -> tuple:
    """从探针读数的 all_poses 全量里取 (peak_mm, over_total)。

    all_poses 是截断前的全量真值（worst 是截断子集，`tools/asset/manifest.py:728-734` 记着
    「worst 相加当超线边总数会低报 3.6~16 倍」）。没有 all_poses ⇒ (None, None)，
    这份读数不参与回归对比（没有全量真值就没有可比的真值）。
    """
    ap = doc.get("all_poses") or []
    if not ap:
        return None, None
    peak = max((r.get("max_mm") or 0.0) for r in ap)
    over = sum((r.get("gt_edge") or 0) for r in ap)
    return round(peak, 2), over


def _iter_readings(reports_dir: Path):
    """扫 reports/ 下所有含 all_poses 的探针读数（*.json）。"""
    if not reports_dir.is_dir():
        return
    for p in sorted(reports_dir.rglob("*.json")):
        try:
            doc = read_json(p)
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict):
            continue
        if not (doc.get("all_poses") or []):
            continue
        peak, over = _peak_over(doc)
        if peak is None:
            continue
        yield {
            "path": p,
            "rel": repo_rel(p),
            "peak_mm": peak,
            "over_total": over,
            "generated": doc.get("generated"),
            "blend": doc.get("blend") or "",
            "armature": doc.get("armature"),
        }


def _belongs(asset_dir: str, r: dict) -> bool:
    """读数是不是这个资产的：路径含资产目录名，或读数文件名以资产目录名开头。"""
    a = asset_dir.replace("\\", "/")
    blend = str(r.get("blend") or "").replace("\\", "/")
    if a and (a + "/" in blend or blend.startswith(a + "/")):
        return True
    return r["path"].name.startswith(asset_dir)


def collect(root: Path) -> dict:
    """扫全树，返回 {"assets": [...], "readings": N}。"""
    reports = reports_root(effective_tool_root(root))
    readings = list(_iter_readings(reports))

    assets = []
    bind_root = auto_bind_root(root)
    # R46-F6：六仓分治后资产账本住成品区（auto_bind_root → rigcheck-dist/），不再是主仓根的一级目录；
    # 旧单仓/合成测试树没有 rigcheck-dist，asset.json 才直接挂在根下。两个候选父都扫、按目录名去重，
    # 各取其所——别把主仓根的 .agents/docs/_rigcheck 误当资产，也别在六仓布局下静默扫空。
    seen = set()
    for base in (bind_root, root):
        if base is None or not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            if not d.is_dir() or d.name.startswith((".", "_")):
                continue
            if d.name in seen:
                continue
            try:
                aj = ledger_path(d, bind_root)
            except OSError:
                continue
            if not (aj and aj.is_file()):
                continue
            seen.add(d.name)
            try:
                doc = read_json(aj)
            except (OSError, ValueError):
                continue
            dp = ((doc.get("checks") or {}).get("deform_probe") or {})
            tri = ((doc.get("geometry") or {}).get("triangles"))
            over = dp.get("over_total")
            peak = dp.get("peak_mm")
            src_report = dp.get("src_report")

            arm = dp.get("armature")
            priors = []
            for r in readings:
                if not _belongs(d.name, r):
                    continue
                # 「上一版」必须**同骨架**：不同 rig 线（Sym rig vs Tripo rig、不同服装层）
                # 的峰值不可比——那是两条流水线各自的数，不是「这一版比上一版」。
                if arm and r.get("armature") and r["armature"] != arm:
                    continue
                # 排除「当前值自己那份读数」（同骨架 + 同峰值 = 同一份测量），
                # 否则自己跟自己比 = 比值恒 1.0，把真正的历史读数盖掉。
                if peak is not None and arm and r.get("armature") == arm and r["peak_mm"] == peak:
                    continue
                if src_report and Path(r["path"].name).stem == Path(src_report).stem:
                    continue
                priors.append(r)
            priors.sort(key=lambda r: (r["generated"] or "", r["rel"]))

            best_prior = min((r["peak_mm"] for r in priors), default=None)
            regressed = None
            if peak is not None and best_prior:
                ratio = peak / best_prior if best_prior else None
                regressed = bool(ratio and ratio >= REGRESS_RATIO)

            assets.append({
                "asset": d.name,
                "triangles": tri,
                "over_total": over,
                "peak_mm": peak,
                "over_per_k": round(over / (tri / PER_K), 1) if (over is not None and tri) else None,
                "src_report": src_report,
                "probe_generated": dp.get("probe_generated"),
                "prior_readings": [
                    {"rel": r["rel"], "peak_mm": r["peak_mm"], "over_total": r["over_total"],
                     "generated": r["generated"]}
                    for r in priors
                ],
                "best_prior_peak_mm": best_prior,
                "regressed_vs_best_prior": regressed,
                "ratio_vs_best_prior": round(peak / best_prior, 2) if (peak and best_prior) else None,
            })
    return {"assets": assets, "n_readings": len(readings), "regress_ratio": REGRESS_RATIO}


def render(doc: dict) -> str:
    lines = []
    lines.append(f"形变量级（跨件只展示面数分母；回归只比同资产历史最好一版，×{doc['regress_ratio']}）")
    lines.append(f"{'资产':<26} {'面数':>7} {'超线边':>8} {'边/千面':>8} {'峰值mm':>8}  回归")
    for a in doc["assets"]:
        tri = a["triangles"]
        lines.append(
            f"{a['asset']:<26} {tri if tri else '—':>7} {a['over_total'] if a['over_total'] is not None else '—':>8} "
            f"{a['over_per_k'] if a['over_per_k'] is not None else '—':>8} "
            f"{a['peak_mm'] if a['peak_mm'] is not None else '—':>8}  "
            f"{'退化' if a['regressed_vs_best_prior'] else ''}")
    for a in doc["assets"]:
        if a["regressed_vs_best_prior"]:
            lines.append(
                f"· {a['asset']}：峰值 {a['peak_mm']}mm = 历史最好 {a['best_prior_peak_mm']}mm 的 "
                f"{a['ratio_vs_best_prior']}×（>={doc['regress_ratio']}×）→ 报告项，不改交付结论")
            lines.append(f"    历史读数：" + "；".join(f"{p['rel']}({p['peak_mm']}mm)" for p in a["prior_readings"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ensure_utf8_stdio()   # GBK 控制台打印 ✓/→ 会崩（docs/143 修复 #6）
    argv = list(sys.argv[1:] if argv is None else argv)
    asset = None
    out = None
    i = 0
    while i < len(argv):
        if argv[i] == "--asset":
            asset = argv[i + 1]; i += 2
        elif argv[i] == "--json":
            out = argv[i + 1]; i += 2
        else:
            print(f"未知参数：{argv[i]}", file=sys.stderr)
            return 2
    doc = collect(ROOT)
    if asset:
        doc = {**doc, "assets": [a for a in doc["assets"] if asset in a["asset"]]}
        if not doc["assets"]:
            print(f"没有匹配「{asset}」的资产。")
            return 2
    elif not doc["assets"]:
        # R46-F6：全树扫不到任何资产账本=多半根指错（六仓分治后账本住成品区），
        # 不能静默打一张 0 行表还退 0（假绿比没有工具更危险）——显式提示但不硬失败，
        # 因为「真一个资产都没有」本身也合法（新建仓/合成树），留人判断。
        print("· 全树没扫到任何资产账本（asset.json 在成品区，检查六仓布局/成品区是否存在）")
    print(render(doc))
    if out:
        write_json(Path(out), doc, indent=1)
        print(f"\n写入 {repo_rel(Path(out))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
