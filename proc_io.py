# AI生成
"""proc_io.py — 进程 / 文件 IO 的最底层原语（**零内部依赖**，只用标准库）。

为什么从 `rigcheck_util.py` 拆出来（2026-12-12）：
`rigcheck_util` 单模块扇入 **408**、被 import 93 个符号，但其中 **352 个使用方只要 1–2 个**，
且集中在四个通用原语上——`ensure_utf8_stdio`(156)、`write_json`(127)、`parse_kv_argv`(90)、
`read_json`(65)。把它们留在「什么都装」的 rigcheck_util 里，等于让每个只想写个 json 的脚本
都拉起一个会 `import slots` 的大模块。

这里只放**不依赖任何 `_rigcheck` 内部模块**的原语（stdlib + 可选 numpy 都不用）：
  · 编码兜底：ensure_utf8_stdio
  · 参数切分：parse_kv_argv / argv_after_ddash / cliop
  · 读数读写：read_json / write_json（原子写 + fsync）
  · 目录 fsync：_fsync_dir

依赖方向（单向，禁止反向）：`proc_io` ← `rigcheck_util` ← 其余脚本。
`rigcheck_util` 仍 re-export 这些名字，老调用点 `from rigcheck_util import write_json` 不改。
"""
from __future__ import annotations

import contextlib
import os
import sys
import time

_UNSET = object()


def ensure_utf8_stdio() -> None:
    """把 stdout/stderr 切到 UTF-8（errors="replace"），防「GBK 控制台 + 管道重定向」下崩溃。

    2026-11-30 分发测试实测：`python -I glb_uv_peek.py x.glb | tail` 在默认 GBK 编码下抛
    `UnicodeEncodeError: 'gbk' codec can't encode character '\\u2713'`——脚本 print 的 ✓/✅/→
    等字符不在 GBK 字符集里。本机因为设了 PYTHONUTF8=1/PYTHONIOENCODING=utf-8 才没暴露，
    换台没设的机器 / 被 `-I` 隔离 / CI 重定向日志时就会栽。公开分发前必须自己兜底，别依赖环境变量。

    - 真实控制台：Windows 走 WriteConsoleW，encoding 无关，reconfigure 多为空操作；
    - 重定向/管道：切成 UTF-8，下游拿到的也是合法 UTF-8；
    - 已是 UTF-8 或流不支持（已分离 / StringIO）：空操作。幂等，可重复调用。
    """
    import sys
    for name in ("stdout", "stderr"):
        s = getattr(sys, name, None)
        rc = getattr(s, "reconfigure", None)
        if rc is None:
            continue
        try:
            rc(encoding="utf-8", errors="replace")
        except (ValueError, OSError, RuntimeError):
            # 某些流不可重配（已分离 / StringIO / 自定义流）：保持原编码即可。
            # 三个具体类型而不是宽 except——换编码只可能抛这三种，别顺手吞掉真错误。
            continue


def parse_kv_argv(argv=None) -> dict:
    """解析 Blender 侧命令行：`blender -b x.blend --python x.py -- k v k v --flag`。

    返回 dict，纯开关记 "1"。下一个 token 以 `--` 开头才算开关，
    所以 `--deg -45` 里的 `-45` 仍当值（原 13 行变体按单个 `-` 判断，会把负数吃掉）。
    2026-11-29 锐评 R9-F2：此前 _rigcheck 有 18 处手写实现、3 个变体，收敛到这里。
    """
    import sys as _sys

    a = list(_sys.argv if argv is None else argv)
    args = a[a.index("--") + 1:] if "--" in a else []
    kv = {}
    i = 0
    while i < len(args):
        tok = args[i]
        if not tok.startswith("-"):
            i += 1
            continue
        key = tok.lstrip("-")
        if i + 1 < len(args) and not args[i + 1].startswith("--"):
            kv[key] = args[i + 1]
            i += 2
        else:
            kv[key] = "1"
            i += 1
    return kv


