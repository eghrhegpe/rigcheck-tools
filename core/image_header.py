"""只读图像尺寸字段，不验证 CRC 或解码像素。"""
from struct import unpack_from


def png_dimensions(data):
    """PNG 的前 24 字节不足或尺寸前缀不合规时返回 None。"""
    if len(data) >= 24 and data[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR":
        w, h = unpack_from(">II", data, 16)
        if 0 < w < 2**31 and 0 < h < 2**31:
            return w, h
    return None


def pot_dimensions(w, h):
    """已知尺寸才判 2 的幂。"""
    if w > 0 and h > 0:
        return not (w & (w - 1) or h & (h - 1))
    return None


def pot_summary(states):
    """实测不合格优先；有未知或无样本就不能认证合规。"""
    counts = dict.fromkeys((True, False, None), 0)
    for state in states:
        counts[state] += 1
    return (False if counts[False] else True if counts[True] and not counts[None] else None), counts[None]
