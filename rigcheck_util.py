# AI生成
"""rigcheck_util.py — 纯 Python 侧的共用小工具（不 import bpy，任何脚本都能用）。

为什么存在：`run.py` 与 `status_scan.py` 各有一份 `_pad()`，注释写着「反向 import 会成环，
故复制」。复制就是两处会漂移的口径——抽到这里，两边 import 同一份。
"""
from __future__ import annotations

# 闸门口径唯一来源：AGENTS「四条闸门」＝ 身高 × 0.9%（边长绝对增量，mm）。
# 2026-11-29 锐评 R9-F6 实测前有三种写法（0.009 / 0.9/100 / 带 max(1.0)），口径唯一而实现三份。
GATE_HEIGHT_RATIO = 0.009

# UV 岛数闸门（AGENTS「贴图阶段入口」）：>200 → 不做岛选拆件、不做反投烘贴图。
# 此前阈值 200 散在 uv_peek / glb_uv_peek / intake_watch / e1_gate 四处。
UV_ISLAND_GATE = 200


def sha256_of(path, full: bool = False, short: int | None = None) -> str | None:
    """文件 sha256（分块读，防大文件爆内存）。失败返回 None（调用方自行降级）。

    收敛此前三份：run._sha16（截 16 位）、status_scan._sha256（全 hex）、
    backup_manifest（读全文件版——大 .glb/.blend 会整块进内存，统一改分块）。
    full=False 与 full=True 数值一致，只有内存曲线差别；short=N 截断 hexdigest。
    """
    import hashlib

    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            if full:
                h.update(f.read())
            else:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
        d = h.hexdigest()
        return d[:short] if short else d
    except OSError:
        return None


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
        except Exception:  # noqa: BLE001  某些流不可重配，忽略即可
            pass


def pad(s: str, width: int) -> str:
    """按显示宽度补空格：中文算 2 列，否则表格会歪。"""
    w = sum(2 if ord(c) > 127 else 1 for c in s)
    return s + " " * max(0, width - w)


def gate_mm(height_m: float, floor_mm: float = 1.0, ratio: float | None = None) -> float:
    """形变闸门（mm）：身高 × 0.9%（可用 ratio 覆盖，如探针的 --height-pct），不低于 floor_mm。

    与 defect_export / anim_defect_export / seam_slip 原写法数值等价；
    改口径只改 GATE_HEIGHT_RATIO 这一处。
    """
    r = GATE_HEIGHT_RATIO if ratio is None else float(ratio)
    return max(float(floor_mm), float(height_m) * 1000.0 * r)


def parse_kv_argv(argv=None) -> dict:
    """解析 Blender 侧命令行：`blender -b x.blend --python x.py -- k v k v --flag`。

    返回 dict，纯开关记 "1"。下一个 token 以 `--` 开头才算开关，
    所以 `--deg -45` 里的 `-45` 仍当值（原 13 行变体按单个 `-` 判断，会把负数吃掉）。
    2026-11-29 锐评 R9-F2：此前 _rigcheck 有 18 处手写实现、3 个变体，收敛到这里。
    """
    import sys

    a = list(sys.argv if argv is None else argv)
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


def components(nv: int, edges):
    """顶点连通块 id（并查集）。返回 (ids: int32 数组, 块数)。

    碎块诊断用：生成 OBJ 未焊时这个数就是 obj_peek 的连通块数。
    2026-11-29 锐评 R9-F3：defect_export 与 anim_defect_export 曾逐字复制 22 行，收敛到这里。
    """
    import numpy as np

    parent = list(range(nv))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e0, e1 in edges:
        ra, rb = find(int(e0)), find(int(e1))
        if ra != rb:
            parent[ra] = rb
    ids = {}
    out = np.empty(nv, dtype=np.int32)
    for i in range(nv):
        r = find(i)
        if r not in ids:
            ids[r] = len(ids)
        out[i] = ids[r]
    return out, len(ids)