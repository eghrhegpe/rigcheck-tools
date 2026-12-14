"""skirt_proxy_metrics.py — 代理指标口径（第十轮 P1）：Recall / Precision / Consistency

为什么不复用 `skirt_metrics.py`：那是几何度量（穿深/伸长/位移/判词，吃 numpy 数组）。
这里管的是**代理采样与真值的对比口径**，跟几何无关，混在一起会让两边语义都变形。

2026-12-14 裁决要求先拆开两个被混用的概念：
  ① 代理覆盖率 —— 代理是否覆盖真值穿透点（Recall）；代理有没有乱报（Precision）；
  ② 跨角度一致性 —— 同一个真值点在换角度后是否仍被识别为同一类（Consistency）。

口径写死在函数里，不留给调用方自由发挥：
  · 真值 = 逐顶点精确穿深超阈（skirt_depth_frames 的 d 数组），不是代理命中数；
  · Recall 分母 = 真值点数（TP+FN）；Precision 分母 = TP+FP；
  · 跨角度匹配只用稳定身份：mesh|topology|v:顶点号|r:区域
    （面内点：mesh|topology|f:面号|b:重心坐标|r:区域）；最近邻不是正式口径；
  · 匹配不上记 UNMATCHED，不硬配；INVALID 不算 TRUE_MISS；
  · 汇总用合并分母，不用比率平均（小样本姿态不被放大）。
"""
CLASS_HIT = "TRUE_HIT"
CLASS_MISS = "TRUE_MISS"
CLASS_INVALID = "INVALID"
CLASSES = (CLASS_HIT, CLASS_MISS, CLASS_INVALID)


def sample_key(mesh, topology, vertex_id, region="all"):
    """原始网格顶点的稳定身份。topology 用几何身份指纹（网格+拓扑哈希）。"""
    return "%s|%s|v:%d|r:%s" % (mesh, topology, int(vertex_id), region)


def sample_key_face(mesh, topology, face_id, bary, region="all"):
    """面内采样点的稳定身份：重心坐标保留 6 位，用来跨角度认同一个代理点。"""
    b = ",".join("%.6f" % float(x) for x in bary)
    return "%s|%s|f:%d|b:%s|r:%s" % (mesh, topology, int(face_id), b, region)


def split_key(key):
    parts = key.split("|")
    d = {"mesh": parts[0], "topology": parts[1] if len(parts) > 1 else ""}
    for p in parts[2:]:
        if p.startswith("v:"):
            d["vertex_id"] = int(p[2:])
        elif p.startswith("f:"):
            d["face_id"] = int(p[2:])
        elif p.startswith("b:"):
            d["bary"] = p[2:]
        elif p.startswith("r:"):
            d["region"] = p[2:]
    return d


def _keyset(x, region=None):
    it = x.keys() if hasattr(x, "keys") else x
    if region is None:
        return set(it)
    return {k for k in it if split_key(k).get("region") == region}


def score_pose(true_keys, proxy_keys, region=None):
    """单姿态单区域评分。true_keys / proxy_keys 可以是 iterable 或 {key: depth}。"""
    t, p = _keyset(true_keys, region), _keyset(proxy_keys, region)
    tp_keys, fp_keys, fn_keys = t & p, p - t, t - p
    tp, fp, fn = len(tp_keys), len(fp_keys), len(fn_keys)
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "recall": (tp / (tp + fn)) if (tp + fn) else None,
        "precision": (tp / (tp + fp)) if (tp + fp) else None,
        "true_count": tp + fn, "proxy_count": tp + fp,
        "fn_keys": sorted(fn_keys), "fp_keys": sorted(fp_keys),
    }


def classify_pose(true_keys, proxy_keys, invalid_keys=()):
    """逐点三分类：真值点 → TRUE_HIT / TRUE_MISS；显式失效 → INVALID（优先于命中）。"""
    t = set(true_keys.keys() if hasattr(true_keys, "keys") else true_keys)
    p = set(proxy_keys.keys() if hasattr(proxy_keys, "keys") else proxy_keys)
    inv = set(invalid_keys)
    out = {k: (CLASS_INVALID if k in inv else (CLASS_HIT if k in p else CLASS_MISS)) for k in t}
    for k in inv - t:
        out[k] = CLASS_INVALID      # 失效点即使被代理命中也不算 hit
    return out


def consistency(per_angle, min_angles=2):
    """跨角度一致性。per_angle: {angle_label: {sample_key: class}}。

    只有在该角度被匹配到的点才参与：key 不在某角度的集合里 = UNMATCHED，不进分母。
    一致性 = 「在所有被匹配到的角度上分类都相同」的点数 / 「至少匹配到 min_angles 个角度」的点数。
    """
    keys = set()
    for m in per_angle.values():
        keys |= set(m)
    per_point, invalid = {k: {} for k in keys}, {k: [] for k in keys}
    for label, m in per_angle.items():
        for k, cls in m.items():
            per_point[k][label] = cls
            if cls == CLASS_INVALID:
                invalid[k].append(label)

    eligible = stable = 0
    changed, class_hist = [], {c: 0 for c in CLASSES}
    for k, per in per_point.items():
        if len(per) < min_angles:
            continue
        eligible += 1
        for v in per.values():
            class_hist[v] = class_hist.get(v, 0) + 1
        if len(set(per.values())) == 1:
            stable += 1
        else:
            changed.append({"key": k, "by_angle": per})
    return {
        "angles": sorted(per_angle), "eligible": eligible, "stable": stable,
        "changed": len(changed), "unmatched": sum(1 for k in keys if not per_point[k]),
        "invalid": sum(1 for k in keys if invalid[k]),
        "consistency": (stable / eligible) if eligible else None,
        "class_hist": class_hist, "changed_examples": changed[:10],
        "note": "Consistency 是辅助诊断；高一致率不能抵低 Recall",
    }


def aggregate(poses):
    """多姿态汇总：分母逐姿态相加，不平均各姿态的比率。"""
    tp = sum(p["tp"] for p in poses)
    fp = sum(p["fp"] for p in poses)
    fn = sum(p["fn"] for p in poses)
    return {
        "poses": len(poses), "tp": tp, "fp": fp, "fn": fn,
        "recall": (tp / (tp + fn)) if (tp + fn) else None,
        "precision": (tp / (tp + fp)) if (tp + fp) else None,
        "note": "合并分母，不做比率平均",
    }