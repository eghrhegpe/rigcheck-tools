"""blender_path.py — Blender 可执行文件的**唯一**发现逻辑（L0，唯一实现在 core；infrastructure/registry 仅转发）。

R9-F4 之前曾有两条互不相认的路径（下列是历史，不是现状）：
  run.py / facing / ref_overlay / viewer_serve 用 `RIGCHECK_BLENDER` + glob 版本目录；
  flowcheck.py 用 `BLENDER_EXE` + 硬编码 `Blender 5.2`。
换 Blender 版本时 flowcheck 会静默找不到（uv_island_count 返回 None → 该行判过）。

这里统一：`RIGCHECK_BLENDER` → 兼容旧 `BLENDER_EXE` → glob 版本目录取最新。

迁移状态（2026-11-29，R9-F4 收尾）：
  run.py / flowcheck.py / facing.py / ref_overlay.py / e1_gate.py / viewer_serve.py
  已全部改调 try_find()，旁路 0（toollint 规则 2 已上机器闸，出现 Blender 安装路径即红）。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_TOOL_ROOT = Path(__file__).resolve().parents[1]
if str(_TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(_TOOL_ROOT))
from paths_hash import REPO_ROOT  # noqa: E402
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

#: 用户可指定的环境变量，按优先级。2026-12-11 补全后两个：此前各脚本自己
#: `os.environ.get("BLENDER")` / `("RIG_BLENDER")` 再兜一个硬编码字面量，
#: 等于「唯一实现之外还有三套变量名 + 一份默认值」，换机器就崩。
_ENV = ("RIGCHECK_BLENDER", "BLENDER_EXE", "RIG_BLENDER", "BLENDER")
#: 分片回归车道（CI 的 regression job）没有装定版 Blender：设 `RIGCHECK_NO_SYSTEM_BLENDER=1`
#: 后只认上面四个显式环境变量，不再探测 PATH / /opt / ~/blender* / /usr/bin。
#: 这样 runner 镜像自带或以后新带系统 blender 都不会把「分片里本应跳过」的用例变成
#: 拿未锁版本真跑（或把空过洗成 PASS）。native 车道用 RIGCHECK_BLENDER 显式配置，不受影响。
NO_SYSTEM_ENV = "RIGCHECK_NO_SYSTEM_BLENDER"
_WIN_ROOTS = (Path(r"C:\Program Files\Blender Foundation"),
              Path(r"C:\Program Files\Blender"))
# 用户自解压位（2026-12-06 加）：云主机/无 root 的机器常把 Blender 解到 ~/opt，
# 不在 PATH 也不在 /usr/bin。此前 try_find() 只认 PATH + 四个固定位 → 本机明明有
# /home/user/opt/blender-5.2.5-linux-x64/blender，却被报「找不到 blender」，
# 整条 deliver 只能靠静态单测（连拆件闸真跑都被这条挡住）。
# 2026-12-19 迁位：安装目录直接放 `~/blender-*`，home 顶层一眼可见；探测也把 home 顶层
# 排在 `~/opt` 软链之前，`try_find()` 返回的就是用户看得到的真实路径。
_OPT_PATTERNS = ("blender*/blender", "opt/blender*/blender", "opt/Blender*/blender")
# 历史位置（兼容旧机器）：`~/dev/_tools/blender-*` 或 `~/dev/blender-*` 仍认。
_DEV_PATTERNS = ("dev/_tools/blender*/blender", "dev/blender*/blender")
_OPT_ROOTS = (Path("/opt"),)
WORKSPACE_RUNTIME_DIR = ".rigcheck-runtime"
_WORKSPACE = REPO_ROOT / WORKSPACE_RUNTIME_DIR
MIN_ASSET_VERSION = (5, 2, 0)

# 公开分发要跨平台：mac/Linux 常见安装位。有 PATH 优先走 PATH（shutil.which）。
_OTHER = (Path("/Applications/Blender.app/Contents/MacOS/Blender"),
          Path("/usr/bin/blender"),
          Path("/usr/local/bin/blender"),
          Path("/snap/bin/blender"))


def _ver_key(p: Path):
    """'Blender 4.10/blender.exe' → (4, 10)；解析不出数字的排最后（正数升序里用 (-1,) 垫底）。"""
    nums = re.findall(r"\d+", p.parent.name)
    return tuple(int(x) for x in nums) if nums else (-1,)


def _dir_version(name: str):
    """'blender-5.2.5-linux-x64' → (5, 2, 5)。解析不出数字的垫底 (-1,)。

    不复用 _ver_key：那个是全数字段（x64 的 64 会被当成版本段），
    这里专给 `blender-<ver>-<platform>` 命名用，只取前三段。
    """
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", name)
    return tuple(int(x) for x in m.groups(default="0")) if m else (-1,)


def _dev_cands():
    """~/dev 顶层（与项目齐平）下的 Blender；同样按版本降序。"""
    out = []
    for pat in _DEV_PATTERNS:
        out += [p for p in Path.home().glob(pat) if p.is_file()]
    return sorted(out, key=lambda p: _dir_version(p.parent.name), reverse=True)


def _opt_cands():
    """~ /opt 下的自解压安装（不在 PATH 也能认），版本高的优先。"""
    out = []
    for pat in _OPT_PATTERNS:
        out += [p for p in Path.home().glob(pat) if p.is_file()]
    for root in _OPT_ROOTS:
        for pat in _OPT_PATTERNS:
            out += [p for p in root.glob(pat) if p.is_file()]
    return sorted(out, key=lambda p: _dir_version(p.parent.name), reverse=True)


def _workspace_cands():
    """项目可选的解压目录，既不修改系统 Blender，也不要求写用户主目录。"""
    names = ("blender", "blender.exe", "Blender.app/Contents/MacOS/Blender")
    dirs = sorted(_WORKSPACE.glob("blender*"), key=lambda p: _dir_version(p.name), reverse=True)
    return [folder / name for folder in dirs for name in names if (folder / name).is_file()]


def _auto_cands():
    yield from _workspace_cands()
    w = shutil.which("blender") or shutil.which("blender.exe")
    if w:
        yield w
    # shutil.which 默认只返回 PATH 第一项；兼容版本可能在它后面。
    for folder in os.get_exec_path():
        for name in ("blender", "blender.exe"):
            p = Path(folder) / name
            if p.is_file() and os.access(p, os.X_OK):
                yield p
    yield from _dev_cands()
    yield from _opt_cands()
    for root in _WIN_ROOTS:
        if root.exists():
            yield from sorted(root.glob("Blender */blender.exe"), key=_ver_key, reverse=True)
    yield from (p for p in _OTHER if p.exists())


def auto_discovery_disabled() -> bool:
    """`RIGCHECK_NO_SYSTEM_BLENDER=1` 时禁掉系统自动探测（CI 分片车道用）。"""
    return os.environ.get(NO_SYSTEM_ENV, "").strip().lower() not in ("", "0", "false", "no")


def try_find():
    """既有轻量探测：只找路径，不检查版本；交付命令用 asset_runtime。"""
    for key in _ENV:
        v = os.environ.get(key)
        if v and Path(v).exists():
            return str(v)
    if auto_discovery_disabled():
        return None
    return next((str(p) for p in _auto_cands()), None)


def _probe_version(exe):
    try:
        from proc_io import run_capture
        p = run_capture([exe, "--version"], timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"无法启动 {exe}：{exc}"
    m = re.search(r"(?m)^Blender (\d+)\.(\d+)\.(\d+)\b", p.stdout)
    if p.returncode or not m:
        return None, f"无法识别 Blender 版本：{exe}"
    return tuple(map(int, m.groups())), f"Blender {m[1]}.{m[2]}.{m[3]} ({exe})"


def asset_runtime():
    """返回 (可用路径或 None, 说明)。显式配置失败时不替用户改选另一版。"""
    override = next(((key, os.environ[key]) for key in _ENV if os.environ.get(key)), None)
    if override:
        candidates = [override[1]]
    elif auto_discovery_disabled():
        candidates = []
    else:
        candidates = list(_auto_cands())
    seen, rejected = set(), []
    for p in candidates:
        exe = str(p)
        identity = Path(exe).resolve()
        if identity in seen:
            continue
        seen.add(identity)
        version, label = _probe_version(exe)
        if version is not None and version >= MIN_ASSET_VERSION:
            return exe, label
        rejected.append(label)
    minimum = ".".join(map(str, MIN_ASSET_VERSION))
    why = "；".join(rejected) if rejected else "未找到候选"
    if override:
        why = f"{override[0]} 指定项不可用：{why}"
    elif auto_discovery_disabled():
        why = f"{NO_SYSTEM_ENV}=1 已禁用系统 Blender 自动探测，且未设置 {'/'.join(_ENV)}"
    return None, f"{why}；需要 Blender {minimum}+ 可执行文件，请设置 RIGCHECK_BLENDER（bpy 不替代 CLI）"


def bundled_python(blender: str | None = None) -> str:
    """Blender 自带的 python 解释器（`<安装目录>/<ver>/python/bin/python3.x`）。

    2026-12-11 加：`uv_regen.py` 原先把它写成安装路径字面量，换机器/换版本即失效。
    找不到就回落 `sys.executable` 并让调用方自己判断——不抛异常，因为这个解释器
    只用于「在 Blender 之外 import bpy 相关的纯 py 模块」这类可选路径。
    """
    import sys as _sys
    exe = blender or try_find()
    if not exe:
        return _sys.executable
    base = Path(exe).resolve().parent
    cands = sorted(base.glob("*/python/bin/python3.*"))
    return str(cands[-1]) if cands else _sys.executable


def blender_argv(blender, script=None, *args, blend=None, factory_startup=False,
                 exit_code="1", python_flag="-P", separator=True, python_expr=None):
    """构造 Blender 子进程 argv 的唯一写法（纯 Python，不启动进程）。

    统一保证两件易错事：
    1. `--python-exit-code` 永远排在 `-P` / `--python` 之前——排在后面 Blender 会忽略，
       脚本异常仍以 0 退出（仓内 `test_gate_regression.t_flag_order` 已钉死这个坑）；
    2. 脚本路径、blend、参数统一转 str 并把脚本参数放在 `--` 之后，避免各脚本手拼时
       漏 `--` / 顺序漂移。

    默认 `[blender, "-b", (--factory-startup), (blend), --python-exit-code, N,
    -P|--python, script, --, *args]`；`exit_code=None` 表示该调用不需要退出码标志，
    `separator=False` 用于旧写法没有 `--` 的极少数调用；
    `python_expr` 用于需先启用扩展（如 mmd_tools）或纯表达式调用，同样排在脚本参数之前；
    `script=None` 表示只跑 `--python-expr`（此时不接受脚本参数、不追加 `-P`/`--`）。
    """
    if script is None and args:
        raise ValueError("blender_argv: script=None 时不能传脚本参数")
    cmd = [os.fspath(blender), "-b"]
    if factory_startup:
        cmd.append("--factory-startup")
    if blend is not None:
        cmd.append(os.fspath(blend))
    if exit_code is not None:
        cmd.extend(["--python-exit-code", str(exit_code)])
    if python_expr is not None:
        cmd.extend(["--python-expr", str(python_expr)])
    if script is not None:
        cmd.extend([python_flag, os.fspath(script)])
        if separator:
            cmd.append("--")
        cmd.extend(str(a) for a in args)
    return cmd


def find_blender():
    """历史调用方用的名字，NULL 语义 —— 等价 try_find，保留是为了不改调用点。

    ref_overlay / viewer_serve 各抄过一份同名薄壳（委托到 try_find），
    自 2026-12-11 起统一从这里取。
    """
    return try_find()


def find() -> str:
    """找到返回路径，找不到直接 SystemExit（给出可操作的报错）。"""
    p = try_find()
    if not p:
        raise SystemExit("找不到 blender，先设环境变量 RIGCHECK_BLENDER（或 BLENDER_EXE），或把 blender 放进 PATH")
    return p


def require(code: int = 2) -> str:
    """同 find()，但**退出码可指定**：2 = 拒判/缺前置（gate_rc 口径）、1 = 环境缺件。

    5 个 hair/mesh/seam 脚本各自包了一层同名 _blender，语义就是这个；差别只在它们
    要 2 而不是 1。与其抄五遍，不如在这里把码开出来。
    """
    p = try_find()
    if not p:
        print("× 找不到 Blender（设 RIGCHECK_BLENDER 或进 PATH，blender_path.try_find）")
        raise SystemExit(code)
    return p


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, str(TOOL_REPO_ROOT))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    print(try_find() or "")
