"""skirt_experiment_identity.py — 实验身份门禁（第十轮 P0）

为什么要有（2026-12-14 裁决）：第九轮把「绑定可逆、统计器正确、身份可冻结」做成了能力，
但实验脚本仍在用「资产文件名 + 骨架签名」隐含地指代身份。权重身份一变，旧读数就不再可比，
而文件名不会变。这个模块把「身份」变成实验的硬前置条件：

    --require-identity 严格模式：缺字段 / null / 指纹格式坏 / 值不符 → IdentityError，
    整个实验标记 IDENTITY_REJECTED，不记为 PASS 也不记为 FAIL。

三条禁止（写进断言，不靠人记）：
  ① 不许自动从旧 baseline 补字段；
  ② 不许用骨架签名替代权重身份；
  ③ 不许为了对上而修改旧 lock。

字段分三类：文件级（asset_sha256）、结构级（skeleton/geometry/weight/binding_revision）、
工况级（driver_revision / follow_config_id / collision_mode / baseline_class / protocol_id / family_id）。
"""
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from proc_io import read_json  # noqa: E402
from paths_hash import sha256_file as _sha256_file  # noqa: E402

REQUIRED_KEYS = (
    "asset_sha256",
    "skeleton_identity",
    "geometry_identity",
    "weight_identity",
    "binding_revision",
    "driver_revision",
    "follow_config_id",
    "collision_mode",
    "baseline_class",
    "protocol_id",
    "family_id",
)

# 指纹格式：16 位小写 hex（identity 类）或 64 位小写 hex（sha256）
HEX16 = re.compile(r"^[0-9a-f]{16}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
FORMAT = {
    "asset_sha256": HEX64,
    "skeleton_identity": HEX16,
    "geometry_identity": HEX16,
    "weight_identity": HEX16,
    "binding_revision": HEX16,
    "driver_revision": re.compile(r"^bf-\d+$"),
    "collision_mode": re.compile(r"^(none|bone_follow_columns|capsule|full)$"),
    "baseline_class": re.compile(r"^(static_diagnostic|runtime)$"),
    "protocol_id": HEX16,
    "family_id": re.compile(r"^(hip_flexion|hip_abduction|combined_motion|abduct)$"),
}

# static 工况按协议必须是 static_diagnostic 且 follow_config_id=null；
# 非 static 必须是 runtime 且带 16 位配置指纹。这两条在这里也检查一遍，
# 避免「身份齐了但工况语义自相矛盾」被当成身份通过。
STATIC_MODES = ("static",)


class IdentityError(Exception):
    def __init__(self, code, key=None, detail=""):
        self.code = code
        self.key = key
        self.detail = detail
        msg = code + ((":" + key) if key else "") + ((" " + detail) if detail else "")
        super().__init__(msg)


def sha256_file(path):
    return _sha256_file(path)


def load_lock(path):
    d = read_json(Path(path))
    if d.get("schema") != "skirt_identity_lock/1":
        raise IdentityError("BAD_LOCK_SCHEMA", detail=str(d.get("schema")))
    return d


def expected_from_lock(lock, protocol_id, family_id, mode, driver_revision="bf-2",
                       collision_mode="none", follow_config_id=None):
    """从 lock 构造「应当是什么」。不含 protocol_id/family_id 的推导 —— 那由实验自己算。"""
    static = mode in STATIC_MODES
    return {
        "asset_sha256": lock["sha256"],
        "skeleton_identity": lock["skeleton_identity"],
        "geometry_identity": lock["geometry_identity"],
        "weight_identity": lock["weight_identity"],
        "binding_revision": lock["binding_revision"],
        "driver_revision": driver_revision,
        "follow_config_id": None if static else (follow_config_id or lock.get("follow_config_id")),
        "collision_mode": collision_mode,
        "baseline_class": "static_diagnostic" if static else "runtime",
        "protocol_id": protocol_id,
        "family_id": family_id,
    }


def validate_identity(expected, actual, keys=REQUIRED_KEYS):
    """严格比对。返回 None；任何问题抛 IdentityError（带机器可读 code）。"""
    for key in keys:
        if key not in actual:
            raise IdentityError("MISSING_IDENTITY", key)
        val = actual[key]
        # follow_config_id 在 static 工况合法为 null，其余字段不许 null
        if val is None:
            if key == "follow_config_id" and expected.get("baseline_class") == "static_diagnostic":
                continue
            raise IdentityError("NULL_IDENTITY", key)
        fmt = FORMAT.get(key)
        if fmt is not None and isinstance(val, str) and not fmt.match(val):
            raise IdentityError("BAD_IDENTITY_FORMAT", key, val)
        if key not in expected:
            raise IdentityError("MISSING_EXPECTED", key)
        if expected[key] is None:
            # 期望值为 null 时只允许同为 null（static 的 follow_config_id）
            if val is not None:
                raise IdentityError("UNEXPECTED_IDENTITY", key, str(val))
            continue
        if val != expected[key]:
            raise IdentityError("IDENTITY_MISMATCH", key, "%r != %r" % (val, expected[key]))
    check_coherence(actual)
    return None


def check_coherence(actual):
    """工况语义自洽：static ⇔ follow_config_id=null ⇔ baseline_class=static_diagnostic。"""
    static = actual.get("baseline_class") == "static_diagnostic"
    has_cfg = actual.get("follow_config_id") is not None
    if static and has_cfg:
        raise IdentityError("INCOHERENT_CASE", "follow_config_id", "static 工况不许带配置指纹")
    if (not static) and (not has_cfg):
        raise IdentityError("INCOHERENT_CASE", "follow_config_id", "runtime 工况必须带配置指纹")
    if actual.get("family_id") == "hip_abduction" and actual.get("motion_axis") == "world_y":
        # world_y 对右腿是内收，第十轮起不允许再作为外展族身份
        raise IdentityError("MOTION_IDENTITY_INVALID", "motion_axis", "hip_abduction 不得用 world_y")


def verdict(records):
    """把逐格结果汇总成一个判定。IDENTITY_REJECTED 优先级最高。"""
    if not records:
        return "UNVERIFIED"
    if any(r.get("status") == "IDENTITY_REJECTED" for r in records):
        return "IDENTITY_REJECTED"
    return "MEASURED"


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]