"""chain 工具族包：`import chain as CH` 的公开面。

2026-12-13：根 chain.py 与 chain/ 包同名，包优先 → `import chain` 只拿到空包，
wprofile.py:69 的 CH.resolve() 会 AttributeError。把根模块搬进来再导出，保持 `import chain as CH` 语义。

2026-12-19 锐评整改：删掉本文件内与 chain_resolve 逐行重复的 ~60 行实现（旧版先定义后被
末尾的 `from .chain_resolve import ...` 整段覆盖），实现唯一来源只有 chain_resolve / chain_common。
"""
from .chain_common import SUFFIXES, KINDS_ORDER, seg_names  # noqa: F401  常量/旧接口的唯一定义在 common
from .chain_resolve import resolve, full_chain, coverage, chain_verdict  # noqa: F401

__all__ = ["SUFFIXES", "KINDS_ORDER", "seg_names", "resolve", "full_chain", "coverage", "chain_verdict"]