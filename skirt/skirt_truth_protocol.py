"""skirt_truth_protocol.py — 真值分类协议的冻结读取口（不许散落常量）

协议值只从 `configs/skirt_truth_classification.json` 读；缺键抛错，不写代码默认值。
这样「冻结」是可审计的：改阈值必须改配置并留下 revision。
"""
import json
import os

CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "configs", "skirt_truth_classification.json")


def load(path=None):
    with open(path or CONFIG, encoding="utf-8") as fh:
        doc = json.load(fh)
    for k in ("surface_crossing", "deep_interior", "independence", "recall_semantics"):
        if k not in doc:
            raise KeyError("TRUTH_PROTOCOL_MISSING:%s" % k)
    if doc.get("status") != "FROZEN":
        raise ValueError("TRUTH_PROTOCOL_NOT_FROZEN:%s" % doc.get("status"))
    return doc


def deep_mm(path=None):
    return float(load(path)["deep_interior"]["deep_mm"])


def min_edges(path=None):
    return int(load(path)["surface_crossing"]["minimum_edges"])
