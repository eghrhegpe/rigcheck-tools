# -*- coding: utf-8 -*-
"""uv_legalize_compat.py — 门面属性运行时解析，供拆分后的子模块读取 monkeypatch 点。

调用时解析 `core.uv_legalize`，避免子模块顶层 import 门面形成静态依赖环；
门面仍重导出全部符号，测试对 `uv_legalize.<symbol>` 的 patch 在内部阶段调用中生效。
"""
import importlib
import sys


def facade():
    """返回 core.uv_legalize 门面模块（调用时解析，必要时导入）。"""
    mod = sys.modules.get("core.uv_legalize")
    return mod if mod is not None else importlib.import_module("core.uv_legalize")


def face_attr(name):
    """读取门面模块上的当前属性值（保留调用方 monkeypatch 语义）。"""
    return getattr(facade(), name)
