"""mesh_tint.py — 把「哪块可疑」直接染到网格上（顶点色），不再按材质/贴图硬塞

    from mesh_tint import tint, gray_all, use_vertex_color
    tint(meshes, {"body": rgb_n3}, base=(0.55, 0.55, 0.58))   # 每顶点一个颜色
    use_vertex_color(scene)                                   # 切 Workbench VERTEX 模式

为什么要有（2026-12-06）：仓里 `hilite_render` / `part_color` / `paint_by_bone` / `show_island`
都是「按面片投票选一个材质颜色」或「按材质整体上色」——一个三角形里只要一半顶点可疑，整片就被涂红，
边界粗到看不出是哪几个点。顶点色是**逐顶点**，边界就是网格边界，且随形变/遮挡走。
`limb_probe` 已证明这条路可行（`docs/1022` §八），这里把它抽成公共件，别的脚本直接调。

约定：
  · 属性名默认 `tint`，POINT 域 FLOAT_COLOR，写完设为 active，Workbench VERTEX 直接吃；
  · 每个网格都建（没有配色的网格涂 base 灰），避免同一场景里有的彩有的灰；
  · 不在 `--factory-startup` 之外改材质，不动贴图。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

DEFAULT_BASE = (0.55, 0.55, 0.58)
ATTR = "tint"


def srgb_to_linear(c):
    """调色板写的是 sRGB 值；FLOAT_COLOR 按线性解释，不转会渲成一片发白（白件直接看不见）"""
    c = np.clip(np.asarray(c, dtype=np.float32), 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _rgba(cols):
    cols = srgb_to_linear(np.asarray(cols, dtype=np.float32))
    if cols.ndim == 1:
        cols = cols[None, :]
    if cols.shape[1] == 3:
        cols = np.concatenate([cols, np.ones((len(cols), 1), np.float32)], axis=1)
    return cols


def tint_by_vertex(meshes, colors, base=DEFAULT_BASE, attr=ATTR):
    """colors: {mesh_name: (N,3) 或 (N,4)}；未列出的网格整件涂 base。返回写入的网格数"""
    n = 0
    for ob in meshes:
        me = ob.data
        cnt = len(me.vertices)
        if attr in me.color_attributes:
            me.color_attributes.remove(me.color_attributes[attr])
        cols = colors.get(ob.name)
        if cols is None:
            rgba = _rgba(np.tile(np.asarray(base, np.float32), (cnt, 1)))
        else:
            rgba = _rgba(cols)
            if len(rgba) != cnt:
                raise ValueError(f"{ob.name}: 颜色数 {len(rgba)} != 顶点数 {cnt}")
        ca = me.color_attributes.new(name=attr, type="FLOAT_COLOR", domain="POINT")
        ca.data.foreach_set("color", rgba.ravel())
        me.color_attributes.active_color = ca
        me.color_attributes.render_color_index = 0
        n += 1
    return n


def tint_palette(meshes, group_of, palette, base=DEFAULT_BASE, attr=ATTR):
    """按「顶点分组 id」上色（0 或负数 = base）。group_of: {mesh: (N,) int}"""
    colors = {}
    for ob in meshes:
        g = group_of.get(ob.name)
        if g is None:
            continue
        cols = np.tile(np.asarray(base, np.float32), (len(g), 1))
        for gid in np.unique(g):
            if gid <= 0:
                continue
            cols[g == gid] = palette[int(gid) % len(palette)]
        colors[ob.name] = cols
    return tint_by_vertex(meshes, colors, base=base, attr=attr)


def use_vertex_color(scene, flat=False):
    """切 Workbench 到 VERTEX 着色（调用前要确认 scene.render.engine 已设）

    `view_transform="Standard"`：默认 AgX/Filmic 会把纯色压灰压暗，色块图会看不出区别。"""
    sh = scene.display.shading
    sh.color_type = "VERTEX"
    sh.light = "FLAT" if flat else "STUDIO"
    # 用枚举先问一句，不靠 try/except 吞：老版本 Blender 没有 Standard 时要知道自己没切成
    try:
        prop = scene.view_settings.bl_rna.properties["view_transform"]
        ok = "Standard" in [i.identifier for i in prop.enum_items]
    except (KeyError, AttributeError):
        ok = True                      # 拿不到枚举就别挡道，按原样赋
    if ok:
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"


def restore_material_color(scene):
    scene.display.shading.color_type = "MATERIAL"


def heat(t, stops=None):
    """蓝→青→黄→红（与 limb_geom.heat 同一色带，供脚本内联用）"""
    from tools.geometry.limb_geom import heat as _heat
    return _heat(t)
