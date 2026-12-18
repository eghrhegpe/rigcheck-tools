"""蒙皮求值唯一实现：`evald`（世界坐标顶点列表）/ `evald_full`（+ 三角面索引）。

为什么要单列：这两个函数曾被 13 个脚本各写一遍（有的叫 `evald`、有的叫 `evl`），
任何一次口径改动（要不要 `to_mesh_clear`、拿 `matrix_world` 还是 `matrix_basis`）
都得改 13 处，漏一处的症状是"图对了读数不对"。

约定：
  - 返回的是**世界坐标**，调用方不要再乘一次矩阵；
  - 必须先 `to_mesh_clear()` 再 return，否则 evaluated mesh 泄漏（长循环跑几百帧会吃满内存）；
  - 只吃 Object，不吃 collection；多件请逐个调用。
"""


def evald(o):
    """当前帧的蒙皮结果：世界坐标顶点列表（Vector 的 list）。"""
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    ev.to_mesh_clear()
    return vs


def evald_full(o):
    """同 `evald`，外加三角面索引：返回 (vs, tris)，tris 为 (i, j, k) 三元组列表。"""
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    ev.to_mesh_clear()
    return vs, tris


def frame_evald(scene, o, frame):
    """切帧 → view_layer.update → 当前帧 `evald` 世界坐标快照（逐帧图形/布料读数共用）。"""
    import bpy
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    return evald(o)


def vert_array(o, world=True):
    """顶点快照 → float64 ndarray (N,3)。

    `world=True` 用世界坐标（多数脚本要的是这个）；`world=False` 用物体局部坐标
    （只比较同一件自身形变时才该用，混进来会静默换单位）。
    精度：float64，与 `evald` 的 Vector 逐位一致（Vector 内部 float32，转 float64 不引入误差）。
    """
    import bpy
    import numpy as np
    if world:
        return np.array([tuple(v) for v in evald(o)], dtype=np.float64)
    # 局部坐标直接读 evaluated mesh，不做「世界坐标再乘逆矩阵」——那会多一次 float32 舍入
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    arr = np.array([tuple(v.co) for v in me.vertices], dtype=np.float64)
    ev.to_mesh_clear()
    return arr


def vert_map(objs, world=True):
    """多件快照：{物体名: ndarray}。顺序按传入顺序，不排序——`snap` 老实现也是这个语义。"""
    return {m.name: vert_array(m, world=world) for m in objs}


def vert_array32(o):
    """局部坐标 **float32** 快照（N,3）——与 `vert_array(world=False)` 只差精度。

    为什么要留一份 float32：`pose_sweep._co` 与 `bind_audit._co` 下游全是 float32 阈值判定，
    换成 float64 会把"刚好卡在阈值上"的读数挪一点点，读数表就整片要重标。
    """
    import bpy
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    a = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", a)
    ev.to_mesh_clear()
    return a.reshape(-1, 3)


def eval_mesh_world_array(me, matrix_world):
    """已取到 evaluated mesh 的调用方复用的世界坐标 ndarray 读取（float64, (N,3)）。

    逐字保留原 `foreach_get("co") → co.reshape(-1,3) @ M[:3,:3].T + M[:3,3]` 路径；
    与 `vert_array` 的 mathutils 逐顶点乘不是同一条舍入路径，需要旧读数的调用方用这里。
    """
    import numpy as np
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    M = np.array(matrix_world, dtype=np.float64)
    return co @ M[:3, :3].T + M[:3, 3]


def world_co32(o):
    """世界坐标 **float32 起点** 的 float64 副本（N,3）。

    与 `vert_array(world=True)` 数学等价但舍入路径不同：这里先在局部 float32 上取值，
    再手工乘 matrix_world；`vert_array` 走的是 Blender 内部已算好的世界 Vector。
    下游全是 float32 阈值判定，换路径会把读数挪一点点（§二十.136 前的 `_co` 就是这个语义），
    故两路并存，不可互相替代。
    """
    import numpy as _np
    P = vert_array32(o).astype(_np.float64)
    M = _np.array(o.matrix_world)
    return P @ M[:3, :3].T + M[:3, 3]


def sample_world(o, n=120):
    """抽稀采样：世界坐标下等步长取 ~n 个顶点（(N',3) float64）。

    `papers/part_sweep` 与 `response_probe` 都是"抽 120 个点看轮廓/响应"，
    步长 `max(1, n//120)`——**先算步长再按整数下标取**，不是随机、也不是等分点。
    """
    import bpy
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    mw = ev.matrix_world
    k = len(ev.data.vertices)
    step = max(1, k // n)
    return np.array([[*(mw @ ev.data.vertices[i].co)] for i in range(0, k, step)])


def rest_world_array(o):
    """rest（未变形）顶点的**世界坐标**快照 → float64 (N,3)。

    与 `vert_array` 的区别：不碰 depsgraph、不读 evaluated mesh——读 `o.data.vertices` 原样顶点
    再乘 `o.matrix_world`。多个脚本各抄过一遍 `np.array([[*(Mw @ v.co)][:3] for v in me.vertices])`。
    逐元素与那行字面量同算法（mathutils 内 float32 乘、随后转 float64），所以 maxΔ=0；
    换成 `xform(matrix_world, rest_coords(o))`（float64 乘）会引入 ~1e-7 相对差，读数表要重标，故不那样写。
    """
    import numpy as np
    return np.array([[*(o.matrix_world @ v.co)][:3] for v in o.data.vertices], dtype=np.float64)
