"""门禁双向回归：红线带电 + 绿线正常 + 挂载点不被误改 + 静默链不断。

fast 段（默认跑，秒级）：静态断言 bind_flow 的挂载点仍是「拆件出口 → 01_parts」。
blender 段（--blender）：真跑原始/清理后 blend，断言 rc 与点名。
"""
import glob, json, os, re, subprocess, sys, argparse, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
# tests/ 直跑时 sys.path[0] 是 tests/，够不到 _rigcheck/ 的 blender_path（IMPORT_FAIL 实测）
sys.path.insert(0, os.path.dirname(HERE))


class _Skip(Exception):
    """「验不了」≠「过了」≠「坏了」：第三种结果必须单独喊出来，并计入汇总。"""
from infrastructure.registry import blender_path
from paths_hash import dist_path
BLENDER = blender_path.find()
RAW = str(dist_path("千恋万花-丛雨/私服/绑定工作区（tripo-p2.0）/congyu_tpose_p2_bind.blend"))
WORK = os.path.join(os.path.dirname(RAW), ".work")
CLEAN_FIX = os.environ.get("CONTRACT_CLEAN_BLEND") or os.path.join(WORK, "fixtures/01_parts_clean.blend")
CLEAN_SRC = os.path.join(WORK, "flow_t/01_parts.blend")
CLEAN = CLEAN_FIX


def ensure_clean():
    """fixture 不落 git；缺了就按入口清理重建（blender -b 源 -P make_clean_fixture）。"""
    if os.path.isfile(CLEAN_FIX):
        return CLEAN_FIX
    assert os.path.isfile(CLEAN_SRC), f"缺源样本 {CLEAN_SRC}"
    p = subprocess.run([BLENDER, "-b", CLEAN_SRC, "--python-exit-code", "1",
                        "-P", os.path.join(HERE, "make_clean_fixture.py"),
                        "--", CLEAN_SRC, CLEAN_FIX], capture_output=True, text=True, timeout=600)
    assert p.returncode == 0 and os.path.isfile(CLEAN_FIX), f"重建 fixture 失败 rc={p.returncode}"
    return CLEAN_FIX
ZERO_PARTS = ["arm_L_01", "arm_R_01", "foot_L_01"]

# 铁律：--python-exit-code 必须在 -P 之前，否则 Blender 按顺序解析后直接忽略（实测 rc=0）
def run_contract(blend, block, extra=()):
    cmd = [BLENDER, "-b", blend, "--python-exit-code", "1",
           "-P", os.path.join(ROOT, "_rigcheck/split/split_contract.py"),
           "--", "--block", block, *extra]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout + p.stderr


def t_mount_point():
    import ast as _ast
    src = open(os.path.join(ROOT, "_rigcheck/bind/bind_flow.py"), encoding="utf-8").read()
    assert "01_parts_contract.json" in src, "manifest 落盘名被改"
    assert re.search(r'--block", "zero_area,transforms,material"', src), "critical 列表被改"
    assert "01_parts" in src, "挂载的 blend 不是清理后 01_parts"
    calls = [n for n in _ast.walk(_ast.parse(src))
             if isinstance(n, _ast.Call)
             and isinstance(n.func, _ast.Name) and n.func.id == "blender_argv"]
    assert len(calls) == 1, f"bind_flow 应有且仅有 1 处 blender_argv 调用，实际 {len(calls)}"
    call = calls[0]
    assert len(call.args) >= 2 and _ast.unparse(call.args[1]) == "script", "必须把 split_contract 脚本交给 blender_argv"
    kw = {k.arg: k.value for k in call.keywords}
    assert "blend" in kw and _ast.unparse(kw["blend"]) == "blend_path", "挂载的 blend 不是清理后 01_parts"
    assert "exit_code" in kw and not (isinstance(kw["exit_code"], _ast.Constant) and kw["exit_code"].value is None), \
        "bind_flow 调用必须带 --python-exit-code（由 blender_argv 保证排在 -P 之前）"
    assert '"--python-exit-code"' not in src, "bind_flow 不应再手拼 --python-exit-code"
    return "挂载点=01_parts，三项 critical 未被改，argv 由 blender_argv 统一构造"


def _is_blender_head(n):
    """列表首元素是不是「Blender 可执行」的几种写法。"""
    import ast as _ast
    if isinstance(n, _ast.Name):
        return n.id in ("BLENDER", "blender")
    if isinstance(n, _ast.Call):
        f = n.func
        return (getattr(f, "id", "") == "_find_blender"
                or getattr(f, "attr", "") == "binary_path")
    return False


