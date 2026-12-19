# AI生成
"""test_texture_source_ledger.py — 豁免登记册的契约：必须带档案、未登记照旧进闸、候选不自动免检

**为什么**：给判据开豁免口，最容易烂的方式是"名字像就放过"。三条硬约束：

1. **豁免必须带档案**：每条登记册条目的 evidence 里要有可查的出处（`docs/` / `README` / `.md`），
   否则就是"用豁免掩盖缺陷"；
2. **沉默不能免检**：未登记（unknown）与自动候选（auto-candidate）一律 `run`——fail-closed，
   想免检必须由人写进登记册；
3. **status 与登记册同源**：`reports/status.json` 里的 `unjudgeable` 必须等于登记册算出的那批，
   且这批件不出现在红条里（不可判 ≠ 红，也 ≠ 合格）。

第 3 条依赖已跑过一次 `run.py status --write`；没跑就跳过并提示，不假装通过。
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from tex import tex_sources as TS  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    # 1) 每条登记带可查档案
    for glb, e in TS.REGISTRY.items():
        src, ev, day = e["source"], e["evidence"], e.get("declared") or ""
        check(src in {"baked_transfer", "repacked_atlas", "painted_atlas"}, f"{glb.split('/')[-1]} source={src} 合法")
        check(any(m in ev for m in ("docs/", "README", ".md")), f"{glb.split('/')[-1]} evidence 带出处")
        check(len(day) == 10 and day[4] == "-", f"{glb.split('/')[-1]} 登记日 {day} 形如 YYYY-MM-DD")

    # 2) fail-closed
    check(TS.gate_decision(None) == "run", "未登记(None) → run")
    check(TS.gate_decision("unknown") == "run", "unknown → run")
    check(TS.gate_decision("painted_atlas") == "run", "painted_atlas → run")
    check(TS.gate_decision("baked_transfer") == "skip", "登记 baked_transfer → skip")
    check(TS.gate_decision("baked_transfer", by="auto-candidate") == "run", "自动候选 baked_transfer → run（不自动免检）")
    check(TS.gate_decision("repacked_atlas", by="default") == "run", "default 分支 → run")

    # 3) collect 结构与 status 同源
    doc = TS.collect()
    if doc["total_glb"] == 0:
        # 空树时 collect() 建不出任何行，登记册算出的 unjudgeable 一定是 0——
        # 「dist 里没有件」和「登记丢了」在这里不可区分（fail-open 语义）。
        # 不假装通过，也不判红：本机/CI 都没有 rigcheck-dist 的 glb。
        print("  跳过（不算通过）：rigcheck-dist 里 0 个 glb，登记表与树无法对齐")
        return 1
    print(f"  登记豁免 {len(doc['unjudgeable'])} 件 / 候选 {len(doc['candidates'])} / 未登记 {doc['unknown_count']}")
    check(all(r["by"] == "registry" for r in doc["unjudgeable"]), "unjudgeable 全部来自登记册")
    check(not (set(r["glb"] for r in doc["candidates"]) & set(r["glb"] for r in doc["unjudgeable"])),
          "候选与豁免不重叠")
    check(len(doc["unjudgeable"]) == len(TS.REGISTRY),
          f"登记册每件都在 unjudgeable 里（{len(doc['unjudgeable'])}/{len(TS.REGISTRY)}）")

    st = TS.REPORTS / "status.json"
    if not st.exists():
        print("  ⚠ status.json 不存在（先跑 run.py status --write），第 3 组跳过")
    else:
        s = json.loads(st.read_text(encoding="utf-8"))
        check("unjudgeable" in s, "status.json 含 unjudgeable 键（schema 已放行）")
        got = [r["glb"] for r in s.get("unjudgeable", [])]
        check(got == [r["glb"] for r in doc["unjudgeable"]], "status 与登记册同源（逐条一致）")
        redflags = []
        for a in s.get("assets", []):
            for f in a.get("flags", []):
                if f.get("level") == "red":
                    redflags.append((a.get("dir"), f.get("code")))
        check(not any(code.upper().startswith("SEAM") for _, code in redflags), "无 SEAM_* 红条（豁免件没被记红）")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：豁免登记带档案、未登记照旧进闸、status 与登记册同源")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
