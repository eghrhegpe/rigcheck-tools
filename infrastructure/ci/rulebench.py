# AI生成
"""rulebench.py — 判据的尺子：每条 lint 规则有没有「负控」，以及豁免账在长还是在还。

**为什么要有**（2026-12-12，用户原话「怎么抓都修不好，然后又改规则，有尺子吗」）：
`toollint` 的 28 条规则里，只有 6 条被任何测试提过名字。其余 22 条即使**判据写错、永远不再命中**，
读数照样是绿的——绿得没有可证伪性。这类"绿"比红更贵：它让人以为欠账还完了。

本工具只做两件事，都是可数的：
1. 覆盖：每条规则是否**声明**了一个负控测试（造违规 → 必须报红）；新规则没声明就红（存量冻结）。
2. 负债：每个 baseline/豁免表的条目数，与它首次入库时相比净增多少——**放宽是要记账的**。

用法：
  python _rigcheck/rulebench.py            # 覆盖 + 负债（只读）
  python _rigcheck/rulebench.py --run      # 顺带把声明的负控测试真跑一遍
  python _rigcheck/rulebench.py --strict   # 有未声明负控的规则 → 退出码 1
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json, run_capture, git_argv, py_argv  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402  主仓根唯一来源

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

# 从 `_rigcheck/infrastructure/ci/` 回到工具仓根；ROOT 是包住工具仓的主仓根（docs 在其下）。
HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
sys.path.insert(0, str(HERE))

# 规则名 → 负控测试（造一个违规，规则必须报红）
CONTROLS = {
    "blender-path": "tests/test_toollint_dual_host.py",
    "index": "tests/test_toollint_dual_host.py",
    "rc-wording": "tests/test_rc_wording.py",
    "scripts-increment": "tests/test_toollint_scripts_increment.py",
    "stdio-guard": "tests/test_toollint_dual_host.py",
    "unbound-name": "tests/test_toollint_dual_host.py",
    "readout-fp": "tests/test_readout_fp_scope.py",
    "open-ww": "tests/test_open_without_with.py",
    "json-atomic": "tests/test_json_inline_dump.py",
    "except-pass": "tests/test_except_pass.py",
    "dead-defs": "tests/test_dead_defs.py",
    "open-encoding": "tests/test_open_encoding.py",
    "mixed-return": "tests/test_mixed_return.py",
    "exit-in-library": "tests/test_exit_in_library.py",
    "reports-root-frozen": "tests/test_reports_runtime_out.py",
    # 2026-12-13：原 "cli-fuzz" 键在 toollint 里没有对应规则（`rules_from_source()` 46 条
    # 里查无此人），是陈账；负控本体 tests/test_cli_guarded.py 仍在跑，覆盖的是 stdio-guard。
    # 覆盖率棘轮把它当 orphan 抓出来后删名，不是删测试。
    # 2026-12-13：规则 35/36 上线时漏登记，`test_rulebench` 当场红（+ ['family-health','public-layer']）。
    # 补的不是名字，是真的负控测试：各造最小违规树，判据必须报红。
    "family-health": "tests/test_toollint_family_health.py",
    "public-layer": "tests/test_toollint_public_layer.py",
    # 2026-12-13 第二轮：这三条不是「缺负控」，是**负控早就存在、账上却写着「待补」**。
    # 审计口径：登记前逐条跑测试文件确认 rc=0，且测试本身造了违规并断言报红（不是只「不崩」）。
    "def-drift": "tests/test_def_drift.py",
    "banner-visible": "tests/test_toollint_banner.py",
    "readout-abs-path": "tests/test_path_portability.py",
    # 2026-12-13 第三轮：真缺的 4 条，新写负控（先红后绿，各 4–5 用例，含「不许误报」半边）。
    "silent-broad-except": "tests/test_silent_broad_except.py",
    "import-order": "tests/test_import_order.py",
    "docs-refs": "tests/test_docs_refs.py",
    "docs-work-refs": "tests/test_docs_work_refs.py",
    # 2026-12-13 第四轮：写这条负控时才发现规则恒绿（SKIP_DIRS 被二次定义覆盖）。
    "shim-copies": "tests/test_shim_copies.py",
    # 2026-12-13 第五轮：fast 层 5 条「从未报过一次」的规则，各补负控（共 16 用例）。
    # 这 5 条都跑在每次 commit 的 fast 层；原先真树读数 新增0/存量0 + 无负控 = 双盲。
    "exit-code": "tests/test_fast_tier_negative_controls.py",
    "test-exit": "tests/test_fast_tier_negative_controls.py",
    "dead-fallback": "tests/test_fast_tier_negative_controls.py",
    "atomic-tmp": "tests/test_fast_tier_negative_controls.py",
    "polygon-fan": "tests/test_fast_tier_negative_controls.py",
    # 2026-12-13 第六轮：两条「负控可造（待补）」补上，11 例。
    # 造一棵最小 viewer 树，逐项改坏；「缺 configs.js → None」单独测，防「不判冒充绿」。
    "uv-mirror": "tests/test_mirror_negative_controls.py",
    "flag-spec-mirror": "tests/test_mirror_negative_controls.py",
}

# 存量无负控（2026-12-12 冻结；只许减不许增，理由写在条目上）
NO_CONTROL = {
    "accounts-missing": "靠账仓真树，负控要造一个独立 git 仓（未做）",
    "blender-dep": "台账宿主声明分叉，负控要造 ledger 假条目（未做）",
    "entry-conv": "入口契约，负控要造 run.py 假 entry（未做）",
    "hardcoded-asset-name": "资产名写死，负控可造（待补）",
    "index-coverage": "016 覆盖，负控要造未收编脚本（未做）",
    "manifest-ref-safety": "manifest 只改 refs，负控要造假 manifest（未做）",
    "outfit-source": "三处同口径，负控可造（待补）",
    "pose-mode": "存盘踩默认，需要 .blend（未做）",
    "render-common-mirror": "三脚本同源，负控可造（待补）",
    "three-cache-fresh": "缓存落后，需要资产树（未做）",
    "tools-registry": "台账与盘对账，负控要造假台账（未做）",
    "tripo-config": "配置漂移，负控可造（待补）",
    "uv-code-tables": "UV 码表，负控可造（待补）",
    # ── 钩子（run_fast）独有的 9 条：2026-12-12 补登记，此前连同量程都没进账 ──
    "asset-name": "同 hardcoded-asset-name（钩子里用短名），负控可造（待补）",
}

BASELINES = [
    ("infrastructure.ci.scripts_root_baseline", "FROZEN", "根级脚本名单"),
    ("infrastructure.lint.name_lint_baseline", "FROZEN", "写死名字允许次数"),
    ("infrastructure.lint.toollint_rules_baseline", "STOCK", "规则存量豁免"),
    ("infrastructure.ci.reports_root_baseline", "FROZEN", "reports 根级散件"),
    ("infrastructure.ci.reports_root_baseline", "RUNTIME_OUT", "运行时产物（缺席正常）"),
    ("readout.readout_abs_baseline", "FROZEN", "读数绝对路径豁免"),
    ("readout.readout_fp_baseline", "FROZEN_FILES", "读数指纹名单"),
    ("infrastructure.ci.open_ww_baseline", "FROZEN", "open() 裸用（按文件计数，只拦增量）"),
    ("infrastructure.lint.json_atomic_baseline", "FROZEN", "json.dump 内联裸 open（按文件计数）"),
    ("infrastructure.ci.except_pass_baseline", "FROZEN", "except …: pass（按文件计数）"),
    ("infrastructure.lint.open_encoding_baseline", "FROZEN", "文本 open 无 encoding（按文件计数）"),
    ("infrastructure.ci.mixed_return_baseline", "FROZEN", "裸 return 与返回值混用（按文件计数）"),
    ("infrastructure.ci.exit_library_baseline", "FROZEN", "库模块里 sys.exit/input（按文件计数）"),
]


COV_BASE = HERE / "baselines" / "rulebench.json"


def _load_cov_base() -> dict:
    if COV_BASE.exists():
        import json
        return read_json(COV_BASE)
    return {}


def coverage_report(rules=None, controls=None, no_control=None, base=None) -> dict:
    """覆盖率读数（纯函数，便于单测）。rules 默认取源码里真实打印的那些。

    四条可数的事实：
      ratio      controls / rules —— 有负控的规则占比
      new        no_control 里基线没有的条目 —— 新增无尺，必须红
      fixed      基线里有、现在没了的条目 —— 已收敛，提示 --write 下调
      orphans    声明了负控、但规则本身已不存在的键 —— 陈账
    """
    rules = sorted(rules if rules is not None else rules_from_source())
    controls = CONTROLS if controls is None else controls
    no_control = NO_CONTROL if no_control is None else no_control
    base = _load_cov_base() if base is None else base
    frozen = set(base.get("no_control") or ())
    cur = set(no_control)
    return {
        "rules": rules,
        "controls": sorted(controls),
        "no_control": sorted(cur),
        "ratio": round(len(set(controls) & set(rules)) / max(1, len(rules)), 4),
        "min_coverage": base.get("min_coverage"),
        "new": sorted(cur - frozen) if frozen else sorted(cur),
        "fixed": sorted(frozen - cur) if frozen else [],
        "orphans": sorted(set(controls) - set(rules)),
        "blank_reason": sorted(r for r, why in no_control.items() if not str(why).strip()),
    }


def coverage_violations(rep: dict) -> list[str]:
    """把读数翻成人能修的句子；空列表 = 闸放行。"""
    out = []
    if rep["new"]:
        out.append(f"新增无尺规则 {len(rep['new'])} 条（{', '.join(rep['new'][:6])}）："
                   "写一个负控测试（造违规→必须报红）并登记 CONTROLS，"
                   "或进 NO_CONTROL 写理由")
    if rep["blank_reason"]:
        out.append(f"NO_CONTROL 有条目没写理由：{', '.join(rep['blank_reason'][:6])}")
    if rep["orphans"]:
        out.append(f"CONTROLS 里登记了已不存在的规则：{', '.join(rep['orphans'][:6])}（随删随更）")
    mc = rep.get("min_coverage")
    if mc is not None and rep["ratio"] < mc - 1e-9:
        out.append(f"负控覆盖率 {rep['ratio']:.1%} < 基线 {mc:.1%}："
                   "补负控，或确认放水后 --write 下调基线（会记账）")
    return out


def next_baseline(ratio: float, base_min, water: bool = False) -> float:
    """`--write` 时基线该变成多少（纯函数）。

    棘轮的正确方向是**只升不降**：覆盖率涨了就冻结新下限，否则「升上去」不被记账，
    下一个人删负控再 `--write`，基线还停在旧值也放行——单向放水的棘轮等于没有棘轮
    （2026-12-13 实测：20/46=43.5% 而基线仍写 36.96%，正是这个漏洞）。
    掉下来必须显式 `--water` 放水，并在 commit message 里说明为什么。
    """
    if base_min is None:
        return ratio
    if water:
        return ratio
    return max(float(base_min), ratio)


def uncovered_rules(rules, controls=CONTROLS, frozen=NO_CONTROL) -> list[str]:
    """既没声明负控、也没登记「无尺」的规则（纯函数：新规则漏登记就靠它红）。"""
    return [r for r in rules if r not in controls and r not in frozen]


def rules_from_source() -> list[str]:
    """全量 + 钩子（run_fast）两处打印的规则名都要在账上。

    2026-12-12 实测：账原来是 28 条（全量口径），而 pre-commit 跑的是 `run_fast` 那 10 条
    ——**9 条不在账上**（exit-code / test-exit / dead-fallback / polygon-fan / atomic-tmp /
    import-order / silent-broad-except / asset-name / banner-visible）。也就是说最日常、
    每次提交都会用的门禁里，只有 1 条能被负控证伪。尺子量了没人走的门，等于没量。
    """
    src = (HERE / "toollint.py").read_text(encoding="utf-8")
    # 全量口径：逐条 `print(f"toollint/<key>：...")` 里是字面量，正则可直取；
    # 钩子口径走循环（`toollint(fast)/{key}`），名字只在 `rules = [("key", "why", ...)]` 里，
    # 所以另取那段表。2026-12-12 实测：不取这段，钩子的 9 条规则根本没进账。
    got = set(re.findall(r"toollint/([a-z0-9-]+)：", src))
    m = re.search(r"^    rules = \[(.*?)^    \]", src, re.S | re.M)
    if m:
        got |= set(re.findall(r'^\s*\("([a-z0-9-]+)",\s*"', m.group(1), re.M))
    return sorted(got)


def size_of(modname: str, attr: str):
    import importlib
    mod = importlib.import_module(modname)
    obj = getattr(mod, attr, None)
    if obj is None:
        return None
    try:
        if isinstance(obj, dict):
            return sum(v for v in obj.values() if isinstance(v, int)) or len(obj)
        return len(obj)
    except TypeError:
        return None


def first_commit_size(relpath: str, attr: str):
    h = run_capture(git_argv(str(HERE), "log", "--diff-filter=A", "--format=%h", "--", relpath))
    shas = [x for x in h.stdout.split() if x]
    if not shas:
        return None
    sha = shas[-1]
    old = run_capture(git_argv(str(HERE), "show", f"{sha}:{relpath}"))
    if old.returncode:
        return None
    try:
        tree = ast.parse(old.stdout)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == attr for t in node.targets):
            v = node.value
            if isinstance(v, ast.Call):  # frozenset([...]) / dict(...)
                if v.args and isinstance(v.args[0], (ast.List, ast.Set, ast.Tuple)):
                    return len(v.args[0].elts)
                return None
            if isinstance(v, (ast.List, ast.Set, ast.Tuple)):
                return len(v.elts)
            if isinstance(v, ast.Dict):
                # 值全是整数的清单（open_ww_baseline 的「每文件冻结 N 处」）要按**计数**报，
                # 按 len(dict) 报会把 318 处说成 200 个文件，账面上凭空 +118（2026-12-12 实测）。
                vals = [getattr(x, "value", None) for x in v.values]
                if vals and all(isinstance(x, int) for x in vals):
                    return sum(vals)
                return len(v.keys)
    return None


def main(argv) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()   # 判词里有 → / ✓（GBK 外），直跑管道时缺兜底会 UnicodeEncodeError
    strict = "--strict" in argv
    run = "--run" in argv
    check_cov = "--check-coverage" in argv
    write_cov = "--write" in argv
    rules = rules_from_source()
    missing_file = [r for r, p in CONTROLS.items() if not (HERE / p).exists()]
    uncovered = uncovered_rules(rules)
    stale_frozen = [r for r in NO_CONTROL if r not in rules]

    print(f"rulebench/coverage：规则 {len(rules)} / 声明负控 {len(CONTROLS)} / 存量无尺 {len(NO_CONTROL)}"
          f" / 未声明 {len(uncovered)}")
    if uncovered:
        print("× 这些规则既没负控也没登记：", uncovered)
    if missing_file:
        print("× 声明了但测试文件不存在：", missing_file)
    if stale_frozen:
        print(f"· 冻结名单里有 {len(stale_frozen)} 条已不是规则（随删随更）：{stale_frozen[:5]}")

    if run:
        for r, p in sorted(CONTROLS.items()):
            if not (HERE / p).exists():
                continue
            r0 = run_capture(py_argv(HERE / p), cwd=str(ROOT), timeout=300)
            mark = "✓" if r0.returncode == 0 else "✗"
            print(f"  {mark} 负控 {r:<22} {p} rc={r0.returncode}")

    cov = coverage_report()
    print(f"\nrulebench/覆盖棘轮：负控 {len(cov['controls'])}/{len(cov['rules'])}"
          f" = {cov['ratio']:.1%}（基线 {cov['min_coverage']}）"
          f" / 冻结无尺 {len(cov['no_control'])}")
    # 读数门牌：这个 65.2% 读的是 HEAD，还是只在本机成立（2026-12-13 连红三次的形态）
    from infrastructure.registry import provenance as PR
    print("rulebench/provenance：")
    prov_rc = PR.report([COV_BASE], root=HERE)

    cov_bad = coverage_violations(cov)
    for v in cov_bad:
        print("× " + v)
    if cov["fixed"]:
        print(f"· 已收敛 {len(cov['fixed'])} 条（--write 下调）：{', '.join(cov['fixed'][:6])}")
    if write_cov:
        import json
        new_min = next_baseline(cov["ratio"], cov["min_coverage"], water=("--water" in argv))
        if cov["min_coverage"] is not None and new_min < cov["min_coverage"] - 1e-9:
            print(f"· 放水：基线 {cov['min_coverage']:.2%} → {new_min:.2%}（--water，需在提交信息里写理由）")
        elif cov["min_coverage"] is not None and new_min > cov["min_coverage"] + 1e-9:
            print(f"· 收紧：基线 {cov['min_coverage']:.2%} → {new_min:.2%}（棘轮只升不降）")
        write_json(COV_BASE, {"no_control": cov["no_control"], "min_coverage": new_min},
                   indent=1, newline=True)
        print(f"· 基线已写 {COV_BASE.relative_to(HERE)}")

    print("\nrulebench/debt：豁免表条目（现 / 首版 / 净增）")
    total_now = total_then = 0
    for mod, attr, why in BASELINES:
        now = size_of(mod, attr)
        short = mod.rsplit(".", 1)[-1]
        # 历史首版都在根目录；用短文件名回溯首次提交，避免把搬迁日误当首建日。
        then = first_commit_size(f"{short}.py", attr)
        if now is None:
            print(f"  · {short}.{attr:<13} 读不到（{why}）")
            continue
        total_now += now
        total_then += then or 0
        delta = now - (then or 0)
        flag = "+" if delta > 0 else ""
        print(f"  · {short}.{attr:<13} {now:5d} / {str(then):>5} / {flag}{delta:<5}  {why}")
    print(f"  合计豁免 {total_now} 条（首版 {total_then}，净增 {total_now - total_then:+d}）")

    bad = bool(uncovered or missing_file or cov_bad)
    if check_cov and cov_bad:
        return 1
    if strict and bad:
        return 1
    if prov_rc:
        return prov_rc
    return 1 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
