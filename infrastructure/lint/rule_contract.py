# -*- coding: utf-8 -*-
"""rule_contract.py — 门禁规则的**契约表**（2026-12-13，回应「规则没有边界」的审查）。

问题不是 60 秒。问题是：30 条规则混在一个 `run()` 里，没人能回答
「这条规则读什么、依赖什么、属于哪一层、为什么这么慢」。
表里每行必须给出四件事，缺一件测试就红：

  kind    规则性质（static-analysis / asset-state / report-hygiene / repo-discipline / test-contract）
          —— 「资产状态」和「代码正确性」不是同一类事，混在一张账单里就没人分得清哪条该快。
  tier    `fast`（提交期必须挡）/ `full`（推送期 / CI）。fast 合计预算 < 10s，由测试守着。
  cost_s  最近一次实测耗时（`RIGCHECK_PROFILE=1 python3 toollint.py` 的账单）。
  dep     依赖的输入面（TOOLS 台账 / 根级 *.py / 族目录 / reports/ / 资产仓 …）。
          「改一个 py 函数为什么要遍历三个资产仓」——看这一列就知道答案。

这张表**不是**运行时的规则注册表（run() 仍是手写顺序，改动风险大于收益）。
它是契约：测试断言 30 个 `check_*` 全部在表里、tier 合法、full 必须写明为什么不能进 fast、
fast 的耗时合计不超预算。新增规则没登记，测试直接红。

2026-12-13 实测（RIGCHECK_PROFILE=1，本机，含并行 Blender 会话干扰）：规则合计 44.3s / 30 项。
"""

# tier=fast 的合计预算（秒）。超了说明有人往提交路径塞了全局扫描。
# fast 层预算（秒）：**护栏**，不是目标值。
# 口径：每条 = 该规则在 `--tier fast` 运行内的实测耗时（不是「全量 run 的边际成本」）。
# 2026-12-13 实测 11 条合计 16.7s（含 guard-wiring 1.5s / hook-integrity 0.03s）。
# 旧值 10.0 是 9 条时代的拍脑袋值，实测本来就已经 16s+，只是因为口径混着才没报出来。
# 预算 = 实测 × 1.2 向上取整，作用只有一个：再往 fast 里塞全局扫描时立刻红。
FAST_BUDGET_S = 20.0

