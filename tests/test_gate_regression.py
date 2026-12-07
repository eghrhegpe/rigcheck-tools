"""门禁双向回归：红线带电 + 绿线正常 + 挂载点不被误改 + 静默链不断。

fast 段（默认跑，秒级）：静态断言 bind_flow 的挂载点仍是「拆件出口 → 01_parts」。
blender 段（--blender）：真跑原始/清理后 blend，断言 rc 与点名。
"""
import os, re, subprocess, sys, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BLENDER = os.environ.get("BLENDER", "/home/user/opt/blender-5.2.5-linux-x64/blender")
RAW = os.path.join(ROOT, "rigcheck-dist/千恋万花-丛雨/私服/绑定工作区（tripo-p2.0）/congyu_tpose_p2_bind.blend")
WORK = os.path.join(ROOT, "rigcheck-dist/千恋万花-丛雨/私服/绑定工作区（tripo-p2.0）/.work")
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
           "-P", os.path.join(ROOT, "_rigcheck/split_contract.py"),
           "--", "--block", block, *extra]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout + p.stderr


def t_mount_point():
    src = open(os.path.join(ROOT, "_rigcheck/bind_flow.py"), encoding="utf-8").read()
    assert "01_parts_contract.json" in src, "manifest 落盘名被改"
    assert re.search(r'--block", "zero_area,transforms,material"', src), "critical 列表被改"
    assert "01_parts" in src, "挂载的 blend 不是清理后 01_parts"
    i_flag = src.find('"--python-exit-code"')
    i_p = src.find('"-P", script')
    assert i_flag != -1 and i_p != -1 and i_flag < i_p, "bind_flow 里 --python-exit-code 排到了 -P 之后"
    return "挂载点=01_parts，三项 critical 未被改，flag 顺序正确"


def t_all_callers_flag():
    """仓内每个真实 subprocess Blender 调用都必须带 --python-exit-code，且排在 -P/--python 之前。"""
    import pathlib
    bad, total = [], 0
    pat = re.compile(r"\[(?:BLENDER|blender|_find_blender\(\)|bpy\.app\.binary_path)[^\]]*\]", re.S)
    for f in pathlib.Path(ROOT, "_rigcheck").rglob("*.py"):
        txt = f.read_text(encoding="utf-8", errors="ignore")
        for m in pat.finditer(txt):
            lit = m.group(0)
            if "boom" in lit:      # t_flag_order 的反例写法，故意不带
                continue
            if not ('"-P"' in lit or '"--python"' in lit):
                continue
            total += 1
            i_flag = lit.find('"--python-exit-code"')
            i_py = min([i for i in (lit.find('"-P"'), lit.find('"--python"')) if i >= 0])
            if i_flag < 0:
                bad.append((str(f), "缺 flag", lit[:90]))
            elif i_flag > i_py:
                bad.append((str(f), "flag 在 -P 之后", lit[:90]))
    assert not bad, "未带/错位 --python-exit-code：\n" + "\n".join("%s %s %s" % b for b in bad)
    return f"{total} 个 Blender 调用点全部带 flag 且顺序正确"


def t_raw_red():
    assert os.path.isfile(RAW), f"缺样本 {RAW}"
    rc, out = run_contract(RAW, "zero_area,transforms,material")
    assert rc == 1, f"原始 blend 应 rc=1（红线带电），实际 {rc}"
    for n in ZERO_PARTS:
        assert re.search(r"FAIL ZERO_AREA\s+%s" % n, out), f"未点名 {n}"
    return "原始 blend rc=1 且点名 3 件"


def t_clean_green():
    ensure_clean()
    rc, out = run_contract(CLEAN, "zero_area,transforms,material",
                           ("--baseline", "/tmp/gate_reg_base.json"))
    assert rc == 0, f"清理后应 rc=0，实际 {rc}: {out[-500:]}"
    assert "OK" in out or "WARN" in out
    return "清理后 46 件 rc=0"


def t_crash_fail_closed():
    """脚本自身炸掉必须给非 0 且非 1 的码（97），绝不能被当成通过。"""
    src = open(os.path.join(ROOT, "_rigcheck/split_contract.py"), encoding="utf-8").read()
    probe = os.path.join(ROOT, "_rigcheck/_probe_crash_sc.py")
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
    tests = [t_mount_point, t_all_callers_flag] + ([t_raw_red, t_clean_green, t_crash_fail_closed,
                               t_flag_order] if a.blender else [])
    ok = 0
    for t in tests:
        try:
            print(f"PASS {t.__name__}: {t()}"); ok += 1
        except AssertionError as e:
            print(f"FAIL {t.__name__}: {e}")
    print(f"{ok}/{len(tests)} PASS")
    return 0 if ok == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())
