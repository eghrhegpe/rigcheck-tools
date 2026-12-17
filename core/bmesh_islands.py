"""core/bmesh_islands.py — bmesh 面连通岛 BFS（单源实现）。"""
from __future__ import annotations


def bm_face_islands(bm):
    """按边邻接把 bmesh 面分成连通岛，返回 face 列表的列表（遍历顺序稳定）。"""
    seen = set()
    out = []
    for f0 in bm.faces:
        if f0.index in seen:
            continue
        stack, faces = [f0], []
        seen.add(f0.index)
        while stack:
            f = stack.pop()
            faces.append(f)
            for e in f.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index)
                        stack.append(nf)
        out.append(faces)
    return out