def t_all_callers_flag():
    """仓内每个真实 subprocess Blender 调用都必须带 --python-exit-code，且排在 -P/--python 之前。

    2026-12-11 改：原来拿正则在源码文本上扫 `[BLENDER, ...]`，把 toollint.py 的
    **docstring 示例**也当成了真调用（那条是规则说明，永远不该红）。改走 AST 只认
    真实的 list 字面量节点——字符串和注释里的示例从此进不来。
    """
    import ast as _ast
    import pathlib
    bad, total = [], 0
    for f in pathlib.Path(ROOT, "_rigcheck").rglob("*.py"):
        txt = f.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = _ast.parse(txt)
        except SyntaxError:
            continue
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.List) or not node.elts:
                continue
            if not _is_blender_head(node.elts[0]):
                continue
            seg = _ast.get_source_segment(txt, node) or ""
            if "boom" in seg:      # t_flag_order 的反例写法，故意不带
                continue
            if '"-P"' not in seg and '"--python"' not in seg:
                continue
            total += 1
            i_flag = seg.find('"--python-exit-code"')
            i_py = min([i for i in (seg.find('"-P"'), seg.find('"--python"')) if i >= 0])
            if i_flag < 0:
                bad.append((str(f), "缺 flag", seg[:90]))
            elif i_flag > i_py:
                bad.append((str(f), "flag 在 -P 之后", seg[:90]))
    assert not bad, "未带/错位 --python-exit-code：\n" + "\n".join("%s %s %s" % b for b in bad)
    return f"{total} 个 Blender 调用点全部带 flag 且顺序正确"


def t_blender_argv_single_source():
    """活跃脚本不得再手拼 Blender argv（统一走 blender_path.blender_argv）。

    只豁免 tests/（其中夹具故意构造正反例）与冻结实验脚本 diagnostics/probes/probe_batch10_equiv.py；
    新脚本即使 flag 顺序写对，也应在唯一实现里构造，避免再漂移出 `--`/顺序/类型分支。
    """
    import ast as _ast
    import pathlib
    allowed = {"diagnostics/probes/probe_batch10_equiv.py"}
    bad = []
    for f in pathlib.Path(ROOT, "_rigcheck").rglob("*.py"):
        if "tests" in f.parts or f.name in allowed:
            continue
        txt = f.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = _ast.parse(txt)
        except SyntaxError:
            continue
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.List) or not node.elts:
                continue
            if not _is_blender_head(node.elts[0]):
                continue
            if not any(isinstance(e, _ast.Constant) and e.value in ("-P", "--python")
                       for e in node.elts):
                continue
            seg = _ast.get_source_segment(txt, node) or ""
            if "boom" in seg:
                continue
            bad.append(f"{f}:{node.lineno}: {seg[:80]}")
    assert not bad, "仍有手拼 Blender 命令列表：\n" + "\n".join(bad)
    return "活跃脚本 0 处手拼 Blender 命令列表（统一走 blender_argv）"


def t_fixture_source_hash():
    """fixture 是确定性派生物：源 01_parts.blend 的 sha256 必须与登记一致。"""
    import hashlib, json
    reg = json.load(open(os.path.join(HERE, "fixture_contract.json"), encoding="utf-8"))
    src = os.path.join(ROOT, reg["src_rel"])
    if not os.path.isfile(src):
        # 2026-12-11：源在 .work/ 里，已按 docs/219 清理（料不进库）。这条不是回归，
        # 是「验不了」。永久红会把整条闸门教成噪音，所以显式 SKIP 并喊出来——
        # 静默通过才是真问题（绿色必须自己说清是怎么绿的）。
        raise _Skip(f"缺 fixture 源 {reg['src_rel']}（.work 已按 docs/219 清理，重建后自动恢复判定）")
    sha = hashlib.sha256(open(src, "rb").read()).hexdigest()
    assert sha == reg["src_sha256"], (
        "flow_t/01_parts.blend 被改动（源 sha 漂移）：%s… ≠ 登记 %s…\n"
        "若是有意替换，请重跑 make_clean_fixture.py 并更新 fixture_contract.json"
        % (sha[:16], reg["src_sha256"][:16]))
    man = os.path.join(CLEAN_FIX + ".manifest.json")
    if os.path.isfile(man):
        m = json.load(open(man, encoding="utf-8"))
        assert m["src_sha256"] == reg["src_sha256"], "现有 fixture 由另一个源版本生成，需重建"
        if "geom_sha256" in reg:
            assert m.get("geom_sha256") == reg["geom_sha256"], (
                "源未变但派生几何漂移（out 摘要不一致）：修派生，不要更新 golden 值")
    return f"fixture 源 sha={sha[:12]} 与登记一致"