def argv_after_ddash(argv=None) -> list:
    """`blender -b ... --python x.py --` 之后的原始参数（喂 argparse 的那半截）。

    要 key/value dict 就用 parse_kv_argv——两者是同一段切分的两种消费方式。
    2026-12-01：此前 8 份脚本各抄一行同样的切分。
    """
    import sys as _sys

    a = list(_sys.argv if argv is None else argv)
    return a[a.index("--") + 1:] if "--" in a else []


def parse_group_pack_args(argv=None, *, prog="uv_pack_groups", modes=("pack",)):
    """Blender 组 OBJ 打包脚本共用的 argparse 入口（`--dir/--outdir/--margin/--mode/--rotate`）。

    统一用于 `uv_pack_groups.py` 与 `uv_weld_pack.py`：接受 Blender `--` 之后或普通 argv；
    缺必填/未知参数由 argparse 以退出码 2 报错，`--rotate 0|false|False` 为 False，其余为 True。
    返回 argparse.Namespace（属性访问；旧手写 dict 的键顺序/拼写保持一致）。
    """
    import argparse

    def _bool_arg(value):
        return value not in ("0", "false", "False")

    ap = argparse.ArgumentParser(prog=prog)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--margin", type=float, default=0.002)
    ap.add_argument("--mode", choices=tuple(modes), default="pack")
    ap.add_argument("--rotate", type=_bool_arg, default=True)
    if argv is None:
        args = argv_after_ddash()
    elif "--" in argv:
        args = argv_after_ddash(argv)
    elif argv and not str(argv[0]).startswith("-"):
        args = []  # Blender 原始 argv 但未带 `--`：沿用旧脚本“无参数”口径
    else:
        args = list(argv)  # 已归一化的普通参数列表
    return ap.parse_args(args)


def open_stdin_pipe(argv):
    """Start a streaming binary writer. Use as a context manager to close stdin and wait."""
    import subprocess
    return subprocess.Popen(argv, stdin=subprocess.PIPE)


def run_capture(argv, *, timeout=None, cwd=None, env=None, check=False, input=None,
                shell=False, encoding="utf-8", errors="replace", text=True,
                stdout=None, stderr=None, inherit=False, **kwargs):
    """子进程捕获唯一写法：默认 UTF-8 + errors=replace + 双管道；也支持字节流、重定向与继承。

    返回 subprocess.CompletedProcess；默认编码口径与 `ensure_utf8_stdio` / `read_json` 一致，
    避免子进程输出非 UTF-8 字节时在解码处把判词流程打断。
    - `text=False`：保留 bytes 输出（git -z / cat-file 等二进制/路径协议），不传 encoding；
    - `stdout` / `stderr`：传 `subprocess.DEVNULL` / `subprocess.STDOUT` / `subprocess.PIPE`
      时只管道另一侧（如合并 stderr 到 stdout 或静默输出）；两侧都 None 时等价旧
      `capture_output=True` 行为。
    - `inherit=True`：不捕获，子进程直接继承当前 stdout/stderr（终端进度/交互式工具），
      返回的 CompletedProcess 里 stdout/stderr 都是 None；等价旧 `subprocess.run(cmd)`。
      与 `stdout`/`stderr` 重定向互斥（传了就是 ValueError，别静默丢掉一边）。
    """
    import subprocess
    if cwd is not None:
        cwd = os.fspath(cwd)
    if inherit:
        if stdout is not None or stderr is not None:
            raise ValueError("run_capture: inherit=True 与 stdout/stderr 重定向互斥")
        opts = dict(timeout=timeout, cwd=cwd, env=env, check=check, input=input,
                    shell=shell, stdout=None, stderr=None)
        return subprocess.run(argv, **opts, **kwargs)
    opts = dict(timeout=timeout, cwd=cwd, env=env, check=check, input=input, shell=shell)
    if stdout is None and stderr is None:
        opts["capture_output"] = True
    else:
        opts["stdout"] = subprocess.PIPE if stdout is None else stdout
        opts["stderr"] = subprocess.PIPE if stderr is None else stderr
    if text:
        opts.update(text=True, encoding=encoding, errors=errors)
    else:
        opts.update(text=False)
    if timeout is None:
        return subprocess.run(argv, **opts, **kwargs)
    # 带超时：独立进程组 + 超时杀整组。subprocess.run 超时只 kill 直接子进程，
    # 像 Blender / node / git 这类会再 fork 的孙进程会变成孤儿继续占 CPU/端口直到
    # runner 回收（2026-12-21 实测：Python 3.12 的 run 不会挂死，但孙进程确定存活）。
    import signal
    input_data = opts.pop("input", None)
    if input_data is not None:
        if kwargs.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used.")
        kwargs["stdin"] = subprocess.PIPE
    check = opts.pop("check", False)
    opts.pop("timeout", None)
    if opts.pop("capture_output", False):
        opts["stdout"] = subprocess.PIPE
        opts["stderr"] = subprocess.PIPE
    if os.name == "posix":
        opts.setdefault("start_new_session", True)
    proc = subprocess.Popen(argv, **opts, **kwargs)
    try:
        out, err = proc.communicate(input=input_data, timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                # 进程组已消失（子进程先退）或无权限：退回只杀直接子进程。
                # poll() 与 kill() 之间子进程仍可能被收尸，OS 会抛 ProcessLookupError。
                if proc.poll() is None:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
        else:
            proc.kill()
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out, err = None, None
        raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr=err)
    rc = proc.returncode
    if check and rc:
        raise subprocess.CalledProcessError(rc, argv, output=out, stderr=err)
    return subprocess.CompletedProcess(argv, rc, out, err)


