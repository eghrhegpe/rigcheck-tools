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

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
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
    "cli-fuzz": "tests/test_cli_guarded.py",
    # 2026-12-13：规则 35/36 上线时漏登记，`test_rulebench` 当场红（+ ['family-health','public-layer']）。
    # 补的不是名字，是真的负控测试：各造最小违规树，判据必须报红。
    "family-health": "tests/test_toollint_family_health.py",
    "public-layer": "tests/test_toollint_public_layer.py",
}

# 存量无负控（2026-12-12 冻结；只许减不许增，理由写在条目上）
NO_CONTROL = {
    "accounts-missing": "靠账仓真树，负控要造一个独立 git 仓（未做）",
    "blender-dep": "台账宿主声明分叉，负控要造 ledger 假条目（未做）",
    "def-drift": "同名重定义，负控可造（待补）",
    "docs-refs": "悬空引用，负控可造（待补）",
    "docs-work-refs": "文档引用 .work，负控可造（待补）",
    "entry-conv": "入口契约，负控要造 run.py 假 entry（未做）",
    "flag-spec-mirror": "旗标镜像，负控可造（待补）",
    "hardcoded-asset-name": "资产名写死，负控可造（待补）",
    "index-coverage": "016 覆盖，负控要造未收编脚本（未做）",
    "manifest-ref-safety": "manifest 只改 refs，负控要造假 manifest（未做）",
    "outfit-source": "三处同口径，负控可造（待补）",
    "pose-mode": "存盘踩默认，需要 .blend（未做）",
    "readout-abs-path": "读数含绝对路径，负控可造（待补）",
    "render-common-mirror": "三脚本同源，负控可造（待补）",
    "shim-copies": "垫片副本，负控可造（待补）",
    "three-cache-fresh": "缓存落后，需要资产树（未做）",
    "tools-registry": "台账与盘对账，负控要造假台账（未做）",
    "tripo-config": "配置漂移，负控可造（待补）",
    "uv-code-tables": "UV 码表，负控可造（待补）",
    "uv-mirror": "镜像值，负控可造（待补）",
    # ── 钩子（run_fast）独有的 9 条：2026-12-12 补登记，此前连同量程都没进账 ──
    "exit-code": "SystemExit(字符串) 契约，负控可造（待补）",
    "test-exit": "test_*.py 的 __main__ 退码，负控可造（待补）",
    "dead-fallback": "两种兜底形状，负控可造（待补）",
    "polygon-fan": "多边形面积三角扇，负控可造（待补）",
    "atomic-tmp": "原子写临时名唯一，负控可造（待补）",
    "import-order": "仓内 import 早于路径自举，负控可造（待补）",
    "silent-broad-except": "静默吞异常，负控可造（待补）",
    "asset-name": "同 hardcoded-asset-name（钩子里用短名），负控可造（待补）",
    "banner-visible": "判词横幅可见性，负控要造 run.py keep 摘要（未做）",
}

BASELINES = [
    ("scripts_root_baseline", "FROZEN", "根级脚本名单"),
    ("name_lint_baseline", "FROZEN", "写死名字允许次数"),
    ("toollint_rules_baseline", "STOCK", "规则存量豁免"),
    ("reports_root_baseline", "FROZEN", "reports 根级散件"),
    ("reports_root_baseline", "RUNTIME_OUT", "运行时产物（缺席正常）"),
    ("readout_abs_baseline", "FROZEN", "读数绝对路径豁免"),
    ("readout_fp_baseline", "FROZEN_FILES", "读数指纹名单"),
    ("open_ww_baseline", "FROZEN", "open() 裸用（按文件计数，只拦增量）"),
    ("json_atomic_baseline", "FROZEN", "json.dump 内联裸 open（按文件计数）"),
    ("except_pass_baseline", "FROZEN", "except …: pass（按文件计数）"),
    ("open_encoding_baseline", "FROZEN", "文本 open 无 encoding（按文件计数）"),
    ("mixed_return_baseline", "FROZEN", "裸 return 与返回值混用（按文件计数）"),
    ("exit_library_baseline", "FROZEN", "库模块里 sys.exit/input（按文件计数）"),
]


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
    mod = __import__(modname)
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
    h = subprocess.run(["git", "-C", str(HERE), "log", "--diff-filter=A", "--format=%h",
                        "--", relpath], capture_output=True, text=True)
    shas = [x for x in h.stdout.split() if x]
    if not shas:
        return None
    sha = shas[-1]
    old = subprocess.run(["git", "-C", str(HERE), "show", f"{sha}:{relpath}"],
                         capture_output=True, text=True)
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
    strict = "--strict" in argv
    run = "--run" in argv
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
            r0 = subprocess.run([sys.executable, str(HERE / p)], cwd=str(ROOT),
                                capture_output=True, text=True, timeout=300)
            mark = "✓" if r0.returncode == 0 else "✗"
            print(f"  {mark} 负控 {r:<22} {p} rc={r0.returncode}")

    print("\nrulebench/debt：豁免表条目（现 / 首版 / 净增）")
    total_now = total_then = 0
    for mod, attr, why in BASELINES:
        now = size_of(mod, attr)
        then = first_commit_size(f"{mod}.py", attr)
        if now is None:
            print(f"  · {mod}.{attr:<13} 读不到（{why}）")
            continue
        total_now += now
        total_then += then or 0
        delta = now - (then or 0)
        flag = "+" if delta > 0 else ""
        print(f"  · {mod}.{attr:<13} {now:5d} / {str(then):>5} / {flag}{delta:<5}  {why}")
    print(f"  合计豁免 {total_now} 条（首版 {total_then}，净增 {total_now - total_then:+d}）")

    bad = bool(uncovered or missing_file)
    if strict and bad:
        return 1
    return 1 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
