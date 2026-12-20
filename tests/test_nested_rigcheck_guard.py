"""test_nested_rigcheck_guard.py — 「从工具仓内跑时路径多套一层 _rigcheck」的回归。

为什么要有：同一个 bug 在三处独立出现过，症状都是静默的——
  · `test_anim_side.load_pair()` 读 `root/_rigcheck/reports/...`，在工具仓里跑时变成
    `_rigcheck/_rigcheck/reports/...` → 永远「零覆盖」→ 被 testrun 的 `_env_missing`
    收成 ENV（红不了也绿不了，8 件资产的 GLB 读数一条都没真读过）。
  · `backup_manifest` 的 sha256 缓存、`precommit_paths._note_once()` 的提示日志，
    同样多拼一层，在仓里堆出一个只剩 `.gate_cache` 的空壳 `_rigcheck/_rigcheck/`。
    这个目录真的存在过（2026-12-08 建，2026-12-11 清）。

钉两件事：
  ① 工具仓 cwd 下 `test_anim_side` 仍能解析到 `reports/legacy/r21f2_*.json`
  ② `_note_once` 在工具仓 cwd 下不制造嵌套 `_rigcheck/`，worktree 改名也认得工具仓

跑法：`python3 _rigcheck/test_nested_rigcheck_guard.py`
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def skip_or_fail(msg):
    """缺料允许跳过，但前面已失败的真检查绝不能一起被吞成 0。"""
    if FAIL:
        print("FAIL\n  " + "\n  ".join(FAIL))
        return 1
    print("跳过（不算通过）：" + msg)
    return 0


def check_cache_layouts():
    # 布局判定与缓存根不依赖外部资产。
    from infrastructure.ci import precommit_paths as pp
    with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as separate:
        fake = Path(td) / "_rigcheck"
        fake.mkdir()
        pp._note_once(str(fake), "探针提示")
        nested = fake / "_rigcheck"
        ok("工具仓 cwd 下不建嵌套 _rigcheck/", not nested.exists(), str(nested))
        ok("缓存落在 <repo>/.gate_cache", (fake / ".gate_cache").is_dir())

        # 独立工具仓与主仓同级是受支持的旧布局，不能误当成回退路径。
        sibling = Path(td) / "main"
        sibling.mkdir()
        pp._note_once(str(sibling), "同级工具仓探针")
        log = fake / ".gate_cache" / "precommit_path_gate.log"
        ok("同级工具仓共用缓存",
           not (sibling / "_rigcheck").exists()
           and "同级工具仓探针" in log.read_text(encoding="utf-8"))

        # 没有兼容工具仓时，才回退到 <repo>/_rigcheck/.gate_cache。
        main_repo = Path(separate) / "main"
        main_repo.mkdir()
        pp._note_once(str(main_repo), "探针提示 2")
        ok("主仓布局仍在 <repo>/_rigcheck/.gate_cache",
           (main_repo / "_rigcheck" / ".gate_cache").is_dir())

        # 独立 worktree 名不是 `_rigcheck`（如 rigcheck/）：按 marker 识别，仍不套层
        wt = Path(td) / "rigcheck"
        wt.mkdir()
        (wt / "paths_hash.py").write_text("", encoding="utf-8")
        (wt / "architecture.json").write_text("", encoding="utf-8")
        from paths_hash import is_tool_repo_root
        ok("marker 识别任意 worktree 工具仓", is_tool_repo_root(wt))
        pp._note_once(str(wt), "探针提示 3")
        ok("worktree 改名后仍不建嵌套 _rigcheck/",
           not (wt / "_rigcheck").exists() and (wt / ".gate_cache").is_dir())
        cfg = wt / "configs" / "tripo_pipeline.json"
        cfg.parent.mkdir()
        cfg.write_text("{}", encoding="utf-8")
        from tripo import tripo_pipeline as tp
        ok("worktree 改名后配置仍从工具仓根读", tp._config_path(wt) == cfg)

def main():
    check_cache_layouts()

    # ① test_anim_side 的报告根：工具仓 cwd 下必须仍然指向 <工具仓>/reports
    import test_anim_side as tas
    root = HERE
    reps = (root / "_rigcheck" / "reports") if (root / "_rigcheck" / "reports").is_dir() else (root / "reports")
    ok("报告根不套两层 _rigcheck", reps == root / "reports", str(reps))
    if not reps.is_dir():
        return skip_or_fail("本机没有 reports/（账仓未 clone 或料不进库）")
    reports = sorted((reps / "legacy").glob("r21f2_*_glb_anim.json"))
    if not reports:
        # legacy 读数与 GLB 都是「料不进库」（docs/219）：CI / 别人 clone 里一件都没有。
        # 这时下面每条都会红，但那红的是「这机器没料」。自报跳过，让 testrun 记 ENV。
        return skip_or_fail("本机没有 reports/legacy/r21f2_*_glb_anim.json（料不进库）")
    ok("8 件 GLB 读数在盘", len(reports) == 8, f"实际 {len(reports)} 个")

    # 逐件确认 load_pair 能读到 glb（不是零覆盖）
    cwd = os.getcwd()
    got = []
    try:
        os.chdir(HERE)
        for asset, (key, _glb) in tas.CASES.items():
            _b, g, note = tas.load_pair(HERE, asset, key)
            if g:
                got.append(asset)
            elif "缺 GLB" in note:
                got.append(f"!{asset}")
    finally:
        os.chdir(cwd)
    if not got or all(x.startswith("!") for x in got):
        # 读数 json 在、GLB 本体全不在（二进制不进任何 git）：这条不是在测守卫，
        # 是在测「这台机器有没有料」。自报跳过。
        return skip_or_fail("8 件的 GLB 本体都不在盘（二进制不进库）")
    ok("8 件都读到 GLB 动作", len(got) == 8 and not any(x.startswith("!") for x in got),
       f"读到 {len(got)} 件")

    print(f"PASS（{N[0]} 项：报告根不套层 / 8 件读数在盘 / 两种布局的缓存根）"
          if not FAIL else "FAIL\n  " + "\n  ".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())