def exit_cli(fn, *args, **kwargs):
    """CLI 入口包装：把「跑不完」变成一句提示 + rc=2，永不把崩溃装成判词。

    2026-12-12 fuzz 两轴实测（167 个非 bpy CLI）：
      轴 1 路径不存在 `@@@`：22 个（13.1%）打一整屏栈，rc 常是 1；
      轴 2 目录当文件 / 空文件：2 / 14 个同样打栈，rc=1。
    `rc=1` 在本仓语义是「有违规」——**崩溃冒充判词**比打栈更危险：闸门看起来跑过。

    所以本函数只保证一条不变量：fn 只要没正常返回，退出码就是 2（拒判）。
    消息一行，栈默认不打（`RK_TRACE=1` 才打全栈，给人排错用）。
    用法：`sys.exit(exit_cli(main))` / `sys.exit(exit_cli(main, sys.argv[1:]))`。
    """
    import os
    import sys
    import traceback

    def _refuse(msg):
        print(f"× {msg}", file=sys.stderr)
        print("  （这是「拒判 rc=2」，不是「有违规 rc=1」。要全栈：RK_TRACE=1）", file=sys.stderr)
        if os.environ.get("RK_TRACE"):
            traceback.print_exc()
        return 2

    try:
        rc = fn(*args, **kwargs)
        return 0 if rc is None else rc
    except FileNotFoundError as e:
        return _refuse(f"输入不存在：{e.filename or e}")
    except IsADirectoryError as e:
        return _refuse(f"需要文件，给的是目录：{e.filename or e}")
    except NotADirectoryError as e:
        return _refuse(f"需要目录，给的是文件：{e.filename or e}")
    except PermissionError as e:
        return _refuse(f"无权限读：{e.filename or e}")
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001  崩溃一律拒判，绝不退成 1
        if isinstance(e, KeyboardInterrupt):
            raise
        return _refuse(f"跑不完（{type(e).__name__}）：{e}")


def cliop(argv, name, default=None, eq=True):
    """`--name=v` / `name=v` / `--name v` 取值（2026-12-12 收编）。

    起因：15 个 skirt/cloth 脚本的 `arg(name, default)` 一律 `return _cliop(argv, ...)`，
    而 `_cliop` **全仓无定义**——只要走到 `arg()` 就 NameError（Blender 专跑，pytest 看不见）。
    这里补一个唯一实现：先找 `--name=v` / `name=v`（eq=True），再找 `--name v`；都没有给 default。
    返回值：命中返回字符串，未命中原样返回 default（调用方自己 float()/split()）。
    """
    if argv is None:
        return default
    keys = (f"--{name}", name) if not str(name).startswith("-") else (name,)
    if eq:
        for tok in argv:
            for k in keys:
                if tok.startswith(k + "="):
                    return tok.split("=", 1)[1]
    for i, tok in enumerate(argv[:-1]):
        if tok in keys:
            nxt = argv[i + 1]
            if not nxt.startswith("--"):
                return nxt
    return default


