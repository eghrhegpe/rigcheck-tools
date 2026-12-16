# -*- coding: utf-8 -*-
"""AO 烘焙的唯一实现：AO 节点 Distance → Emission → EMIT 烘图。

## 为什么要单一实现

同一段逻辑此前在 `bake_probe.py` 与 `ao_face_sample.py` 各存一份，参数已经漂出三处：
`bake.margin` 4 px vs 0、是否显式 `ao_node.inside/only_local`、`cycles.samples` 1 vs samples。
其中 margin 那一处直接解释了「T23 的掩膜比 UV 面积大」——那不是 UV 面积算错，是 4 像素外扩。

## 口径（Blender 手册，不是猜测）

- `ShaderNodeAmbientOcclusion.Distance` = 遮蔽射线最大长度，**场景单位**（本资产 1.0＝身高 1 m）。
- 该节点自带 `Samples`（半球射线数），与渲染采样无关；EMIT 烘焙时 `cycles.samples` 只影响
  texel 抖动，故固定 1。
- `bake.margin` = 沿 UV 岛边界**向外扩 N 像素**（不是 UV 分数）。
- `type='AO'` 烘焙的 reach 读 **World**；`read_factory_settings(use_empty=True)` 后
  `scene.world is None`，赋值会被静默跳过（本轮踩过：5 mm 与 500 mm 的 md5 逐位相同）。
  本模块统一建 World，且只走节点路径。

## 已知限制

两条路径（AO 烘焙类型 vs AO 节点→EMIT）在同一距离下**不等价**：30 mm/256² 实测均值
0.836 vs 0.816、逐 texel 相关 0.876、p95 差 0.388。报告里不得混用两套读数。
"""
import bpy
import numpy as np


def ensure_world(scene=None):
    """AO 相关设置的前提是场景里有 World；缺对象时赋值不会报错、只会静默失效。"""
    sc = scene or bpy.context.scene
    if sc.world is None:
        sc.world = bpy.data.worlds.new("aobake_world")
    return sc.world


def bake_ao(ob, res, samples, dist_m, path, *, margin=0, inside=False, only_local=False):
    """把 AO 烘进 `path`，返回 `[res,res]` 的 float 阵列（取 R 通道）。

    ob      目标对象（须已有 UV）
    res     贴图边长（像素）
    samples AO 节点半球射线数（1–16）
    dist_m  AO 射线最大长度，单位＝场景单位（米）；30 mm 写 0.03
    margin  岛边界外扩像素数（0＝不外扩；>0 会放大掩膜面积）
    """
    me = ob.data
    me.materials.clear()
    mat = bpy.data.materials.new("aobake")
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    ao_node = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao_node.inputs["Distance"].default_value = float(dist_m)
    ao_node.samples = max(1, min(16, int(samples)))
    ao_node.inside = bool(inside)
    ao_node.only_local = bool(only_local)
    tex = nt.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.new("aobake", res, res, alpha=False, float_buffer=False)
    tex.image = img

    nt.links.new(ao_node.outputs["AO"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    me.materials.append(mat)
    nt.nodes.active = tex

    sc = bpy.context.scene
    ensure_world(sc)
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 1          # AO 节点自己做半球采样，不再叠路径采样
    sc.cycles.seed = 0
    sc.render.bake.margin = int(margin)
    sc.render.bake.use_clear = True
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.bake(type="EMIT")

    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    return np.array(img.pixels[:], dtype=np.float32).reshape(res, res, 4)[..., 0]


def build_uv_mesh(name, vertices, faces, uv=None):
    """Create the AO probes’ Blender mesh with one UV layer in loop order."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], [tuple(face) for face in faces])
    mesh.validate()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    layer = mesh.uv_layers.new(name="UVMap")
    if uv is not None:
        for i, value in enumerate(uv):
            layer.data[i].uv = value
    mesh.update()
    return obj
