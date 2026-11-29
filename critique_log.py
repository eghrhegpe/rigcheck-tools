"""critique_log — 锐评结论的机读台账 + 分类/档位闸门

**为什么有它**（2026-11-29 实测触发）：
仓库里跑过 5 轮锐评（子代理审计/质疑/取证，`105` 两篇 + `125`/`503`），
但**只有「采纳 / 未采纳」两栏进了文档，原始发现清单当场丢了**
（`105-11-28` §信息流三视角审计、后端审计两轮）。
丢了等于没发生——下一轮无法回归「当初提的 10 条实现了没有」，
也没法证明哪条结论被谁证伪、依据是什么。

本脚本 = **预先分类 + 三档 + 证据必挂 + 落地必填** 四条：

1. **预先分类**：`TAXONOMY` 八个主题域在**开评之前**就写死。
   一轮锐评必须先声明覆盖哪几个域（`declared_categories`），
   发现清单每条必须落在**已声明**的域里——
   超范围的要么扩声明、要么换轮，**不允许把没归类的发现顺手丢掉**。
   （历史上丢掉的正是这些「不知道该归哪」的发现。）
2. **三档**：`已复核`（主代理用工具/读数重跑过）/ `待复核`（读了但没重跑）/ `线索`（未验证）。
   `已复核` 必须挂**可打开的证据路径**；`线索` 不允许标 `采纳`。
3. **落地必填**：状态 `采纳` 的必须写落地位置（doc 编号 / 段落 / 代码），
   否则下一轮没人知道这条到底做没做。
4. **证伪留痕**：状态 `证伪` 的必须写清被谁/什么证伪——
   证伪记录比结论本身值钱（`132` 四次自我打脸就是靠这个立住的）。

台账落 `_rigcheck/reports/critique/ledger.json`（机器可读，工具仓）。
人读的索引在 `docs/critiques/README.md`（由 `docgen` 生成表格）。

用法：
    python _rigcheck\\run.py critique .          # 校验台账（doctor 也跑这条）
    python _rigcheck\\critique_log.py --init .    # 建空台账
    python _rigcheck\\critique_log.py --stats .   # 覆盖率/积压统计
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# ── 预先分类（开评前定死，别在评审中临时加域）────────────────────────────
TAXONOMY = ["结构", "绑定", "形变", "动作", "贴图", "文档", "工具", "流程"]

# 三档
TIERS = ["已复核", "待复核", "线索"]

# 四种状态
STATUSES = ["采纳", "拒绝", "证伪", "挂起"]

# 已复核的证据必须能在仓库里打开（相对仓库根）
_EVIDENCE_MUST_EXIST_FOR = "已复核"


def ledger_path(root: Path) -> Path:
    return Path(root) / "_rigcheck" / "reports" / "critique" / "ledger.json"


def empty_ledger() -> dict:
    return {
        "schema": 1,
        "note": ("锐评结论台账。rounds[] 每轮必须先声明 declared_categories（覆盖哪些主题域），"
                 "findings[] 每条必须落在已声明的域里——超范围先扩声明，"
                 "不允许把没归类的发现丢掉（历史上丢的就是这些）。"),
        "rounds": [],
    }


def load(root: Path) -> dict:
    p = ledger_path(root)
    if not p.exists():
        return empty_ledger()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"台账 JSON 坏了：{p}\n  {e}")


def save(root: Path, doc: dict) -> None:
    p = ledger_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ── 校验 ──────────────────────────────────────────────────────────────────
def check(root: Path) -> tuple[list[str], list[str]]:
    """返回 (problems, infos)。"""
    root = Path(root).resolve()
    p = ledger_path(root)
    problems: list[str] = []
    infos: list[str] = []

    if not p.exists():
        problems.append(
            f"锐评台账不存在：{p.relative_to(root)}\n"
            f"  → 跑 `python _rigcheck\\critique_log.py --init .` 建台账")
        return problems, infos

    doc = load(root)
    rounds = doc.get("rounds")
    if not isinstance(rounds, list):
        problems.append("台账格式错：`rounds` 不是数组")
        return problems, infos

    seen_round: set[str] = set()
    seen_finding: set[str] = set()
    all_covered: set[str] = set()

    for ri, rnd in enumerate(rounds):
        rid = str(rnd.get("id") or f"<第{ri+1}轮无id>")
        where = f"台账第 {ri+1} 轮 {rid}"

        if rid in seen_round:
            problems.append(f"{where}：轮次 id 重复")
        seen_round.add(rid)

        # 预先分类：声明覆盖哪些域
        declared = rnd.get("declared_categories")
        if not isinstance(declared, list) or not declared:
            problems.append(f"{where}：**没声明覆盖的主题域**"
                            f"（declared_categories 为空）——锐评必须先声明范围，"
                            f"否则发现清单会像 `105` 那两轮一样当场丢掉")
            declared = []
        for c in declared:
            if c not in TAXONOMY:
                problems.append(f"{where}：声明的域 `{c}` 不在分类表里 {TAXONOMY}")
        if len(set(declared)) != len(declared):
            problems.append(f"{where}：declared_categories 有重复")

        # 声明了但本轮没碰的域 —— 不逐轮报（太吵），最后汇总成「全局未覆盖域」
        covered = set()
        for f in rnd.get("findings") or []:
            covered.add(f.get("category"))
        all_covered |= covered

        if not (rnd.get("scope") or "").strip():
            problems.append(f"{where}：没写 scope（本轮审什么）")
        if not (rnd.get("date") or "").strip():
            problems.append(f"{where}：没写 date")

        for fi, f in enumerate(rnd.get("findings") or []):
            fid = str(f.get("id") or f"<{rid} 第{fi+1}条无id>")
            fwhere = f"{where} 发现 {fid}"
            if fid in seen_finding:
                problems.append(f"{fwhere}：发现 id 重复")
            seen_finding.add(fid)

            cat = f.get("category")
            if cat not in TAXONOMY:
                problems.append(f"{fwhere}：分类 `{cat}` 不在分类表里 {TAXONOMY}")
            elif declared and cat not in declared:
                problems.append(
                    f"{fwhere}：分类 `{cat}` **不在本轮声明的域** {declared} 内"
                    f"——先扩 declared_categories 或换轮，"
                    f"别让它变成「不知道该归哪」而丢掉")

            tier = f.get("tier")
            if tier not in TIERS:
                problems.append(f"{fwhere}：档位 `{tier}` 不在 {TIERS}")

            if not (f.get("claim") or "").strip():
                problems.append(f"{fwhere}：没写 claim（发现是什么）")

            status = f.get("status")
            if status not in STATUSES:
                problems.append(f"{fwhere}：状态 `{status}` 不在 {STATUSES}")

            ev = f.get("evidence") or []
            if not isinstance(ev, list):
                problems.append(f"{fwhere}：evidence 必须是数组（每项一个仓库相对路径）")
                ev = []
            if tier == _EVIDENCE_MUST_EXIST_FOR:
                if not ev:
                    problems.append(f"{fwhere}：档位「已复核」必须挂证据路径"
                                    f"（渲染图/读数 JSON/源码行号），没有就不能算已复核")
                for e in ev:
                    if not (root / str(e)).exists():
                        problems.append(f"{fwhere}：证据路径不存在 → `{e}`")

            if status == "采纳":
                if not (f.get("landed") or "").strip():
                    problems.append(f"{fwhere}：状态「采纳」必须写 landed"
                                    f"（落地到哪个 doc 编号/段落/代码），"
                                    f"否则下一轮没人知道做没做")
                if tier == "线索":
                    problems.append(f"{fwhere}：档位「线索」不允许标「采纳」"
                                    f"——线索要先复核成「已复核」或「待复核」")

            if status == "证伪":
                if not (f.get("falsified_by") or "").strip():
                    problems.append(f"{fwhere}：状态「证伪」必须写 falsified_by"
                                    f"（被什么读数/工具/哪篇 doc 推翻）"
                                    f"——证伪记录比结论本身值钱")

    # 全局覆盖缺口：分类表里从没被任何一轮碰过的域（值得排下一轮）
    gap = [c for c in TAXONOMY if c not in all_covered]
    if gap:
        infos.append(f"分类表里从未被锐评覆盖过的域：{gap}"
                     f"（排下一轮时优先挑这些）")

    return problems, infos


def is_open(f: dict) -> bool:
    """这条发现是否**未结清**（还欠着东西）。

    - `挂起`：明确还没裁决 → 未结清。
    - `待复核`/`线索` **且** 状态是 `采纳`：采纳了但证据没复核 → 未结清（最需要盯的）。
    - `待复核`/`线索` **且** 状态是 `拒绝`：**已结清**——拒绝本身就是终态，
      「没复核」只说明当初拒得干脆，不代表还欠账。
    - `证伪`：已结清（证伪记录本身就是结论）。
    """
    if f.get("status") == "挂起":
        return True
    if f.get("tier") in ("待复核", "线索") and f.get("status") == "采纳":
        return True
    return False


def stats(root: Path) -> dict:
    root = Path(root).resolve()
    doc = load(root)
    per_tier: dict[str, int] = {t: 0 for t in TIERS}
    per_status: dict[str, int] = {s: 0 for s in STATUSES}
    per_cat: dict[str, int] = {c: 0 for c in TAXONOMY}
    rounds = doc.get("rounds") or []
    for rnd in rounds:
        for f in rnd.get("findings") or []:
            if f.get("tier") in per_tier:
                per_tier[f["tier"]] += 1
            if f.get("status") in per_status:
                per_status[f["status"]] += 1
            if f.get("category") in per_cat:
                per_cat[f["category"]] += 1
    backlog = [
        f for rnd in rounds for f in (rnd.get("findings") or [])
        if is_open(f)
    ]
    return {
        "rounds": len(rounds),
        "findings": sum(len(r.get("findings") or []) for r in rounds),
        "per_tier": per_tier,
        "per_status": per_status,
        "per_category": per_cat,
        "backlog": len(backlog),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="锐评结论台账：校验 / 建表 / 统计")
    ap.add_argument("path", nargs="?", default=".", help="仓库根")
    ap.add_argument("--init", action="store_true", help="建空台账（已存在则不覆盖）")
    ap.add_argument("--stats", action="store_true", help="只打统计")
    args = ap.parse_args(argv)

    root = Path(args.path).resolve()

    if args.init:
        p = ledger_path(root)
        if p.exists():
            print(f"台账已存在，不覆盖：{p}")
        else:
            save(root, empty_ledger())
            print(f"已建台账：{p}")
        return 0

    if args.stats:
        st = stats(root)
        print(f"轮次 {st['rounds']} ｜ 发现 {st['findings']} ｜ 待处理积压 {st['backlog']}")
        print(f"  档位   {st['per_tier']}")
        print(f"  状态   {st['per_status']}")
        print(f"  分类   {st['per_category']}")
        return 0

    problems, infos = check(root)
    for i in infos:
        print(f"· {i}")
    for p_ in problems:
        print(f"× {p_}")
    print(f"\ncritique-check：{len(problems)} 个问题")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