def read_json(path, default=_UNSET, *, errors="strict", **kwargs):
    """读数读回唯一写法（2026-12-12）：显式 UTF-8 + 上下文管理器，取代 `json.load(open(p))`。

    `json.load(open(p))` 两个毛病：①文件句柄靠 GC 回收，CPython 之外不保证；②open 用 locale
    默认编码，换台机器（非 UTF-8 locale）读中文读数就炸。坏 JSON 照旧抛 JSONDecodeError——
    半截读数应该炸，不该静默返回 default（要容错就显式传 default）。
    `errors` 透传解码容错口径（默认 strict），其余 kwargs 透传 `json.load`（如 object_pairs_hook）。
    """
    import json
    try:
        with open(path, "r", encoding="utf-8", errors=errors) as f:
            return json.load(f, **kwargs)
    except FileNotFoundError:
        if default is _UNSET:
            raise
        return default


def read_jsonl(path, *, skip_blank=True, skip_comments=False, skip_bad=False):
    """逐行 JSONL 读数唯一写法：显式 UTF-8 + with，取代散落的 `[json.loads(l) for l in open(...)]`。

    默认忽略空行；坏行默认照抛，`skip_bad=True` 才跳过（台账/汇总的可容错口径显式写出来）。
    """
    import json
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if skip_blank and not s:
                continue
            if skip_comments and s.startswith("#"):
                continue
            try:
                rows.append(json.loads(s))
            except ValueError:
                if not skip_bad:
                    raise
    return rows


def jsonl_line(obj, *, ensure_ascii=False, **kwargs):
    """单条 JSONL 行（含尾换行）的唯一写法；流式写保留句柄时用这个，别再手拼 + "\\n"。"""
    import json
    return json.dumps(obj, ensure_ascii=ensure_ascii, **kwargs) + "\n"


def write_jsonl(path, rows, *, atomic=True, ensure_ascii=False, **kwargs):
    """整表写 JSONL 的唯一写法：UTF-8 + 每条一行 + 尾换行；默认原子落盘（读侧不读半截）。

    行内容默认 `ensure_ascii=False`（与既有台账/读数一致），其余 kwargs 透传 json.dumps。
    """
    text = "".join(jsonl_line(r, ensure_ascii=ensure_ascii, **kwargs) for r in rows)
    if atomic:
        return atomic_write_text(path, text, newline="")
    target = os.fspath(path)
    directory = os.path.dirname(target)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="") as stream:
        stream.write(text)
    return target


def append_jsonl(path, obj, *, ensure_ascii=False, mkdir=True, **kwargs):
    """追加一条 JSONL 的唯一写法：UTF-8 + 默认建父目录；打开-写入-关闭，每行即落盘。

    与旧写法 `open(..., "a")/write(dumps+"\\n")` 语义一致（逐行追加、不截断），
    适合日志/台账；批量连续写可用 `jsonl_line` 保留一个句柄并自行 flush。
    """
    target = os.fspath(path)
    if mkdir:
        directory = os.path.dirname(target)
        if directory:
            os.makedirs(directory, exist_ok=True)
    with open(target, "a", encoding="utf-8", newline="") as stream:
        stream.write(jsonl_line(obj, ensure_ascii=ensure_ascii, **kwargs))


def canonical_json(obj, *, ensure_ascii=False, sort_keys=True, compact=True):
    """规范 JSON 串唯一写法：键排序 + 固定分隔符，身份/指纹类哈希都从这里取字节。

    compact=True 用 `(",", ":")`；False 用 json 默认 `(", ", ": ")`（老口径逐字节兼容）。
    """
    import json
    separators = (",", ":") if compact else (", ", ": ")
    return json.dumps(obj, ensure_ascii=ensure_ascii, sort_keys=sort_keys, separators=separators)


