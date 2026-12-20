# -*- coding: utf-8 -*-
"""uv_regen.read_obj 的多边形回归（2026-12-18）。

缺陷：旧版只收三角面，四边面被静默丢弃 → Tripo 四边面主导的白模
（雪菜-休闲裙 v2-腰身带重试 28,638 面 = 三角 5,009 + 四边 23,629）
只读到 5,009 面，整条 UV 链在给 18% 的几何做图，且读数不报错。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.uv import uv_regen  # noqa: E402


def _write_obj(path, faces):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 0 0 1\n")
        for f in faces:
            fh.write("f %s\n" % " ".join(str(i + 1) for i in f))


def test_quad_faces_are_kept_not_dropped():
    with tempfile.TemporaryDirectory() as tmp:
        obj = os.path.join(tmp, "quad.obj")
        _write_obj(obj, [[0, 1, 2, 3], [0, 1, 4]])
        V, VT, F = uv_regen.read_obj(obj)
        assert len(V) == 5
        # 两个多边形 → 扇形三角化后 2 + 1 = 3 个三角
        assert len(F) == 3, "四边面/五边面被丢弃了：%d" % len(F)
        assert all(len(vs) == 3 for vs, _ in F)


def test_triangle_faces_unchanged():
    with tempfile.TemporaryDirectory() as tmp:
        obj = os.path.join(tmp, "tri.obj")
        _write_obj(obj, [[0, 1, 2], [0, 2, 3]])
        V, VT, F = uv_regen.read_obj(obj)
        assert len(F) == 2
        assert F[0][0] == [1, 2, 3]


def test_write_obj_without_vt_emits_no_vt_slash():
    """没有 vt 的面写纯 "f v v v"："v/0" 是非法 vt 索引（vt 从 1 起），
    Blender 导入会报错并可能只导进一部分面。"""
    with tempfile.TemporaryDirectory() as tmp:
        obj = os.path.join(tmp, "out.obj")
        uv_regen.write_obj(obj, [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                           [], [([1, 2, 3], [0, 0, 0])])
        text = open(obj, encoding="utf-8").read()
        assert "f 1 2 3" in text
        assert "/0" not in text


def test_negative_indices_are_resolved_against_current_counts():
    """OBJ 负索引相对当前已读顶点/vt 数（-1 = 最后一个）；不得原样进入面表。"""
    with tempfile.TemporaryDirectory() as tmp:
        obj = os.path.join(tmp, "neg.obj")
        with open(obj, "w", encoding="utf-8") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                     "vt 0 0\nvt 1 0\nvt 0 1\n"
                     "f -3/-3 -2/-2 -1/-1\n")
        V, VT, F = uv_regen.read_obj(obj)
        assert len(F) == 1
        assert F[0] == ([1, 2, 3], [1, 2, 3]), F

