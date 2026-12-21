"""闸链清单守卫：ci.yml 里六道文档/账本闸不许在合并中悄悄消失。

2026-12-12 实测过一次「判据被覆盖」：兄弟会话用旧快照提交，`docs_pointer_fix` 的
生成块正则与 `registry.tracked_rels` 被整文件换回旧版，代码回到老口径、测试也被换回。
问题不在谁写错，而在**没有任何东西盯着闸链本身**——步骤掉了、命令换了，CI 也只是少跑一步。

这里只钉「命令存在」，不钉顺序与阈值（那些随判据演进）。

用法: python3 tests/test_ci_gate_chain.py
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from paths_hash import LOGICAL_TOOL_PREFIX, main_repo_root

WF = HERE / ".github" / "workflows" / "ci.yml"

REQUIRED = [
    ("docs 指针", "docs_pointer_fix.py main"),
    ("docs_lint", "docs_lint.py"),
    ("台账路径", "tools/asset/ledger_paths.py --check"),
    ("skip 债", "tools/gate/skip_audit.py main/_rigcheck"),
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
    "tools/gate/geom_contract.py --check", "tools/gate/dep_contract.py --check",
    "infrastructure/inventory/script_inventory.py --check-committed-catalog",
    "infrastructure/lint/dupfunc_scan.py --uf-ledger check --index", "term_lint.py",
]
# uf 台账分工（2026-12-20）：工具仓 push 只判站点（未登记/回潮），文档块比对在
# 主仓 pre-push 与 CI g20——台账 1204 在主仓，判据跟着文档放，兄弟重构 uv/ 时
# 工具仓任意 push 不再被文档过期连坐。两个半区各钉一头，防止悄悄搬回去。
PREPUSH_FORBIDDEN = ["--uf-ledger check --index --doc"]
MAIN_PREPUSH_REQUIRED = ["--uf-ledger check --index --doc"]

fails = []


def main():
    if not WF.is_file():
        print("FAIL 1\n - 找不到 .github/workflows/ci.yml")
        return 1
    text = WF.read_text(encoding="utf-8")
    for name, cmd in REQUIRED:
        if cmd not in text:
            fails.append("%s 闸缺命令：%s" % (name, cmd))
    # 挂载点只转发，门禁实现只留在 hooks/。关键命令仍从实现校验。
    pp = HERE / "hooks" / "pre-push"
    ptext = pp.read_text(encoding="utf-8") if pp.is_file() else ""
    for cmd in PREPUSH_REQUIRED:
        if cmd not in ptext:
            fails.append("pre-push 缺命令：%s" % cmd)
    for cmd in PREPUSH_FORBIDDEN:
        if cmd in ptext:
            fails.append("pre-push 不得带回文档比对（挪主仓/CI）：%s" % cmd)
    main_root = main_repo_root(HERE)
    # 独立工具仓没有主仓钩子可查；实际主仓检出时，缺钩子或缺命令仍是错误。
    if ((main_root / "docs").is_dir() or
            ((main_root / LOGICAL_TOOL_PREFIX).resolve() == HERE
             and (main_root / ".git").exists())):
        mp = main_root / ".githooks" / "pre-push"
        mtext = mp.read_text(encoding="utf-8") if mp.is_file() else ""
        for cmd in MAIN_PREPUSH_REQUIRED:
            if cmd not in mtext:
                fails.append("主仓 pre-push 缺命令：%s" % cmd)
    for name in ("pre-push", "pre-commit"):
        p = HERE / ".githooks" / name
        wrapper = p.read_text(encoding="utf-8") if p.is_file() else ""
        if not (HERE / "hooks" / name).is_file() or f'exec sh "$root/hooks/{name}" "$@"' not in wrapper:
            fails.append("版本化钩子未转发给唯一实现：" + name)
    if "schedule:" not in text:
        fails.append("缺夜间定时：主仓单独提交不触发本仓 CI，文档漂了没人看")
    # 全量报告（2026-12-17）：31 次连败每次只见第一个红 —— 闸步骤必须 continue-on-error，
    # 且最后要有一个 if: always() 的汇总裁定，否则又会退回「修一个露一个」。
    import yaml
    wf = yaml.safe_load(text)
    for job in ("gate-checks", "regression", "regression-native-blender", "bpy-bind"):
        cfg = wf["jobs"][job]
        if cfg.get("needs") != "checkout-refs":
            fails.append(job + " 未依赖统一的输入快照")
        for step in cfg["steps"]:
            if step.get("uses", "").startswith("actions/checkout@"):
                if not str(step.get("with", {}).get("ref", "")).startswith("${{ needs.checkout-refs.outputs."):
                    fails.append(job + " 有 checkout 未固定提交")
    ref_commands = {
        "checkout-refs": "python3 core/ci_checkout_refs.py plan",
        "gate-checks": "python3 main/_rigcheck/core/ci_checkout_refs.py record --scope gate --out gate-workspace.json",
        "regression": "python3 main/_rigcheck/core/ci_checkout_refs.py record --scope gate --out workspace.json",
        "bpy-bind": "python3 main/_rigcheck/core/ci_checkout_refs.py record --scope binding --out binding-workspace.json",
    }
    for job, command in ref_commands.items():
        if not any(step.get("run") == command for step in wf["jobs"][job]["steps"]):
            fails.append(f"{job} 缺少版本取证命令：{command}")
    if not (HERE / "core" / "ci_checkout_refs.py").is_file():
        fails.append("版本取证命令指向不存在的脚本")
    jobs = wf["jobs"]
    g04 = next((step.get("run", "") for step in jobs["gate-checks"]["steps"]
                if step.get("id") == "g04"), "")
    if ('BASE=$(python3 core/ci_checkout_refs.py lint-base) || exit $?' not in g04
            or 'toollint.py --since "$BASE"' not in g04
            or "origin/master" in g04):
        fails.append("g04 须先确认事件基线、拒绝后停止，再检查该区间")
    shard = jobs["regression"]
    strategy = shard["strategy"]
    if strategy.get("fail-fast") is not False or strategy["matrix"].get("shard") != [1, 2, 3]:
        fails.append("CI 回归须三分片独立运行、分片失败不取消其它分片")
    shard_runs = [step.get("run", "") for step in shard["steps"]]
    if not any('testrun.py --shard "$SHARD" --json' in cmd for cmd in shard_runs):
        fails.append("CI 回归分片缺全量串行入口或 JSON")
    if any("--jobs" in cmd or "--quick" in cmd for cmd in shard_runs):
        fails.append("分片内不得启用共享工作区并发或省略测试")
    native = jobs.get("regression-native-blender", {})
    native_steps = native.get("steps", [])
    native_commands = [step.get("run", "") for step in native_steps]
    if (native.get("needs") != "checkout-refs"
            or not any('testrun.py --native-blender --json' in cmd for cmd in native_commands)
            or not any("record --scope gate --out workspace.json" in cmd for cmd in native_commands)):
        fails.append("独立 Blender CLI 缺固定输入凭据或原生执行入口")
    artifacts = [step.get("with", {}) for step in native_steps
                 if step.get("uses", "").startswith("actions/upload-artifact@")]
    if not any(x.get("name") == "regression-${{ github.run_attempt }}-native-blender"
               and {"regression.json", "workspace.json"} <= set(x.get("path", "").split())
               for x in artifacts):
        fails.append("独立 Blender CLI 缺同批次测试报告与输入凭据")
    if not any('--shard "$SHARD" --json' in cmd and "--native-blender" in cmd for cmd in shard_runs):
        fails.append("普通分片未移出原生清单，会重复执行")
    installer = "infrastructure/ci/install_blender_cli.sh"
    if not (HERE / installer).is_file() or not any(installer in cmd for cmd in native_commands):
        fails.append("独立 Blender CLI 未使用校验安装器")
    cache = next((step.get("with", {}) for step in native_steps
                  if step.get("uses", "").startswith("actions/cache/restore@")), {})
    if (cache.get("restore-keys") or "blender-linux-x64.lock" not in cache.get("key", "")
            or not all(k in cache.get("key", "") for k in ("runner.os", "runner.arch"))):
        fails.append("Blender 下载缓存应按系统/架构/校验锁精确匹配")
    if any("requirements-bpy.txt" in cmd for cmd in native_commands):
        fails.append("独立 Blender CLI 不得再装 bpy wheel")
    final = jobs["gate"]
    if final.get("if") != "always()" or set(final.get("needs", [])) != {
            "checkout-refs", "gate-checks", "regression", "regression-native-blender",
            "bpy-bind", "pkg"}:
        fails.append("required gate 必须总是汇总常规门禁、三分片、独立 Blender CLI、bpy-bind 与 pkg")
    judge = final["steps"][-1]
    jenv = judge.get("env", {})
    if ("ci_regression.py" not in judge.get("run", "")
            or "--native-blender" not in judge.get("run", "")
            or '"$NATIVE_RESULT" != success' not in judge.get("run", "")
            or '"$BPY_RESULT" != success' not in judge.get("run", "")
            or '"$PKG_RESULT" != success' not in judge.get("run", "")
            or jenv.get("NATIVE_RESULT") != "${{ needs.regression-native-blender.result }}"
            or jenv.get("REGRESSION_RESULT") != "${{ needs.regression.result }}"
            or jenv.get("CHECKS_RESULT") != "${{ needs.gate-checks.result }}"
            or jenv.get("BPY_RESULT") != "${{ needs.bpy-bind.result }}"
            or jenv.get("PKG_RESULT") != "${{ needs.pkg.result }}"
            or judge.get("continue-on-error")):
        fails.append("required gate 未强制核对三分片、独立 Blender CLI、bpy-bind、pkg 和常规门禁")
    # 重跑语义：artifact 名保留 attempt（ci_history 靠它识别尝试号），
    # gate 下载全部 attempt 的报告，由 ci_regression.py 每分片取最新 attempt。
    dl = next((step.get("with", {}) for step in final.get("steps", [])
               if step.get("uses", "").startswith("actions/download-artifact@")), {})
    if dl.get("pattern") != "regression-*" or dl.get("path") != "shard-results":
        fails.append("gate 必须下载全部 attempt 的 regression-* 报告供分片级合并")
    shard_up = [step.get("with", {}) for step in shard.get("steps", [])
                if step.get("uses", "").startswith("actions/upload-artifact@")]
    if not any(x.get("name") == "regression-${{ github.run_attempt }}-${{ matrix.shard }}"
               for x in shard_up):
        fails.append("分片 artifact 名须带 run_attempt（ci_history 依赖它区分重跑尝试）")
    # bpy 车道空清单不算绿：清单为空时必须显式报错退出。
    bpy_steps_bash = "\n".join(str(step.get("run", "")) for step in jobs["bpy-bind"].get("steps", []))
    if "bpy_tests.txt 没有任何测试条目" not in bpy_steps_bash or "exit 1" not in bpy_steps_bash:
        fails.append("bpy_bind 车道在 bpy_tests.txt 为空时必须失败，不得空跑绿")
    gsteps = jobs["gate-checks"]["steps"]
    # 查 workflow 的实际命令及目标文件，脚本迁移时不维护第二套路径。
    by_id = {step.get("id"): step for step in gsteps}
    prebind = next((step for step in jobs["bpy-bind"]["steps"]
                    if step.get("name", "").startswith("绑前闸门自测")), {})
    for label, step, prefix, mode in (
        ("浏览器冒烟", by_id.get("g01", {}), r"^ *python main/_rigcheck/", "--boot-only"),
        ("浏览器夹具", by_id.get("g02", {}), r"^ *python main/_rigcheck/", "--fixture"),
        ("绑前自测", prebind, r"^ *\(cd main/_rigcheck && python -W ignore ", None),
    ):
        call = re.search(prefix + r"([\w/.-]+\.py)(?=[ )])([^\n]*)", step.get("run", ""), re.M)
        if not call:
            fails.append(f"{label} 缺少 Python 入口命令")
        elif not (HERE / call[1]).is_file():
            fails.append(f"{label} 指向不存在的脚本：{call[1]}")
        elif mode and mode not in call[2].split("|", 1)[0].split():
            fails.append(f"{label} 缺参数：{mode}")
    gated = [s for s in gsteps if str(s.get("id", "")).startswith("g")]
    if {s["id"] for s in gated} != {f"g{n:02d}" for n in range(1, 25)}:
        fails.append("g01–g24 门禁集合变了")
    for s in gated:
        if s.get("continue-on-error") is not True:
            fails.append("闸步骤 %s 缺 continue-on-error: true" % s.get("id"))
    tailstep = gsteps[-1]
    preflight = by_id.get("devcheck_selftest", {})
    preflight_calls = [s for s in gsteps if "tests/test_devcheck.py" in s.get("run", "")]
    if (not preflight or preflight_calls != [preflight]
            or preflight.get("continue-on-error") is not True
            or preflight.get("if") is not None
            or (tailstep.get("env") or {}).get("DEVCHECK_OUTCOME") != "${{ steps.devcheck_selftest.outcome }}"):
        fails.append("开发预检自测需独立运行、失败不截断其余门禁且仍阻断汇总")
    g20 = (by_id.get("g20") or {}).get("run", "")
    if ('shopt -s nullglob' not in g20 or 'docs=(main/docs/1204-*.md)' not in g20
            or '[ "${#docs[@]}" -ne 1 ]' not in g20
            or '--index --require-doc --doc "${docs[0]}"' not in g20):
        fails.append("g20 须核对唯一文档及其暂存区生成块，不能退回仅扫站点")
    g24 = (by_id.get("g24") or {}).get("run", "")
    writes = [line.strip() for line in g24.splitlines() if "run.py table main --write" in line]
    if len(writes) != 1 or "--only docs-index" not in writes[0]:
        fails.append("g24 归档索引诊断只能定向重建 docs-index")
    bash = shutil.which("bash")
    if bash:
        cases = (
            ("success", "success", 0),
            ("failure", "success", 1),
            ("skipped", "success", 1),
            ("success", "skipped", 1),
            ("success", "failure", 1),
        )
        for preflight_result, first_gate, expected_rc in cases:
            outcomes = [f"g{n:02d}={first_gate if n == 1 else 'success'}" for n in range(1, 25)]
            env = dict(os.environ, DEVCHECK_OUTCOME=preflight_result,
                       BPY_RESULT="success", PKG_RESULT="success",
                       GATE_OUTCOMES=" ".join(outcomes), GATE_NAMES="g01=test")
            proc = subprocess.run([bash, "-e", "-c", tailstep["run"]], capture_output=True,
                                  text=True, encoding="utf-8", env=env, timeout=10)
            if proc.returncode != expected_rc or (expected_rc and "全部绿" in proc.stdout):
                fails.append(f"汇总误判：开发预检={preflight_result}，g01={first_gate}，rc={proc.returncode}")
    if tailstep.get("if") != "always()" or "GATE_OUTCOMES" not in (tailstep.get("env") or {}):
        fails.append("gate job 末尾缺全量报告汇总裁定（if: always() + GATE_OUTCOMES）")
    for s in gated:
        if "steps.%s.outcome" % s["id"] not in str(tailstep.get("env", {}).get("GATE_OUTCOMES", "")):
            fails.append("汇总裁定没有盯 %s 的 outcome" % s["id"])
    # 步骤级超时（2026-12-21 第三轮扩容到全部 workflow）：
    # ① 每个 run 步骤都要有 timeout-minutes；
    # ② 步骤上限之和 ≤ 所在 job 的 timeout，否则多个慢步骤叠加会撞 job 级超时，
    #    末尾汇总裁定不执行、逐闸/逐分片结论全丢（只看到 "exceeded maximum execution time"）。
    for wf_path in sorted(WF.parent.glob("*.yml")):
        wdata = yaml.safe_load(wf_path.read_text(encoding="utf-8")) or {}
        wjobs = wdata.get("jobs") or {}
        for jn, cfg in wjobs.items():
            caps = []
            for step in cfg.get("steps", []):
                if "run" not in step:
                    continue
                tm = step.get("timeout-minutes")
                label = step.get("name") or step.get("id") or "run"
                if not (isinstance(tm, int) and tm > 0):
                    fails.append(f"{wf_path.name}/{jn} 步骤缺步骤级 timeout-minutes：{label}")
                    continue
                caps.append(tm)
            jt = cfg.get("timeout-minutes")
            if caps:
                if not (isinstance(jt, int) and jt > 0):
                    fails.append(f"{wf_path.name}/{jn} 含 run 步骤但 job 缺 timeout-minutes")
                elif sum(caps) > jt:
                    fails.append(f"{wf_path.name}/{jn} 步骤超时上限之和 {sum(caps)} > job 上限 {jt}"
                                 "（多步叠加会耗尽 job 预算、吞掉末尾汇总裁定）")
            # needs 引用必须指向真实存在的 job id
            needs = cfg.get("needs")
            if isinstance(needs, str):
                needs = [needs]
            for dep in needs or []:
                if dep not in wjobs:
                    fails.append(f"{wf_path.name}/{jn} needs 了不存在的 job：{dep}")
        for ref in sorted(set(re.findall(r"needs\.([A-Za-z0-9_-]+)", wf_path.read_text(encoding="utf-8")))):
            if ref not in wjobs:
                fails.append(f"{wf_path.name} 表达式引用了不存在的 job：needs.{ref}")
    # 分片车道禁用系统 Blender 自动探测（只认显式 RIGCHECK_BLENDER 或明确没有）；
    # native 车道靠锁定 CLI 注入 RIGCHECK_BLENDER，不得禁用。
    shard_step = next((s for s in shard.get("steps", [])
                       if "testrun.py --shard" in s.get("run", "")), {})
    if (shard_step.get("env") or {}).get("RIGCHECK_NO_SYSTEM_BLENDER") != "1":
        fails.append("回归分片车道必须设 RIGCHECK_NO_SYSTEM_BLENDER=1，防 runner 自带 Blender 污染")
    native_env_blob = "\n".join(str(s.get("env") or "") + "\n" + str(s.get("run") or "")
                                 for s in native_steps)
    if "RIGCHECK_NO_SYSTEM_BLENDER" in native_env_blob:
        fails.append("native Blender 车道不得设 RIGCHECK_NO_SYSTEM_BLENDER（它用锁版 CLI）")
    # 失败告警（2026-12-21 第三轮）：ci-history 靠 workflow_run 在 master 失败时开/更新 issue，
    # 恢复绿自动关闭；权限只多一个 issues: write；PR 失败不触发（branches: [master]）。
    hwf = WF.parent / "ci-history.yml"
    if not hwf.is_file():
        fails.append("缺少 .github/workflows/ci-history.yml")
    else:
        htxt = hwf.read_text(encoding="utf-8")
        hdata = yaml.safe_load(htxt) or {}
        if (hdata.get("permissions") or {}).get("issues") != "write":
            fails.append("ci-history 缺 issues: write（master CI 失败告警需要开/更新 issue）")
        hjobs = hdata.get("jobs") or {}
        hj = hjobs.get("history") or {}
        hsteps = hj.get("steps") or []
        fail_steps = [s for s in hsteps
                      if s.get("if") == "github.event_name == 'workflow_run' && "
                                       "github.event.workflow_run.conclusion == 'failure'"]
        ok_steps = [s for s in hsteps
                    if s.get("if") == "github.event_name == 'workflow_run' && "
                                     "github.event.workflow_run.conclusion == 'success'"]
        fail_cmd = "\n".join(s.get("run", "") for s in fail_steps)
        ok_cmd = "\n".join(s.get("run", "") for s in ok_steps)
        if not fail_steps or "gh issue create" not in fail_cmd or "gh issue edit" not in fail_cmd \
                or "in:title CI 失败：master" not in fail_cmd:
            fails.append("ci-history 缺失败告警步骤（按标题去重开/更新 issue）")
        if not ok_steps or "gh issue close" not in ok_cmd:
            fails.append("ci-history 缺恢复绿后自动关闭失败 issue 的步骤")
    # action 更新通道：pin 了 SHA 就必须有更新来源（Dependabot，github-actions 生态）。
    dep = WF.parent.parent / "dependabot.yml"
    if not dep.is_file():
        fails.append("缺少 .github/dependabot.yml（pinned actions 需要更新通道）")
    else:
        ddata = yaml.safe_load(dep.read_text(encoding="utf-8")) or {}
        eco = [u.get("package-ecosystem") for u in ddata.get("updates") or []]
        if "github-actions" not in eco:
            fails.append("dependabot.yml 未配置 github-actions 生态")
    # 供应链：workflows 里的第三方 action 必须 pin 到 40 位提交 SHA（注释标版本号），
    # 且同一 action 在所有 workflow 里只能指向同一个 SHA；本地 ./ 动作除外。
    pinned = {}
    for wf_path in sorted(WF.parent.glob("*.yml")):
        for ln, line in enumerate(wf_path.read_text(encoding="utf-8").splitlines(), 1):
            m = re.search(r"\buses:\s*([^\s#]+)(.*)$", line)
            if not m or m.group(1).startswith("./"):
                continue
            ref, tail = m.group(1), m.group(2)
            am = re.fullmatch(r"([\w.-]+/[\w.-]+(?:/[\w.-]+)?)@([0-9a-f]{40})", ref)
            if not am:
                fails.append(f"{wf_path.name}:{ln} action 未 pin 提交 SHA：{ref}")
                continue
            if not re.search(r"#\s*v\d+\.\d+\.\d+", tail):
                fails.append(f"{wf_path.name}:{ln} pin 了 SHA 但缺 `# vX.Y.Z` 版本注释：{ref}")
            prev = pinned.setdefault(am.group(1), (am.group(2), f"{wf_path.name}:{ln}"))
            if prev[0] != am.group(2):
                fails.append(f"{am.group(1)} 在 {prev[1]} 与 {wf_path.name}:{ln} 指向不同 SHA")
    if not pinned:
        fails.append("workflows 里没有任何 pinned action，解析逻辑可能失效")
    # 供应链：依赖清单每条都必须有上界（或 == 精确锁），防上游大版本半夜打进 CI。
    for req_name in ("requirements-ci.txt", "requirements-bpy.txt"):
        rp = HERE / req_name
        if not rp.is_file():
            fails.append(f"缺少 {req_name}")
            continue
        for ln, line in enumerate(rp.read_text(encoding="utf-8").splitlines(), 1):
            spec = line.split("#", 1)[0].strip()
            if not spec or "==" in spec or "<" in spec:
                continue
            fails.append(f"{req_name}:{ln} 依赖既未精确锁也没有上界：{spec}")
    # 供应链：three tarball 运行时从 npm 拉取，必须按入库 three.lock 校验 sha512。
    three_lock = HERE / "infrastructure" / "ci" / "three.lock"
    tv_path = HERE / "defect_viewer" / "THREE_VERSION"
    if not three_lock.is_file():
        fails.append("缺少 infrastructure/ci/three.lock（three tarball 完整性锁）")
    elif tv_path.is_file():
        fields = three_lock.read_text(encoding="utf-8").strip().split()
        if len(fields) != 2 or not re.fullmatch(r"[0-9a-f]{128}", fields[1]):
            fails.append("three.lock 格式应为 `<version> <128位小写sha512>` 单行")
        elif fields[0] != tv_path.read_text(encoding="utf-8").strip():
            fails.append(f"three.lock 版本 {fields[0]} 与 THREE_VERSION "
                         f"{tv_path.read_text(encoding='utf-8').strip()} 漂移")
    if "three.lock" not in text or "sha512sum -c" not in text:
        fails.append("ci.yml 的 three 依赖步骤未按 three.lock 校验 sha512")
    # 跨仓输入锁巡检：必须有每日漂移检查工作流，且它只报警不改锁（刷新走人工确认）。
    drift_wf = WF.parent / "ci-lock-drift.yml"
    if not drift_wf.is_file():
        fails.append("缺少 .github/workflows/ci-lock-drift.yml（跨仓输入锁漂移巡检）")
    else:
        dtxt = "\n".join(ln for ln in drift_wf.read_text(encoding="utf-8").splitlines()
                          if not ln.strip().startswith("#"))
        if "lock --check" not in dtxt:
            fails.append("ci-lock-drift 未调用 core/ci_checkout_refs.py lock --check")
        if "lock --write" in dtxt or "contents: write" in dtxt:
            fails.append("ci-lock-drift 不得自动改写或提交跨仓输入锁（巡检只报警）")
    if fails:
        print("FAIL %d" % len(fails))
        for f in fails:
            print(" -", f)
        return 1
    print("PASS %d" % len(REQUIRED))
    return 0


if __name__ == "__main__":
    sys.exit(main())
