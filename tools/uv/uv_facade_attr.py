# -*- coding: utf-8 -*-
"""uv_facade_attr.py — 拆分门面兼容的动态属性查找（仅供子模块回查门面上的测试 patch）。"""
import sys


def facade_attr(module_name, name, default):
    """调用时优先取门面模块上的当前属性；门面未加载时回退到子模块原符号。"""
    facade = sys.modules.get(module_name)
    return getattr(facade, name, default) if facade is not None else default