def json_sha256(obj, *, n=None, ensure_ascii=False, sort_keys=True, compact=True):
    """对象指纹唯一写法：canonical_json → UTF-8 → sha256 hex；`n` 给定时截前 n 位。"""
    from paths_hash import text_digest
    return text_digest(canonical_json(obj, ensure_ascii=ensure_ascii,
                                      sort_keys=sort_keys, compact=compact), short=n)


def json_sha16(obj, *, ensure_ascii=False, sort_keys=True, compact=True):
    """紧凑规范指纹 16 位（skirt/实验身份类的默认口径）。"""
    return json_sha256(obj, n=16, ensure_ascii=ensure_ascii,
                       sort_keys=sort_keys, compact=compact)


def _fsync_dir(path_dir: str) -> None:
    """尽力把「目录项变更」刷下去（POSIX 才有；Windows 无此概念，直接跳过）。

    `os.replace` 保证的是**命名原子性**（读者要么看到旧件、要么看到新件），
    不保证内容已经落盘。掉电后是否还在，取决于「文件 fsync + 目录 fsync」两步。
    """
    if not path_dir or os.name != "posix":
        return
    try:
        fd = os.open(path_dir, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_json(path, obj, atomic: bool = True, indent: int = 0, allow_nan: bool = False, newline: bool = False, sort_keys: bool = False, default=None, ensure_ascii: bool = False) -> str:
    """读数落盘唯一写法：UTF-8 + 紧凑分隔符（docs/183：读数体积直接进工具仓 pack）。

    默认先写 `.tmp` 再 `os.replace`——viewer 的并发读侧不会读到半截 json（R13-F1 惯例）。
    2026-12-11：补 flush + fsync(文件) + 目录 fsync（尽力），并把「原子 ≠ 持久」写进 docstring
    ——此前只保证「读者看不到半截」，掉电后内容是否落盘没人管（census §十七）。
    `indent>0` 出人读版（9 份脚本原来各写一遍 `json.dumps(..., indent=1)` + mkdir + print）；
    `newline=True` 保留旧实现 `json.dumps(...) + "\n"` 的尾换行；
    `sort_keys` / `default` / `ensure_ascii` 透传给 json.dump（基线冻结、含不可序列化值的普查件与旧默认转义输出共用）。
    """
    import json
    with _text_output(path, atomic=atomic) as stream:
        if indent:
            json.dump(obj, stream, ensure_ascii=ensure_ascii, indent=indent, allow_nan=allow_nan,
                      sort_keys=sort_keys, default=default)
        else:
            json.dump(obj, stream, ensure_ascii=ensure_ascii, separators=(",", ":"), allow_nan=allow_nan,
                      sort_keys=sort_keys, default=default)
        if newline:
            stream.write("\n")
    return os.fspath(path)


@contextlib.contextmanager
def _binary_output(path, *, atomic):
    """Stream bytes to the destination or replace it only after a successful write."""
    with _atomic_output(path, atomic=atomic, binary=True) as stream:
        yield stream


@contextlib.contextmanager
def _text_output(path, *, atomic, newline=None):
    """Stream UTF-8 to the destination or replace it only after a successful write."""
    with _atomic_output(path, atomic=atomic, binary=False, newline=newline) as stream:
        yield stream


@contextlib.contextmanager
def _open_target(tmp, *, binary, newline=None):
    if binary:
        with open(tmp, "wb") as stream:
            yield stream
    else:
        with open(tmp, "w", encoding="utf-8", newline=newline) as stream:
            yield stream


@contextlib.contextmanager
def _atomic_output(path, *, atomic, binary, newline=None):
    import uuid
    target = os.fspath(path)
    directory = os.path.dirname(target)
    if directory:
        os.makedirs(directory, exist_ok=True)
    # Threads share the PID, so concurrent writers also need a unique suffix.
    tmp = f"{target}.tmp.{os.getpid()}.{uuid.uuid4().hex}" if atomic else target
    try:
        with _open_target(tmp, binary=binary, newline=newline) as stream:
            yield stream
            stream.flush()
            with contextlib.suppress(OSError):  # best effort on unsupported filesystems
                os.fsync(stream.fileno())
        if atomic:
            os.replace(tmp, target)
            _fsync_dir(directory)
    finally:
        if atomic and os.path.exists(tmp):
            with contextlib.suppress(OSError):  # preserve the original write exception
                os.unlink(tmp)


# ── 跨进程锁 / 原子文本写（R43-F3：共享状态件「读-改-写」防多会话丢更新）────────────
def _lock_acquire(fh) -> bool:
    """对已打开的锁文件 fh 加**非阻塞**排他锁；成功 True，被别人占用 False。"""
    fh.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _lock_release(fh) -> None:
    fh.seek(0)
    with contextlib.suppress(OSError):  # the caller closes the descriptor next
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def file_lock(target, timeout: float = 10.0, poll: float = 0.05):
    """跨进程排他锁（建议锁，旁路文件 `<target>.lock`）。

    用途：共享状态件的「读-改-写」事务（锐评 ledger、asset.json），防 AGENTS 明确警告的
    「同工作区多会话并行」互相丢更新（最后写者覆盖）。**只保护走本锁的写者**——绕过它直接
    write_text 的代码不在保护内，所以共享件写路径要「本锁 + 原子写」一起用。
    Windows 用 msvcrt.locking（按字节区间加锁，故锁文件先写满 1 字节），POSIX 用 fcntl.flock。
    拿不到锁按 poll 重试，超 timeout 秒抛 TimeoutError（不无限挂）。
    """
    target = os.fspath(target)
    lock_path = target + ".lock"
    d = os.path.dirname(lock_path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(lock_path, "a+b") as fh:
        if os.name == "nt":
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:           # 锁区域需有 1 字节可锁
                fh.write(b"\0"); fh.flush()
        deadline = time.monotonic() + timeout
        while not _lock_acquire(fh):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"拿不到文件锁：{lock_path}（{timeout}s 超时）")
            time.sleep(poll)
        try:
            yield fh
        finally:
            _lock_release(fh)


def atomic_write_text(path, text: str, newline: str | None = None) -> str:
    """原子写文本：唯一临时名 → flush+fsync → os.replace（并发读侧永远读不到半截件）。

    newline 传 None 用默认翻译；传 "" 则不做行尾翻译（manifest 的 CRLF 保真靠这个）。
    与 write_json 同款「唯一临时名 + replace」纪律（R38-F1 并发写同一路径抢临时文件）。

    边界（2026-12-11 census §十七 校准）：这里给的是**命名原子性**，
      ① 并发读者看不到半截件 —— 有；
      ② 进程被杀后不留半截目标件 —— 有（临时件在 finally 里清）；
      ③ **掉电后仍在新内容** —— 靠 flush + fsync(文件) 争取，目录项再 fsync 一次尽力而为
         （`_fsync_dir`，Windows 无此概念）。② 与 ③ 不是一回事，别把「原子写」当「持久化」。
    """
    with _text_output(path, atomic=True, newline=newline) as stream:
        stream.write(text)
    return os.fspath(path)


def atomic_write_bytes(path, data: bytes) -> str:
    """原子写二进制：唯一临时名 → flush+fsync → os.replace（与 atomic_write_text 同纪律）。"""
    with _binary_output(path, atomic=True) as stream:
        stream.write(data)
    return os.fspath(path)


def atomic_write_path(path, writer, *, prefix=".atomic_", suffix=".tmp", replace=True) -> str:
    """原子发布只接受路径的写入器；writer 返回前须关闭临时件。

    临时件与目标同目录，写入成功才替换目标；失败保留原目标和异常。
    replace=False 以同目录硬链接原子创建，目标存在或文件系统不支持时失败，不回退覆盖。
    只保证命名原子性，不承诺掉电持久化。调用方可指定格式后缀。
    """
    from tempfile import mkstemp

    target = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(target))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = mkstemp(prefix=prefix, suffix=suffix, dir=directory)
    try:
        os.close(fd)
        writer(tmp)
        if replace:
            os.replace(tmp, target)
        else:
            os.link(tmp, target)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    return target


