# -*- coding: utf-8 -*-
"""test_proc_io_run_capture.py — run_capture 的 UTF-8/替换字符/返回值/check 行为。"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from proc_io import run_capture, open_stdin_pipe  # noqa: E402


with open_stdin_pipe([sys.executable, "-c",
                      "import sys; sys.exit(0 if sys.stdin.buffer.read() == bytes(range(256)) else 1)"]) as child:
    child.stdin.write(bytes(range(256)))
assert child.returncode == 0


cp = run_capture([sys.executable, "-c",
                  "import sys; sys.stdout.write('裙摆\\n'); sys.stderr.write('err\\n'); sys.exit(3)"])
assert cp.returncode == 3, cp.returncode
assert cp.stdout == "裙摆\n", repr(cp.stdout)
assert cp.stderr == "err\n", repr(cp.stderr)

bad = run_capture([sys.executable, "-c",
                   "import sys; sys.stdout.buffer.write(b'ok\\xff\\n')"])
assert bad.returncode == 0, bad.returncode
assert bad.stdout == "ok\ufffd\n", repr(bad.stdout)

with tempfile.TemporaryDirectory() as td:
    cp_cwd = run_capture([sys.executable, "-c", "import os; print(os.getcwd())"], cwd=Path(td))
    assert os.path.realpath(cp_cwd.stdout.strip()) == os.path.realpath(td), cp_cwd.stdout

try:
    run_capture([sys.executable, "-c", "import sys; sys.exit(7)"], check=True)
    raise AssertionError("check=True should raise")
except subprocess.CalledProcessError as exc:
    assert exc.returncode == 7, exc.returncode

raw = run_capture([sys.executable, "-c",
                   "import sys; sys.stdout.buffer.write(b'\\xff\\x00ok')"], text=False)
assert raw.stdout == b"\xff\x00ok", raw.stdout

merged = run_capture([sys.executable, "-c",
                      "import sys; print('out'); sys.stderr.write('err')"],
                     stderr=subprocess.STDOUT)
assert "out" in merged.stdout and "err" in merged.stdout, merged.stdout
assert merged.stderr is None, merged.stderr

quiet = run_capture([sys.executable, "-c", "print('x')"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
assert quiet.stdout is None and quiet.stderr is None

# 带超时的 Popen 分支也必须像 subprocess.run 一样连接输入管道。
timed_binary = [sys.executable, "-c",
                "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read()[::-1])"]
timed_text = [sys.executable, "-c",
              "import sys; sys.stdout.write(sys.stdin.read()[::-1])"]
for timeout in (None, 5):
    for command, payload, as_text in ((timed_binary, b"\x00\xffabc", False),
                                       (timed_binary, b"", False),
                                       (timed_text, "裙摆", True),
                                       (timed_text, "", True)):
        echoed = run_capture(command, timeout=timeout, input=payload, text=as_text)
        assert echoed.returncode == 0 and echoed.stdout == payload[::-1], echoed
    try:
        run_capture(timed_binary, timeout=timeout, input=b"x", stdin=subprocess.DEVNULL, text=False)
        raise AssertionError("explicit stdin and input must conflict")
    except ValueError as exc:
        assert "stdin" in str(exc) and "input" in str(exc), exc

# inherit=True：继承当前 stdio（终端直出），等效旧 `subprocess.run(cmd)`，返回里没有捕获流
inh = run_capture([sys.executable, "-c", "import sys; sys.exit(5)"], inherit=True)
assert inh.returncode == 5 and inh.stdout is None and inh.stderr is None, inh
try:
    run_capture([sys.executable, "-c", "import sys; sys.exit(7)"], inherit=True, check=True)
    raise AssertionError("inherit+check=True should raise")
except subprocess.CalledProcessError as exc:
    assert exc.returncode == 7, exc.returncode
try:
    run_capture([sys.executable, "-c", "pass"], inherit=True, stdout=subprocess.DEVNULL)
    raise AssertionError("inherit + stdout redirect should raise ValueError")
except ValueError:
    pass

# 超时必须杀掉整个进程组：孙进程（Blender/node 之类再 fork 的）不许变成孤儿继续占 CPU/端口。
if os.name == "posix":
    with tempfile.TemporaryDirectory() as td:
        pidfile = Path(td) / "grandchild.pid"
        child_code = (
            "import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
            "time.sleep(60)\n"
        )
        timed_out = False
        try:
            run_capture([sys.executable, "-c", child_code], timeout=1.5)
        except subprocess.TimeoutExpired:
            timed_out = True
        assert timed_out, "超时应当抛 TimeoutExpired"

        def _alive(pid):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return False
            except PermissionError:
                return True
            stat = Path(f"/proc/{pid}/status")
            if stat.is_file() and "\nState:\tZ" in stat.read_text(errors="replace"):
                return False
            return True

        deadline = time.monotonic() + 2.0
        while not pidfile.is_file() and time.monotonic() < deadline:
            time.sleep(0.02)
        gpid = int(pidfile.read_text().strip())
        deadline = time.monotonic() + 3.0
        while _alive(gpid) and time.monotonic() < deadline:
            time.sleep(0.05)
        killed = not _alive(gpid)
        if not killed:
            try:
                os.kill(gpid, 9)
            except OSError as exc:
                print(f"清理孙进程 {gpid} 失败：{exc}", file=sys.stderr)
        assert killed, f"孙进程 {gpid} 超时后仍存活（孤儿泄漏）"

print("run_capture 全过")


# AST 守卫：run_capture 是活跃脚本起子进程的唯一入口——
# ① 不得直调 subprocess.run / call / check_call / check_output（已导入 run_capture 也要走它）；
# ② Popen 只留给两处「长驻/流式」登记豁免（读 git blob 流、起浏览器/服务器进程），
#    新加 Popen 必须先进豁免表并在注释里写明为什么不走 run_capture。
# 唯一豁免文件：rigcheck_cli/__init__.py 是可安装引导入口，不能 import 源码树里的 proc_io。
import ast

ROOT_DIR = ROOT
SUBPROCESS_IMPL = {"proc_io.py"}                      # 原语本尊：只有这里能调 subprocess.run
SUBPROCESS_EXEMPT = {"rigcheck_cli/__init__.py"}      # 安装引导：只依赖标准库
# 长驻浏览器/服务随实现从 tools/viewer 迁到 core，转发层不得新增进程。
POPEN_EXEMPT = {"tools/gate/assets_purity_gate.py", "core/cdp_harness.py"}
FORBIDDEN_CALLS = {"run", "call", "check_call", "check_output"}
bad = []
for fp in ROOT_DIR.rglob("*.py"):
    rel = fp.relative_to(ROOT_DIR).as_posix()
    if (rel.startswith(("tests/", "reports/", "archive/", "_archive/")) or "/tests/" in rel
            or "/reports/" in rel or "/archive/" in rel or "/_archive/" in rel or "egg-info" in rel
            or rel.startswith(".") or rel in SUBPROCESS_IMPL or rel in SUBPROCESS_EXEMPT):
        continue
    try:
        src = fp.read_text(encoding="utf-8")
        tree = ast.parse(src)
    except Exception:
        continue
    aliases = {"subprocess"}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "subprocess" and a.asname:
                    aliases.add(a.asname)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name) and n.func.value.id in aliases):
            continue
        if n.func.attr in FORBIDDEN_CALLS:
            bad.append(f"{rel}:{n.lineno} subprocess.{n.func.attr}")
        elif n.func.attr == "Popen" and rel not in POPEN_EXEMPT:
            bad.append(f"{rel}:{n.lineno} subprocess.Popen（不在豁免表）")
assert not bad, "子进程调用没走 run_capture: " + ", ".join(bad)
print("subprocess 唯一入口 AST 守卫通过")
