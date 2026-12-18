# -*- coding: utf-8 -*-
"""读数旁挂元数据（dep_*.meta.json）——Expand 期协议，2026-12-14。

为什么旁挂而不是改主文件：
    `dep_*.json` 是 `[{f, depth, n}]` 纯数组，两个写入方（skirt_depth_frames /
    skirt_pose_frames）与四个读取方（skirt_calib_matrix、test_skirt_pen_baseline 等）
    都按 list 解析。把数组改成带头部的对象，会同时打断四个读者，且不可回滚。
    旁挂 meta 把「这份读数在什么口径下量的」放进另一个文件：主文件形状不变、读者零改动、
    采集侧可独立部署与回滚（删 meta 即回退）。

协议（v2，与 core/stretch_gate.SCHEMA_CURRENT 同源，不另立一套）：
    schema_version  "v2"；缺省或其它值一律视为未知版本（判红，不降级）
    data_sha256     主文件实际字节的 sha256 —— 证明 meta 对应当前这份主文件
    rest_sha        参考姿态身份（骨架 rest 矩阵）
    edge_set_sha    边集身份（被测壳的边索引）
    stat            统计结构：frames / nonzero_frames / depth_max / threshold_mm
    unit            单位，命中 UNITS
    sample          采样定义：frames=[起,止]、stride、space

三条硬约束（用户 2026-12-14 裁决）：
    · 不改变旧数据消费者：主文件仍是纯数组；
    · 不伪造历史证据：三份无 meta 的历史文件走精确白名单（路径 + 原 sha256），
      内容一变即失效，不许拿默认值填成「看起来完整」；
    · 不允许旁挂与读数脱钩：data_sha256 对不上即判红，中断写一半也判红，不许静默放行。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json  # noqa: E402
from paths_hash import sha256_file as _sha256_file  # noqa: E402

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

SCHEMA_VERSION = "v2"
UNITS = ("mm", "m", "cm")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
META_SUFFIX = ".meta.json"

STAT_KEYS = ("frames", "nonzero_frames", "depth_max", "threshold_mm")
SAMPLE_KEYS = ("frames", "stride", "space")

PASS, LEGACY, FAIL = "PASS", "LEGACY", "FAIL"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p) -> str:
    return _sha256_file(Path(p))


def meta_path_for(dep_path) -> Path:
    p = Path(dep_path)
    return p.with_name(p.stem + META_SUFFIX)


def dumps_rows(rows) -> bytes:
    """与原有写法逐字节一致（indent=1）——读者看到的东西不许因为加 meta 而变。"""
    return json.dumps(rows, indent=1).encode("utf-8")


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def build_meta(data: bytes, *, rest_sha: str, edge_set_sha: str, unit: str,
               stat: dict, sample: dict) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "data_sha256": sha256_bytes(data),
        "rest_sha": rest_sha,
        "edge_set_sha": edge_set_sha,
        "stat": stat,
        "unit": unit,
        "sample": sample,
    }


def write_dep(rows, path, *, rest_sha: str, edge_set_sha: str, unit: str,
              stat: dict, sample: dict) -> dict:
    """写主文件 + 旁挂 meta。

    顺序固定：算字节 → 算 sha → 先换主文件 → 最后换 meta。
    两次替换不是一个事务，中断时可能出现「新主文件 + 旧 meta」或「有主文件没 meta」——
    两种情况 `inspect_pair` 都会判红，不会读成有效证据。
    """
    p = Path(path)
    data = dumps_rows(rows)
    meta = build_meta(data, rest_sha=rest_sha, edge_set_sha=edge_set_sha,
                      unit=unit, stat=stat, sample=sample)
    _atomic_write(p, data)
    _atomic_write(meta_path_for(p), (json.dumps(meta, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    return meta


def _bad_sha(v) -> bool:
    return not (isinstance(v, str) and SHA_RE.match(v))


def _check_stat(stat) -> list:
    if not isinstance(stat, dict):
        return ["stat 必须是对象"]
    bad = [k for k in STAT_KEYS if k not in stat]
    if bad:
        return ["stat 缺字段 %s" % bad]
    out = []
    for k in ("frames", "nonzero_frames"):
        if not isinstance(stat[k], int) or isinstance(stat[k], bool):
            out.append("stat.%s 必须是整数" % k)
    for k in ("depth_max", "threshold_mm"):
        if not isinstance(stat[k], (int, float)) or isinstance(stat[k], bool):
            out.append("stat.%s 必须是数字" % k)
    if out:
        return out
    if stat["frames"] <= 0:
        out.append("stat.frames 必须 > 0")
    if not (0 <= stat["nonzero_frames"] <= stat["frames"]):
        out.append("stat.nonzero_frames 必须落在 [0, frames]")
    if stat["depth_max"] < 0:
        out.append("stat.depth_max 不得为负")
    if stat["threshold_mm"] <= 0:
        out.append("stat.threshold_mm 必须 > 0")
    return out


def _check_sample(sample) -> list:
    if not isinstance(sample, dict):
        return ["sample 必须是对象"]
    bad = [k for k in SAMPLE_KEYS if k not in sample]
    if bad:
        return ["sample 缺字段 %s" % bad]
    out = []
    fr = sample["frames"]
    if not (isinstance(fr, (list, tuple)) and len(fr) == 2
            and all(isinstance(x, int) and not isinstance(x, bool) for x in fr)):
        out.append("sample.frames 必须是 [起, 止] 两个整数")
    elif fr[0] > fr[1]:
        out.append("sample.frames 起点大于终点")
    st = sample["stride"]
    if not isinstance(st, int) or isinstance(st, bool) or st < 1:
        out.append("sample.stride 必须是 ≥1 的整数")
    sp = sample["space"]
    if not isinstance(sp, str) or not sp.strip():
        out.append("sample.space 必须说明采样空间")
    return out


def inspect_pair(dep_path, legacy: dict | None = None) -> dict:
    """判定一份读数：PASS / LEGACY / FAIL。

    legacy: {相对路径: 原 sha256} —— 只认「路径 + 字节都没变」的历史文件；
    内容一变就落回 FAIL（缺 meta），不许旧格式变成永久豁免。
    """
    p = Path(dep_path)
    m = meta_path_for(p)
    legacy = legacy or {}
    key = p.name
    if not p.is_file():
        if m.is_file():
            return {"status": FAIL, "path": key, "reasons": ["孤立 meta：主文件不存在"]}
        return {"status": FAIL, "path": key, "reasons": ["主文件不存在"]}
    if not m.is_file():
        want = legacy.get(key)
        if want and sha256_file(p) == want:
            return {"status": LEGACY, "path": key, "reasons": ["历史读数（白名单 + 原 sha256 匹配）"]}
        if want:
            return {"status": FAIL, "path": key, "reasons": ["白名单内但主文件内容已变，且没有新 meta"]}
        return {"status": FAIL, "path": key, "reasons": ["缺旁挂 meta"]}
    try:
        meta = read_json(m)
    except Exception as e:  # noqa: BLE001
        return {"status": FAIL, "path": key, "reasons": ["meta 不是合法 JSON：%s" % e]}
    if not isinstance(meta, dict):
        return {"status": FAIL, "path": key, "reasons": ["meta 必须是对象"]}
    reasons = []
    ver = meta.get("schema_version")
    if ver != SCHEMA_VERSION:
        reasons.append("未知 schema_version：%r（只认 %s）" % (ver, SCHEMA_VERSION))
    if _bad_sha(meta.get("data_sha256")):
        reasons.append("data_sha256 不是 64 位十六进制")
    elif meta["data_sha256"] != sha256_file(p):
        reasons.append("data_sha256 与主文件不一致（meta 与读数脱钩）")
    for k in ("rest_sha", "edge_set_sha"):
        if _bad_sha(meta.get(k)):
            reasons.append("%s 不是 64 位十六进制" % k)
    if meta.get("unit") not in UNITS:
        reasons.append("unit 不在白名单 %s：%r" % (list(UNITS), meta.get("unit")))
    reasons.extend(_check_stat(meta.get("stat")))
    reasons.extend(_check_sample(meta.get("sample")))
    return {"status": FAIL if reasons else PASS, "path": key, "reasons": reasons}


def rest_and_edge_hashes(objs, arm) -> tuple:
    """在 Blender 里算两份身份指纹（rest 姿态 + 边集）。

    rest_sha：骨架 rest 矩阵（`bone.matrix_local`，与当前 pose 无关），按骨名排序，矩阵元素 6 位小数。
    edge_set_sha：被测对象各自的边索引（去掉方向），按 `对象:小-大` 排序后整体哈希。
    两处都只取「盘中真实几何」，取不到就让调用方报错，不用默认值兜。
    """
    if not objs:
        raise ValueError("rest_and_edge_hashes：没有被测对象，拒绝编造指纹")
    if arm is None:
        raise ValueError("rest_and_edge_hashes：没有骨架，拒绝编造 rest_sha")
    lines = []
    for b in sorted(arm.data.bones, key=lambda x: x.name):
        m = b.matrix_local
        lines.append(b.name + "|" + "|".join("%.6f" % v for row in m for v in row))
    rest_sha = sha256_bytes("\n".join(lines).encode("utf-8"))
    from core.mesh_scan import mesh_edges
    el = []
    for o in sorted(objs, key=lambda x: x.name):
        for a, b in mesh_edges(o.data):
            a, b = int(a), int(b)
            el.append("%s:%d-%d" % (o.name, min(a, b), max(a, b)))
    edge_set_sha = sha256_bytes("\n".join(sorted(el)).encode("utf-8"))
    return rest_sha, edge_set_sha