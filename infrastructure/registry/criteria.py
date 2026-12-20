# -*- coding: utf-8 -*-
"""infrastructure/registry/criteria.py — 兼容转发：唯一实现在 core/criteria.py。"""
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.criteria import (  # noqa: F401  兼容转发（旧路径）
    CMP,
    ORDER,
    Criteria,
    Rule,
    _cap,
    _class_of,
    _evaluate_rule,
    _nan,
    _term_test,
    compare,
    dump,
    evaluate,
    fingerprint,
    load,
    load_cached,
    load_json,
    main,
    state_of,
    states,
    validate,
)


if __name__ == "__main__":
    raise SystemExit(main())