def _host_python() -> str:
    """本机 CPython 解释器路径。`sys.executable` 在嵌入式宿主里可能是空串。

    Blender 的 `--python` 宿主里 `sys.executable` 指向 blender 本体，直接
    `[sys.executable, "x.py"]` 起出来的是 blender 而不是 python——这类跨宿主调用
    一律走 `blender_path.blender_argv`；`py_argv` 只用于「确定在 CPython 里」的场合。
    """
    exe = sys.executable
    if exe and os.path.isfile(exe):
        return exe
    import shutil
    return shutil.which("python3") or shutil.which("python") or "python3"


def py_argv(*args, exe=None) -> list:
    """本机 CPython 子进程 argv 的唯一写法：`[解释器, *map(str, args)]`。

    `exe=` 用于「当前进程是 Blender、但子进程必须是 CPython」的场合
    （bpy 宿主里 `sys.executable` 指向 blender 本体，不能拿来起 python 脚本）。

    为什么不是 `[sys.executable, …]` 手拼：
      * `sys.executable` 可能是空串（嵌入式/冻结宿主）→ 起出来是 `FileNotFoundError: ""`，
        报错点离真正原因很远；
      * 参数里混 `Path` / `int` 很常见，`subprocess` 只认 `str`，漏一个就是 TypeError；
      * 冻结以后想统一换成别的解释器/加 `-X utf8`，只有这里一处要改。
    """
    return [str(exe) if exe else _host_python(), *[str(a) for a in args]]