def t_rc_classify():
    sys.path.insert(0, os.path.join(ROOT, "_rigcheck"))
    from tools.gate import gate_rc
    cases = [(0, "", "ok"), (1, "", "asset_fail"), (97, "", "infra_crash"),
             (2, "Traceback (most recent call last)", "infra_crash"),
             (2, "usage: x.py [-h]", "usage_error"), (124, "", "timeout"),
             (137, "Killed", "infra_crash"), (139, "Segmentation fault", "infra_crash"),
             (-11, "", "infra_crash"), (5, "", "infra_crash"),
             (2, "Fatal Python error: Segmentation fault", "infra_crash")]
    for rc, log, want in cases:
        got = gate_rc.classify(rc, log)
        assert got == want, f"rc={rc} log={log[:20]!r} 期望 {want} 实得 {got}"
    return f"{len(cases)} 个 rc 分类断言通过"


def t_rc_resolve():
    """字段优先 / 缺失回退 / 值非法报错——三条路径都要带电。"""
    sys.path.insert(0, os.path.join(ROOT, "_rigcheck"))
    from tools.gate import gate_rc
    tb = "Traceback (most recent call last):"
    cases = [
        ({"rc_class": "ok"}, 0, "", "ok"),
        ({"rc_class": "timeout"}, 124, "", "timeout"),
        ({"rc_class": "ok_report_only"}, 1, "", "ok_report_only"),
        ({}, 2, tb, "infra_crash"),            # 回退：崩溃
        ({}, 2, "usage: x.py [-h]", "usage_error"),  # 回退：用法错误
        ({}, 97, "", "infra_crash"),
        ({}, 137, "Killed", "infra_crash"),
    ]
    for man, rc, log, want in cases:
        got = gate_rc.resolve(man, rc, log)
        assert got == want, f"resolve({man}, rc={rc}) 期望 {want} 实得 {got}"
    # 字段合法但与 rc 矛盾 → 同一条拒绝路径
    for man, rc in (({"rc_class": "ok"}, 1), ({"rc_class": "asset_fail"}, 0),
                    ({"rc_class": "timeout"}, 0), ({"rc_class": "infra_crash"}, 0)):
        try:
            gate_rc.resolve(man, rc, "")
        except ValueError:
            continue
        raise AssertionError(f"{man} 与 rc={rc} 矛盾却没报错")
    assert gate_rc.resolve({"rc_class": "ok_report_only"}, 0, "") == "ok_report_only"
    for bad in ("FAIL", "", "crash", "ok "):
        try:
            gate_rc.resolve({"rc_class": bad}, 0, "")
        except ValueError:
            continue
        raise AssertionError(f"非法 rc_class {bad!r} 应报错，却被透传")
    return f"{len(cases)} 条字段/回退路径 + 4 条非法值 + 4 条 rc 矛盾全部带电"


def t_shell_def_single_source():
    """壳连通只能有一份实现：除 tools/geometry/topology.py 外不得自己写 edge_keys 并查集。"""
    top = open(os.path.join(ROOT, "_rigcheck/topology.py"), encoding="utf-8").read()
    assert 'SHELL_DEF = "face"' in top, "默认口径必须是 face（与门禁 islands 一致）"
    for f in ("preview/preview_parts.py", "split/split_risk.py", "split/split_contract.py"):
        src = open(os.path.join(ROOT, "_rigcheck", f), encoding="utf-8").read()
        assert "import topology" in src, f"{f} 未接线 topology"
        assert "edge_keys" not in src, f"{f} 仍有自己的共边实现"
    sc = open(os.path.join(ROOT, "_rigcheck/split/split_contract.py"), encoding="utf-8").read()
    assert '"shell_def": topology.SHELL_DEF' in sc, "契约未记录 shell_def"
    return "壳实现单源 + 契约记录口径"


def t_canary_raise():
    """不依赖业务代码：flag 链路必须仍然带电（Blender 升级先红在这里）。"""
    canary = os.path.join(HERE, "canary_raise.py")
    p = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "2",
                        "-P", canary], capture_output=True, text=True, timeout=300)
    assert p.returncode == 2, f"canary 应 rc=2，实际 {p.returncode}"
    assert "canary: flag 链路必须带电" in (p.stdout + p.stderr), "canary 消息没打出来"
    return "canary rc=2 且消息可见"


