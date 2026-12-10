"""蒙皮求值唯一实现：`evald`（世界坐标顶点列表）/ `evald_full`（+ 三角面索引）。

为什么要单列：这两个函数曾被 13 个脚本各写一遍（有的叫 `evald`、有的叫 `evl`），
任何一次口径改动（要不要 `to_mesh_clear`、拿 `matrix_world` 还是 `matrix_basis`）
都得改 13 处，漏一处的症状是"图对了读数不对"。

约定：
  - 返回的是**世界坐标**，调用方不要再乘一次矩阵；
  - 必须先 `to_mesh_clear()` 再 return，否则 evaluated mesh 泄漏（长循环跑几百帧会吃满内存）；
  - 只吃 Object，不吃 collection；多件请逐个调用。
"""
import bpy


def evald(o):
    """当前帧的蒙皮结果：世界坐标顶点列表（Vector 的 list）。"""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    ev.to_mesh_clear()
    return vs


def evald_full(o):
    """同 `evald`，外加三角面索引：返回 (vs, tris)，tris 为 (i, j, k) 三元组列表。"""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    ev.to_mesh_clear()
    return vs, tris
