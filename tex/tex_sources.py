# AI生成
"""tex_sources.py — 贴图来源登记册（texture_source 的单一事实源）

**为什么需要**：缝判据（颜色不连续）只在"同一 UV 空间里是一张连续的画"时有效。
跨拓扑投影烘焙（`baked_transfer`）和碎片重打包（`repacked_atlas`）的跨岛不连续是**构造性质**，
判据对它们必然恒红——§九 的 0.03/0.01 一致率就是这两类。让它们进闸，等于给系统加一条
永远红、然后被所有人学会忽略的闸。

所以规矩是：
1. **豁免必须登记**（带档案出处），不能靠文件名猜；
2. **未登记 = 照常进闸**（fail-closed）——沉默不能变成免死金牌；
3. 自动规则只产出**候选**，供人核，不自动豁免。

三类 + 未声明：

| texture_source | 缝闸 | 依据 |
|---|---|---|
| painted_atlas  | run  | 一张画覆盖整张 UV（Tripo 直出属此类） |
| baked_transfer | skip | 跨拓扑投影烘焙，跨岛不连续是构造 |
| repacked_atlas | skip | 碎片贴图重打包成单图集 |
| （未登记）      | run  | 默认不豁免 |

用法：
    python _rigcheck/tex/tex_sources.py            # 打印登记册 + 自动候选
    python _rigcheck/tex/tex_sources.py --status   # 核对 status.json 的 unjudgeable 是否同源
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT = _SCRIPT_DIR.parent
for _p in (_ROOT, _SCRIPT_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from proc_io import read_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, REPO_ROOT  # noqa: E402
from paths_hash import reports_root, dist_path  # noqa: E402  报告根/成品区唯一事实源
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

HERE = Path(__file__).resolve().parent.parent
ROOT = REPO_ROOT
DIST = dist_path("")
REPORTS = reports_root()          # 只读 status.json 用；本模块不往根级 reports 落新件

CONFIG = HERE / "configs" / "texture_sources.json"

# 登记册落在数据里（configs/texture_sources.json），不写死在脚本里：
# 资产名写进代码会被 toollint 判「字面量写死资产名」（改名静默失效），也便于审计 diff。
def load_registry() -> tuple[set[str], dict[str, dict]]:
    doc = read_json(CONFIG)
    gate = set(doc.get("gate_sources", ["painted_atlas"]))
    reg = {e["glb"]: e for e in doc.get("entries", [])}
    return gate, reg


GATE_SOURCES, REGISTRY = load_registry()

# 自动规则：只产出候选，不产生豁免。
AUTO_RULES = (
    ("贴图迁移", "baked_transfer", "路径含「贴图迁移」目录"),
    ("texture_transfer", "baked_transfer", "路径含 texture_transfer"),
    ("atlas", "repacked_atlas", "文件名含 atlas"),
)


def gate_decision(source: str | None, by: str = "registry") -> str:
    """未登记（None/unknown）一律 run：豁免必须显式。

    `by != "registry"`（自动候选/default）同样 run——候选只是供人核的线索，不能自动免检。
    """
    if by != "registry" or source is None or source == "unknown" or source in GATE_SOURCES:
        return "run"
    return "skip"


def classify(glb_rel: str) -> dict:
    if glb_rel in REGISTRY:
        e = REGISTRY[glb_rel]
        return {"glb": glb_rel, "source": e["source"], "evidence": e["evidence"],
                "declared": e.get("declared"), "by": "registry"}
    for pat, src, why in AUTO_RULES:
        if pat in glb_rel:
            return {"glb": glb_rel, "source": src, "evidence": f"自动规则：{why}（候选，未豁免）",
                    "declared": None, "by": "auto-candidate"}
    return {"glb": glb_rel, "source": "unknown", "evidence": "未登记（默认进闸）", "declared": None, "by": "default"}


def collect() -> dict:
    glbs = sorted(p for p in DIST.rglob("*.glb")) if DIST.is_dir() else []
    rows = []
    for p in glbs:
        rel = p.relative_to(DIST).as_posix()
        if "/.work/" in rel or rel.endswith("_parts.glb"):
            continue
        rows.append(classify(rel))
    declared = [r for r in rows if r["by"] == "registry"]
    cand = [r for r in rows if r["by"] == "auto-candidate"]
    return {
        "generated": "2026-12-08",
        "gate_sources": sorted(GATE_SOURCES),
        "total_glb": len(rows),
        "unjudgeable": [{**r, "asset": r["glb"].split("/")[0]} for r in declared
                        if gate_decision(r["source"], r["by"]) == "skip"],
        "exempt_but_painted": [r["glb"] for r in declared if gate_decision(r["source"], r["by"]) == "run"],
        "candidates": [{**r, "asset": r["glb"].split("/")[0]} for r in cand],
        "unknown_count": sum(1 for r in rows if r["source"] == "unknown"),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true", help="同时用 reports/status.json 核对同源")
    a = ap.parse_args(argv)
    doc = collect()
    print(f"glb 共 {doc['total_glb']}；登记豁免 {len(doc['unjudgeable'])}；"
          f"自动候选 {len(doc['candidates'])}；未登记 {doc['unknown_count']}（默认进闸）")
    for r in doc["unjudgeable"]:
        print(f"  [skip] {r['glb']}\n         source={r['source']}  ← {r['evidence']}")
    for r in doc["candidates"]:
        print(f"  [候选] {r['glb']} → {r['source']}（{r['evidence']}）")
    if a.status:
        st = REPORTS / "status.json"
        if not st.exists():
            print("\n   ⚠ status.json 不存在（先跑 run.py status --write）")
            return 1
        s = read_json(st)
        got = [r["glb"] for r in s.get("unjudgeable", [])]
        same = got == [r["glb"] for r in doc["unjudgeable"]]
        print(f"\nstatus 同源：{'✓' if same else '✗'}（status {len(got)} 件 / 登记册 {len(doc['unjudgeable'])} 件）")
        return 0 if same else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
