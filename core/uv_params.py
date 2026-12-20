# -*- coding: utf-8 -*-
"""uv_params.py — UV 管线参数归一化的共享原语（默认值 + params 映射 + 关键字覆盖）。"""
from collections.abc import Mapping


def merge_pipeline_params(defaults, params=None, overrides=None, name="pipeline"):
    """在 defaults 基础上合并 params 映射与关键字 overrides，拒绝未知键。

    返回新 dict；params 非映射或含未知键抛 ValueError，overrides 含未知键抛 TypeError。
    """
    out = dict(defaults)
    if params is not None:
        if not isinstance(params, Mapping):
            raise ValueError("params must be a mapping or None")
        unknown = set(params) - set(out)
        if unknown:
            raise ValueError("unknown %s params: %s" % (name, sorted(unknown)))
        out.update(dict(params))
    unknown = set(overrides or {}) - set(out)
    if unknown:
        raise TypeError("unknown %s params: %s" % (name, sorted(unknown)))
    out.update(dict(overrides or {}))
    return out


def make_param_normalizer(defaults, name):
    """生成绑定默认值与管线名的 normalize(params=None, **overrides) 函数。"""
    def normalize(params=None, **overrides):
        return merge_pipeline_params(defaults, params, overrides, name=name)
    return normalize