def t_raw_red():
    assert os.path.isfile(RAW), f"缺样本 {RAW}"
    rc, out = run_contract(RAW, "zero_area,transforms,material")
    assert rc == 1, f"原始 blend 应 rc=1（红线带电），实际 {rc}"
    for n in ZERO_PARTS:
        assert re.search(r"FAIL ZERO_AREA\s+%s" % n, out), f"未点名 {n}"
    return "原始 blend rc=1 且点名 3 件"


def t_clean_green():
    ensure_clean()
    # 每次用独立临时目录，别在共享 /tmp/gate_reg_* 上互相覆盖（并行会话会假红/读串）。
    with tempfile.TemporaryDirectory(prefix="gate_reg_") as td:
        base = os.path.join(td, "base.json")
        man_path = os.path.join(td, "manifest.json")
        rc, out = run_contract(CLEAN, "zero_area,transforms,material",
                               ("--baseline", base, "--json", man_path))
        assert rc == 0, f"清理后应 rc=0，实际 {rc}: {out[-500:]}"
        assert "OK" in out or "WARN" in out
        with open(man_path, encoding="utf-8") as f:
            man = json.load(f)
        assert man.get("shell_def") == "face", f"manifest 口径漂移: {man.get('shell_def')}"
        assert man.get("rc_class") == "ok", f"rc_class 异常: {man.get('rc_class')}"
    return "清理后 46 件 rc=0，manifest shell_def=face"


def t_crash_fail_closed():
    """脚本自身炸掉必须给非 0 且非 1 的码（97），绝不能被当成通过。"""
    src = open(os.path.join(ROOT, "_rigcheck/split/split_contract.py"), encoding="utf-8").read()
    probe = os.path.join(ROOT, "_rigcheck", f"_probe_crash_sc_{os.getpid()}.py")
    stub = "def main():\n    raise RuntimeError('probe crash')"
    open(probe, "w", encoding="utf-8").write(src.replace("def main():", stub, 1))
    try:
        ensure_clean()
        p = subprocess.run([BLENDER, "-b", CLEAN, "--python-exit-code", "1", "-P", probe, "--"],
                           capture_output=True, text=True, timeout=600)
        assert p.returncode == 97, f"崩溃应 rc=97，实际 {p.returncode}"
        assert "probe crash" in (p.stdout + p.stderr), "崩溃 traceback 丢了（缓冲未刷）"
    finally:
        if os.path.isfile(probe):
            os.remove(probe)
    return "崩溃 fail-closed rc=97，traceback 可见"


def t_flag_order():
    """--python-exit-code 在 -P 之后会被忽略；在之前才生效。"""
    import tempfile
    boom = os.path.join(tempfile.gettempdir(), "_boom_probe.py")
    open(boom, "w").write("raise RuntimeError('boom')\n")
    try:
        ensure_clean()
        bad = subprocess.run([BLENDER, "-b", CLEAN, "-P", boom, "--python-exit-code", "1"],
                             capture_output=True, text=True, timeout=300).returncode
        good = subprocess.run([BLENDER, "-b", CLEAN, "--python-exit-code", "1", "-P", boom],
                              capture_output=True, text=True, timeout=300).returncode
        assert bad == 0, f"-P 在前的写法应返回 0（证明该位置无效），实际 {bad}"
        assert good == 1, f"flag 在前应返回 1，实际 {good}"
    finally:
        os.remove(boom)
    return "flag 在 -P 后=0 / 在 -P 前=1"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blender", action="store_true", help="跑真机用例（约 2 分钟）")
    a = ap.parse_args()
    tests = [t_mount_point, t_all_callers_flag, t_blender_argv_single_source, t_fixture_source_hash, t_rc_classify, t_rc_resolve,
             t_shell_def_single_source] + ([t_raw_red, t_clean_green, t_crash_fail_closed,
                               t_canary_raise, t_flag_order] if a.blender else [])
    ok = 0
    skips = []
    for t in tests:
        try:
            print(f"PASS {t.__name__}: {t()}"); ok += 1
        except _Skip as e:
            print(f"SKIP {t.__name__}: {e}"); skips.append(t.__name__)
        except AssertionError as e:
            print(f"FAIL {t.__name__}: {e}")
    print(f"{ok}/{len(tests) - len(skips)} PASS"
          + (f"（{len(skips)} SKIP：{' '.join(skips)}）" if skips else ""))
    return 0 if ok == len(tests) - len(skips) else 1


if __name__ == "__main__":
    sys.exit(main())