def python_for_module(module: str) -> str:
    """找能加载指定依赖的外部 CPython，不把嵌入宿主的 Blender 当解释器。"""
    import shutil
    import subprocess

    override = os.environ.get("RIGCHECK_PY")
    current = sys.executable
    names = [override] if override else [
        current if current and os.path.basename(current).lower().startswith("python") else None,
        "python3.12", "python3", "python",
    ]
    tried = {}
    for name in filter(None, names):
        exe = shutil.which(name)
        if not exe:
            tried[name] = "not found"
            continue
        if exe in tried:
            continue
        try:
            check = run_capture(py_argv("-c", "import importlib,sys; importlib.import_module(sys.argv[1])",
                                       module, exe=exe), timeout=5)
        except (OSError, subprocess.TimeoutExpired) as exc:
            tried[exe] = str(exc)
            continue
        if check.returncode == 0:
            return exe
        detail = (check.stderr or check.stdout).strip().splitlines()
        tried[exe] = detail[-1] if detail else f"rc={check.returncode}"
    why = "; ".join(f"{exe}: {msg}" for exe, msg in tried.items())
    raise RuntimeError(f"Python with {module} unavailable ({why}); check RIGCHECK_PY")


def git_argv(repo, *args, quote_path=False):
    """git 子进程 argv 的唯一写法（纯 Python）：`git [-c core.quotepath=false] [-C repo] …`。

    `repo=None` 表示用当前目录（CI 里 cwd 就是仓根，无需 -C）。
    `quote_path=True` 关掉非 ASCII 路径的八进制引号化——**读文件名时必须开**：
    不带 `-z` 时 `中.json` 会被写成 `"\344\270\255.json"`，后缀变成 `.json"`，
    曾造成 490 条「未分类」假象（2026-12-01）。读文件名的调用请同时加 `-z`。
    """
    cmd = ["git"]
    if quote_path:
        cmd += ["-c", "core.quotepath=false"]
    if repo is not None:
        cmd += ["-C", os.fspath(repo)]
    cmd += [str(a) for a in args]
    return cmd


def git_run(repo, *args, text=True, timeout=None, check=False, env=None, quote_path=False, **kwargs):
    """git 子进程的唯一执行入口（argv 由 git_argv 构造，捕获口径同 run_capture）。"""
    return run_capture(git_argv(repo, *args, quote_path=quote_path),
                       timeout=timeout, check=check, env=env, text=text, **kwargs)


@contextlib.contextmanager
def git_stdout(repo, *args):
    """Yield a binary Git stdout stream. Drain to EOF; nonzero exit is an error."""
    import subprocess

    argv = git_argv(repo, *args)
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            yield proc.stdout
        except BaseException:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            raise
        rc = proc.wait()
        if rc:
            raise subprocess.CalledProcessError(rc, argv)


