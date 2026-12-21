# -*- coding: utf-8 -*-
"""姿态/形变证据来源版本校验的单源规则（导出、离线检查、覆盖审计共用）。

规则：
  - SHA256 统一小写 64 位十六进制；大写不自动改写，明确报 uppercase_not_allowed；
  - 来源类型只接受 blend / glb（优先 source_kind，其次从 source_file 后缀推断）；
  - 缺失来源信息返回 missing，不得当成有效绑定。
"""
import re

_SHA256_LOWER = re.compile(r"[0-9a-f]{64}")
_KINDS = ("blend", "glb")


def sha256_problem(value):
    """合法返回 ''；否则返回 missing / not_string / bad_length / uppercase_not_allowed / non_hex。"""
    if value is None or value == "":
        return "missing"
    if not isinstance(value, str):
        return "not_string"
    if len(value) != 64:
        return "bad_length"
    if any("A" <= c <= "F" for c in value):
        return "uppercase_not_allowed"
    if not _SHA256_LOWER.fullmatch(value):
        return "non_hex"
    return ""


def is_valid_sha256(value):
    return sha256_problem(value) == ""


def version_kind(version):
    """证据来源类型：blend / glb；未知返回 ''。"""
    if not isinstance(version, dict):
        return ""
    k = str(version.get("source_kind") or "").lower()
    if k in _KINDS:
        return k
    f = str(version.get("source_file") or "").lower()
    for cand in _KINDS:
        if f.endswith("." + cand):
            return cand
    return ""


def version_issue(version):
    """整份 asset.version 的校验结果；合法返回 ''，否则返回具体问题码。"""
    if not isinstance(version, dict):
        return "missing"
    if not version.get("source_file"):
        return "source_file_missing"
    if version_kind(version) not in _KINDS:
        return "source_kind_unknown"
    return sha256_problem(version.get("source_sha256"))
