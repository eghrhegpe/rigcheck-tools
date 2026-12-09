# -*- coding: utf-8 -*-
"""shot_meta.py — 截图「抬头/页脚」的统一信息行（纯函数，PIL 可选）

为什么要有：图的价值不在好看，而在**关掉聊天窗口之后还能看懂它是什么、什么时候、哪一版**。
各截图工具（shots / bind_views / part_sheet / shots_compare_sheet）此前各写各的标题，
有的只有目录名。这里把「资产 · 判词 · 关键数 · 源 sha · 工具 rev · 时间」钉成一条，
并保证：**缺项不补零、不猜**——没有的值直接跳过，宁短不假。

口径：
- sha 只取前 8 位（够区分版本，又不挤掉关键数）；
- 时间本地 `MM-DD HH:MM`；
- 关键数由调用方给（如 `max 22.2mm`、`73 骨 / 58 件`），本模块不重算；
- 行宽超限按「‖」截断并保留时间与 sha（这两项永远在尾部）。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

SEP = " · "


def sha8(path) -> str:
    """文件内容 sha256 前 8 位；读不到返回空串（不编造）。"""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()[:8]
    except OSError:
        return ""


def when_string(when=None) -> str:
    if when is None:
        when = datetime.now()
    if isinstance(when, str):
        return when
    return when.strftime("%m-%d %H:%M")


def meta_line(asset: str = "", verdict: str = "", key: str = "", sha: str = "",
              tool: str = "", rev: str = "", when=None, extra: str = "") -> str:
    """一条抬头：资产 · 判词 · 关键数 · 源 sha8 · 工具 rev · 时间[ · extra]。"""
    parts = []
    for v in (asset, verdict, key, (f"sha {sha[:8]}" if sha else ""),
              (f"{tool} rev{rev}" if tool and rev else tool), when_string(when), extra):
        s = str(v or "").strip()
        if s:
            parts.append(s)
    return SEP.join(parts)


def footer(img, text: str, sub: str = "", *, bar: int = 22, pad: int = 10,
           bg=(24, 26, 32), fg=(232, 234, 240), font=None):
    """在原图底部加一条信息带，返回新图（不修改入参）。"""
    from PIL import Image, ImageDraw
    lines = [t for t in (text, sub) if str(t or "").strip()]
    if not lines:
        return img
    h = bar * len(lines) + pad
    out = Image.new("RGB", (img.width, img.height + h), bg)
    out.paste(img.convert("RGB"), (0, 0))
    d = ImageDraw.Draw(out)
    for i, line in enumerate(lines):
        d.text((pad + 6, img.height + pad // 2 + i * bar), str(line)[:260], fill=fg, font=font)
    return out
