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

import os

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


def read_json(path, default=_UNSET):
    """读数读回唯一写法（2026-12-12）：显式 UTF-8 + 上下文管理器，取代 `json.load(open(p))`。

    `json.load(open(p))` 两个毛病：①文件句柄靠 GC 回收，CPython 之外不保证；②open 用 locale
    默认编码，换台机器（非 UTF-8 locale）读中文读数就炸。坏 JSON 照旧抛 JSONDecodeError——
    半截读数应该炸，不该静默返回 default（要容错就显式传 default）。
    """
    import json
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        if default is _UNSET:
            raise
        return default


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


def write_json(path, obj, atomic: bool = True, indent: int = 0, allow_nan: bool = False) -> str:
    """读数落盘唯一写法：UTF-8 + 紧凑分隔符（docs/183：读数体积直接进工具仓 pack）。

    默认先写 `.tmp` 再 `os.replace`——viewer 的并发读侧不会读到半截 json（R13-F1 惯例）。
    2026-12-11：补 flush + fsync(文件) + 目录 fsync（尽力），并把「原子 ≠ 持久」写进 docstring
    ——此前只保证「读者看不到半截」，掉电后内容是否落盘没人管（census §十七）。
    `indent>0` 出人读版（9 份脚本原来各写一遍 `json.dumps(..., indent=1)` + mkdir + print）。
    """
    import json
    import os as _os
    import uuid

    p = _os.fspath(path)
    d = _os.path.dirname(p)
    if d:
        _os.makedirs(d, exist_ok=True)

    def _dump(target):
        with open(target, "w", encoding="utf-8") as f:
            # allow_nan=False：NaN/Infinity 不是合法 JSON（RFC 8259）。Python 的 json 默认放行，
            # 写出来浏览器 / jq / Go / Rust 一律解析失败，而本仓读侧也是 Python —— 永远看不见。
            # 2026-12-12 攻击实测：`{"gap":NaN}` 进账仓只有换语言读才会炸。要写就显式 allow_nan=True。
            if indent:
                json.dump(obj, f, ensure_ascii=False, indent=indent, allow_nan=allow_nan)
            else:
                json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=allow_nan)
            f.flush()
            try:
                _os.fsync(f.fileno())
            except OSError:
                pass

    if not atomic:
        _dump(p)
    else:
        # R38-F1：临时名必须唯一——固定 ".tmp" 让并发写同一路径的两方抢同一个临时文件
        # （Windows PermissionError；4 线程 × 150 次实测 397 次失败）。viewer_serve 是
        # ThreadingHTTPServer ⇒ 光带 pid 不够，必须带 uuid 才达到线程级唯一。
        tmp = f"{p}.tmp.{_os.getpid()}.{uuid.uuid4().hex[:8]}"
        try:
            _dump(tmp)
            _os.replace(tmp, p)
            _fsync_dir(d)
        finally:
            if _os.path.exists(tmp):      # _dump/替换失败都不留半截临时件
                try:
                    _os.unlink(tmp)
                except OSError:
                    pass
    return p