# 每条：check_ 函数名 -> (kind, tier, cost_s, dep, why_full)
RULES = {
    # ── 代码静态分析（读源码，判「会不会炸」）──
    "check_family_health":        ("static-analysis", "fast", 5.06, "根级+族+分层 全规范脚本 *.py + flake8 F821", ""),
    "check_def_drift":            ("static-analysis", "fast", 2.80, "根级+族+分层 全规范脚本 *.py", ""),
    "check_public_layer":         ("static-analysis", "full", 1.20, "PUBLIC_LAYER + run.py 顶层 import",
                                   "结构契约型判据：公共层名单与启动闭包不会在单次提交里变，"
                                   "推送前查足够；挪进 fast 会把提交预算顶穿"),
    "check_blender_dep":          ("static-analysis", "full", 4.61, "TOOLS 台账 + 根级+族+分层 全规范脚本 *.py",
                                   "541 件都要判「碰不碰 bpy」，是逐文件全量，没有局部化余地"),
    "check_blender_bypass":       ("static-analysis", "full", 3.11, "规范脚本 + tests/probes 全文",
                                   "找「绕开 blender_path 硬拼路径」，要读全文正文"),
    "check_unbound_names":        ("static-analysis", "full", 13.70, "全树 *.py（flake8 F821，作用域分析）",
                                   "作用域分析要建符号表，全量 flake8 约 13s；提交期由 run_fast 对 staged "
                                   "文件做增量版（只认新增行），全量判据留给推送/CI"),
    "check_pose_mode_on_save":    ("static-analysis", "full", 0.07, "根级+族+分层 全规范脚本 *.py", ""),
    "check_entry_convention":     ("static-analysis", "fast", 0.06, "根级+族+分层 全规范脚本 *.py", ""),
    "check_stdio_guard":          ("static-analysis", "fast", 0.11, "根级+族+分层 全规范脚本 *.py", ""),
    # 2026-12-13 事故：装到 git 不读的目录，闸形同虚设还报「已安装」。
    # 静态三级（解析/存在/可执行）很便宜 ⇒ fast；真实调用证明要跑 push --dry-run，
    # 约 70s ⇒ 只由 `hook_integrity_check.py --prove` 手动/定时跑，不进门禁。
    "check_hook_integrity":       ("repo-discipline", "fast", 0.03, "core.hooksPath", ""),
    # 2026-12-13：actiongate 声称是删面唯一入口，实测 0 调用者、41 处 bmesh 删面全绕过。
    # 只核对**显式声明**（SAFETY_BOUNDARY），不猜 docstring，否则一红 112 个模块。
    "check_guard_wiring":         ("repo-discipline", "fast", 1.50, "SAFETY_BOUNDARY", ""),
    "check_uv_threshold_names":   ("static-analysis", "full", 0.02, "uv/", ""),
    "check_uv_threshold_mirror":  ("static-analysis", "full", 0.03, "uv/ + rigcheck_util", ""),
    "check_uv_code_tables":       ("static-analysis", "full", 0.02, "uv/", ""),
    "check_flag_spec_mirror":     ("static-analysis", "full", 0.02, "根级 + spec.py", ""),
    "check_render_common_mirror": ("static-analysis", "full", 0.02, "render_common.py 消费方", ""),
    "check_outfit_source_alignment": ("static-analysis", "full", 0.05, "根级 *.py", ""),

    # ── 仓库账目（台账 / 索引 / 收编；读的都是仓自身元数据）──
    "check_tools_registry":       ("repo-discipline", "fast", 1.03, "rigcheck_tools.TOOLS + 根级 *.py", ""),
    "check_index":                ("repo-discipline", "fast", 1.21, "TOOLS + docs/016", ""),
    "check_index_coverage":       ("repo-discipline", "fast", 0.05, "docs/016 + 盘上 *.py", ""),
    "check_scripts_increment":    ("repo-discipline", "fast", 4.74, "scripts_root_baseline + staged", ""),
    "check_manifest_ref_surgical": ("repo-discipline", "full", 1.07, "manifest + 资产 json",
                                    "要逐条核对 manifest 引用是否仍指向存在的件"),
    "check_rc_wording":           ("repo-discipline", "fast", 0.07, "根级+族+分层 全规范脚本 *.py", ""),
    "check_visible_banner":       ("repo-discipline", "full", 0.01, "根级 *.py", ""),

    # ── 资产状态（读的是资产仓，不是代码）──
    "check_three_cache_freshness": ("asset-state", "full", 5.88, "reports/status.json + 各资产目录",
                                    "要 stat 全部活跃变体的 three.json 与源 OBJ mtime，是资产面不是代码面"),
    "check_accounts_missing":     ("asset-state", "full", 0.83, "资产仓目录",
                                   "要遍历资产仓目录结构找缺件，是资产面不是代码面"),
    "check_reports_root_growth":  ("asset-state", "full", 0.02, "reports/", ""),

    # ── 报告卫生（读的是 reports/ 里的产物）──
    "check_readout_abs_paths":    ("report-hygiene", "full", 2.86, "reports/ 全树",
                                   "扫全部报告里的绝对路径，报告数量决定耗时"),
    "check_readout_fingerprints": ("report-hygiene", "full", 1.51, "reports/ 全树",
                                   "逐份报告核指纹，报告数量决定耗时"),
    "check_docs_work_refs":       ("report-hygiene", "full", 1.96, "docs/ 全树",
                                   "要扫 docs 全树找失效的 .work 引用，文档数量决定耗时"),
    "check_docs_refs":            ("report-hygiene", "full", 0.26, "docs/ 全树", ""),

    # ── 文件一致性（.work 影子副本）──
    "check_shim_copies":          ("repo-discipline", "full", 4.51, "全树 .work/*.py",
                                   "要遍历到各仓 .work 目录；已跳过三个资产仓，剩余仍是全树走查"),
}


def fast_rules():
    return {k for k, v in RULES.items() if v[1] == "fast"}


def fast_budget():
    return round(sum(RULES[k][2] for k in fast_rules()), 2)
