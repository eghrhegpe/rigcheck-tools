# -*- coding: utf-8 -*-
"""flow_args.py — `bind_flow` 里那些**纯参数拼装**（无 bpy，可在系统 python 下测）

为什么单拆：`bind_flow.py` 顶层 import 了 `bind_audit` / `part_split` / `weight_rebind`，
系统 python 进不去，于是「流程到底有没有带截图」这种问题只能靠读代码。
把拼装逻辑挪到无 bpy 的小件里，就能用单测钉死：
**跑 flows 必须出图，除非显式 `--no-views` 关掉。**
"""
VIEWS_REV = 1


def views_enabled(o) -> bool:
    """默认开。关掉只认 `--no-views`（"忘了带截图" 不能再是默认结果）。"""
    return not str(o.get("no-views", "")).strip() or str(o.get("no-views")).lower() in (
        "0", "false", "off", "no")


def views_args(o, work, tag="flow") -> list:
    """产出 `bind_views.py` 的 argv（含前导 `--`）。默认：手臂矩阵 × 正面/侧面 × 位移热力。"""
    outdir = str(o.get("views-out") or (str(work).rstrip("/") + "/views"))
    preset = str(o.get("views-preset", "arms"))
    views = str(o.get("views-cams", "front,side"))
    res = str(o.get("views-res", "380x540"))
    args = ["--", "--outdir", outdir, "--tag", tag, "--preset", preset,
            "--views", views, "--res", res]
    if not str(o.get("views-heat", "1")).lower() in ("0", "false", "off", "no"):
        # 默认 0=自动量程：旧默认 60mm 让 6mm 的肩/肘热区落到色标 10% 处，整张表全蓝，
        # 图在但看不出问题（莲 work4 实测）。自动量程按跨状态峰值取 5mm 步长，热点可见。
        args += ["--heat", "--heat-max", str(o.get("views-heat-max", "0"))]
    if "quiet" in o:
        args.append("quiet")
    return args
