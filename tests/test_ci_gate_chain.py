"""闸链清单守卫：ci.yml 里六道文档/账本闸不许在合并中悄悄消失。

2026-12-12 实测过一次「判据被覆盖」：兄弟会话用旧快照提交，`docs_pointer_fix` 的
生成块正则与 `registry.tracked_rels` 被整文件换回旧版，代码回到老口径、测试也被换回。
问题不在谁写错，而在**没有任何东西盯着闸链本身**——步骤掉了、命令换了，CI 也只是少跑一步。

这里只钉「命令存在」，不钉顺序与阈值（那些随判据演进）。

用法: python3 tests/test_ci_gate_chain.py
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

WF = HERE / ".github" / "workflows" / "ci.yml"

REQUIRED = [
    ("docs 指针", "docs_pointer_fix.py main"),
    ("docs_lint", "docs_lint.py"),
    ("台账路径", "ledger_paths.py --check"),
    ("判据账本", "criteria_audit.py --check"),
    ("同名模块", "dup_gate.py --check"),
    ("生成块", "run.py table main --check"),
    # 2026-12-17 补钉：12-16 新接的本地闸此前只在 pre-commit paths 段，SKIP 即永久跳过。
    ("术语歧义", "term_lint.py main"),
    ("文档规模", "doc_scale.py main --check"),
    ("入口契约", "entry_check.py"),
]

# push 侧闸链：12-15 一次「同步 .githooks」提交静默删掉过 geom/dep 两段，没有任何测试盯着。
PREPUSH_REQUIRED = [
    "toollint.py", "pkgcheck", "--tier fast",
    "geom_contract.py --check", "dep_contract.py --check",
    "dupfunc_scan.py --uf-ledger check --index", "term_lint.py",
]

fails = []


def main():
    if not WF.is_file():
        print("FAIL 1\n - 找不到 .github/workflows/ci.yml")
        return 1
    text = WF.read_text(encoding="utf-8")
    for name, cmd in REQUIRED:
        if cmd not in text:
            fails.append("%s 闸缺命令：%s" % (name, cmd))
    # push 侧：两份副本必须一字不差（hooks/ 是实现，.githooks/ 是挂载点），且命令不许静默消失
    pp = HERE / "hooks" / "pre-push"
    pp2 = HERE / ".githooks" / "pre-push"
    ptext = pp.read_text(encoding="utf-8") if pp.is_file() else ""
    for cmd in PREPUSH_REQUIRED:
        if cmd not in ptext:
            fails.append("pre-push 缺命令：%s" % cmd)
    for a, b in ((pp, pp2), (HERE / "hooks" / "pre-commit", HERE / ".githooks" / "pre-commit")):
        if not (a.is_file() and b.is_file() and a.read_bytes() == b.read_bytes()):
            fails.append("钩子两份副本不一致：%s vs %s" % (a.name, b.name))
    if "schedule:" not in text:
        fails.append("缺夜间定时：主仓单独提交不触发本仓 CI，文档漂了没人看")
    # 全量报告（2026-12-17）：31 次连败每次只见第一个红 —— 闸步骤必须 continue-on-error，
    # 且最后要有一个 if: always() 的汇总裁定，否则又会退回「修一个露一个」。
    import yaml
    wf = yaml.safe_load(text)
    gsteps = wf["jobs"]["gate"]["steps"]
    gated = [s for s in gsteps if str(s.get("id", "")).startswith("g")]
    if len(gated) < 20:
        fails.append("gate job 带 id 的闸步骤只有 %d 步（continue-on-error 被删？）" % len(gated))
    for s in gated:
        if s.get("continue-on-error") is not True:
            fails.append("闸步骤 %s 缺 continue-on-error: true" % s.get("id"))
    tailstep = gsteps[-1]
    if tailstep.get("if") != "always()" or "GATE_OUTCOMES" not in (tailstep.get("env") or {}):
        fails.append("gate job 末尾缺全量报告汇总裁定（if: always() + GATE_OUTCOMES）")
    for s in gated:
        if "steps.%s.outcome" % s["id"] not in str(tailstep.get("env", {}).get("GATE_OUTCOMES", "")):
            fails.append("汇总裁定没有盯 %s 的 outcome" % s["id"])
    if fails:
        print("FAIL %d" % len(fails))
        for f in fails:
            print(" -", f)
        return 1
    print("PASS %d" % len(REQUIRED))
    return 0


if __name__ == "__main__":
    sys.exit(main())