def git_text(repo, *args, default=None, strip=True, timeout=None, env=None, quote_path=False):
    """rc==0 时的 stdout（默认 strip）；rc≠0 / 起不来 / 超时 → default。

    `default` 是调用方显式选的口径：给 `""` 表示「读不到当空」，给 None 表示「读不到要能分辨」。
    """
    import subprocess as _sp
    try:
        cp = git_run(repo, *args, timeout=timeout, env=env, quote_path=quote_path)
    except (OSError, _sp.SubprocessError):
        return default
    if cp.returncode != 0:
        return default
    out = cp.stdout or ""
    return out.strip() if strip else out


def git_bytes(repo, *args, timeout=None, env=None, default=None, quote_path=False):
    """同 git_text 但返回原始 bytes（`-z` 路径协议 / blob 内容不可先 decode）。"""
    import subprocess as _sp
    try:
        cp = git_run(repo, *args, timeout=timeout, env=env, quote_path=quote_path, text=False)
    except (OSError, _sp.SubprocessError):
        return default
    return cp.stdout if cp.returncode == 0 else default


def git_status(repo, *args, timeout=None, env=None):
    """→ (rc, stdout.strip())；进程起不来时 rc=-1，调用方据此分「git 说不行」与「git 没跑成」。"""
    import subprocess as _sp
    try:
        cp = git_run(repo, *args, timeout=timeout, env=env)
    except (OSError, _sp.SubprocessError):
        return -1, ""
    return cp.returncode, (cp.stdout or "").strip()


def git_text_raw(repo, *args, timeout=30):
    """原文读数（**不 strip**、开 core.quotepath=false）；失败/超时给空串。

    与 `git_text` 的分工：`git_text` 让调用方显式选 `default=`/`strip=`；
    这里把「raw 文本」这一种口径钉成一个名字——按 `\0` 切路径、按行切 diff 的调用方
    直接用，不必每次都默念「记得 strip=False + quote_path=True」。
    历史名 `git_out` 已并入此名（2026-12-18，12 处调用方同时改）。
    读文件名仍须调用方自带 `-z`：不带 `-z` 时非 ASCII 名会被引号化成
    "\344\270\255.json"，后缀变成 `.json"`，曾造成 490 条「未分类」假象。
    """
    return git_text(repo, *args, default="", strip=False, timeout=timeout, quote_path=True)


def record_cli_call(kind, name, invoke):
    """Optionally append a local invocation outcome without recording arguments."""
    destination = os.environ.get("RIGCHECK_USAGE_LOG")
    if not destination:
        return invoke()
    import json
    from datetime import datetime, timezone

    started = datetime.now(timezone.utc).isoformat()
    begin = time.monotonic()
    status = "exception"
    exit_code = None
    try:
        result = invoke()
        status = "returned"
        exit_code = result if isinstance(result, int) else 0 if result is None else None
        return result
    except SystemExit as exc:
        status = "exited"
        exit_code = exc.code if isinstance(exc.code, int) else 0 if exc.code is None else 1
        raise
    finally:
        event = dict(version=1, started=started, kind=kind, name=name,
                     status=status, exit_code=exit_code,
                     duration_ms=round((time.monotonic() - begin) * 1000))
        with contextlib.suppress(OSError, ValueError):
            payload = (json.dumps(event, separators=(",", ":")) + "\n").encode("utf-8")
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, payload)
            finally:
                os.close(fd)


def probe_payload(detector_id: str, revision, results: list) -> dict:
    """单条结果直接平铺，多条结果包一层 detector_id/revision/results。"""
    if len(results) == 1:
        return results[0]
    return {"detector_id": detector_id, "revision": revision, "results": results}


def write_probe_results(out_path, detector_id: str, revision, results: list) -> str:
    """探针 `--json` 报告统一写盘出口（indent=1，原子落盘）。"""
    return write_json(out_path, probe_payload(detector_id, revision, results), indent=1)


def read_json_dict(path) -> dict:
    """容忍缺失/坏 JSON/非对象：统一返回 dict（文档 lint 基线等读数的唯一入口）。"""
    import json
    try:
        with open(path, "r", encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
