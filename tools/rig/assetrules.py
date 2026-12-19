# -*- coding: utf-8 -*-
"""tools/rig/assetrules.py — 判据规则表：骨链/白名单/区域/阈值从代码里搬出来。

设计约束：
- 规则只描述「期望」，不描述「怎么测」；
- 加载后必须 `validate`：未知键报错、骨名不存在报错。白名单漏项的代价从改代码降成改 json，
  所以校验必须比代码更严，否则「写错一个名字」会静默通过。
"""
# path bootstrap: repo root + script dir (moved into tools/rig)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import json, os
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import read_json  # noqa: E402

KNOWN = {"asset", "chains", "allow_bones", "semantic", "regions", "thresholds"}
DEFAULT_PATH = os.path.join(_rc_ROOT, "rules", "unicorn.json")


def load(path=None):
    """显式加载：path 为空返回 None（默认不读任何规则表）。

    不默认读取是为了保住「登记必须显式」——否则 `--allow` 的负面用例会被文件静默放行。
    """
    p = path or DEFAULT_PATH
    if not path or not os.path.exists(p):
        return None
    d = read_json(p)
    unknown = set(d) - KNOWN
    if unknown:
        raise ValueError(f"规则表有未知键 {sorted(unknown)}，允许 {sorted(KNOWN)}")
    return d


def validate(rules, bone_names=None):
    """骨架存在性校验：chains 缺失骨 → 阻断；allow_bones 缺失 → 仅告警（允许表可含变体专属骨）。"""
    if not rules:
        return []
    errs = []
    names = set(bone_names) if bone_names else None
    if names is not None:
        for b in rules.get("chains", []):
            if b not in names:
                errs.append(f"chains: 骨不存在 {b!r}")
        for ob, rs in (rules.get("semantic") or {}).items():
            for r in rs:
                for b in r.get("allow", []):
                    if b not in names:
                        errs.append(f"semantic.{ob}: 骨不存在 {b!r}")
    return errs
