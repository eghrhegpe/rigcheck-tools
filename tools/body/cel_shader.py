# -*- coding: utf-8 -*-
"""tools/body/cel_shader.py — 通用 cel 材质（四阶硬色阶 + rim；hair 三件套默认关）

为什么存在（docs/1108 T6）：迭代期需要「看得见色块分区与明暗结构」的预览图。
默认 EEVEE 一张 1024 只要 ~20s（本批 1 材质件），快不是目的；目的是把中间调压成
可数的色阶，让「这块是不是同一件」「肩肘的转折在哪」一眼能判。

来源：`docs/1149` 的五件套原型（`_rigcheck/.work/unicorn_bind_4k_2026-12-07/scripts/hair_npr_shader.py`，
只在独角兽头发上验证过）。本文件只留**通用层**：
  1. Diffuse(base) → ShaderToRGB → ColorRamp(CONSTANT) 四阶；
  2. LayerWeight(0.30) → EASE ramp → SCREEN 0.55（边缘 rim）。
`hair=True` 才追加原型的 Z 渐变 / 竖丝暗线 / 天使环——这三件是头发专用，套到衣服/皮肤上
会出现莫名的纵向渐变和腰带状高光（1149 的边界）。

两条硬约束：
- **只在内存改材质**：新建材质塞进 `mesh.materials[i]`，不写回 .blend。调用方渲完即弃；
  任何 `save_mainfile` 都会把预览色洗进源件（T6 红线）。
- **不判验收**：cel 改的是跨视图配色与轮廓内明暗，`view_selfcheck` 的 C6 会把它当缺陷；
  所以 `run.py shots --cel` 整体跳过自检，产物 manifest 写 `acceptance=false`。
"""
# path bootstrap: repo root + script dir (moved into tools/body)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
try:                                  # 纯判据（归一化/四阶）要能在系统 python 里单测
    import bpy
except ImportError:                   # pragma: no cover
    bpy = None


_STEP_FACTORS = (0.22, 0.42, 0.70, 1.00)   # 四阶：暗部→亮部（按材质基色缩放）
_STEP_POS = (0.12, 0.38, 0.64, 0.84)       # 与 1149 同位置，便于跨件比较


def _srgb_base(mat):
    """取材质基色：优先 Principled 的 Base Color 默认值（未接贴图），否则 viewport 色。

    贴图件拿不到「平均色」——这里不读贴图（迭代预览要快，也不想把 texel 语义混进来）。
    取到的颜色**先归一化到 0.58 中调**：glTF 导入的 baseColorFactor 多半是白/近白，
    原样用会把四阶全挤进最亮一档（实测渲出接近纯白，色阶看不见）。归一化只保色相，
    不承诺颜色准确——cel 是结构预览，不是配色裁定。

    取不到就回中性灰，至少保证四阶有对比。
    """
    v = None
    if mat is not None:
        if mat.use_nodes and mat.node_tree:
            for n in mat.node_tree.nodes:
                if n.type == "BSDF_PRINCIPLED":
                    s = n.inputs.get("Base Color")
                    if s is not None and not s.is_linked:
                        cand = tuple(float(x) for x in s.default_value)[:3]
                        if max(cand) > 0.02:
                            v = cand
                    break
        if v is None:
            cand = tuple(float(x) for x in mat.diffuse_color)[:3]
            if max(cand) > 0.02:
                v = cand
    if v is None:
        v = (0.76, 0.78, 0.82)
    return _norm_base(v)


def _norm_base(v):
    """基色 → 0.58 中调（只保色相，不承诺颜色准确）；None 走中性灰。"""
    if v is None:
        v = (0.76, 0.78, 0.82)
    mx = max(v) or 1.0
    return tuple(min(1.0, float(c) / mx * 0.58) for c in v)


def _steps(base):
    return [tuple(max(0.02, min(1.0, c * f)) for c in base) + (1.0,)
            for f in _STEP_FACTORS]


def _ramp(nt, name="ramp"):
    n = nt.nodes.new("ShaderNodeValToRGB")
    n.color_ramp.interpolation = "CONSTANT"
    return n


def _mix(nt, blend, fac):
    n = nt.nodes.new("ShaderNodeMixRGB")
    n.blend_type = blend
    n.inputs["Fac"].default_value = fac
    return n


def _separate(nt, coord, socket):
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(coord.outputs[socket], sep.inputs["Vector"])
    return sep


def _hair_layer(nt, color_socket, base, lw):
    """1149 的 hair 三件套：Z 渐变（根深梢浅）+ 竖丝暗线 + 天使环。

    坐标用 **Generated**（0–1 按各自包围盒归一），不写死 0.54–0.99 这类资产尺度——
    原型是独角兽头的实测值，换件就失配。
    """
    coord = nt.nodes.new("ShaderNodeTexCoord")

    # 1) Z 渐变：根暗梢亮（Multiply）
    sep = _separate(nt, coord, "Generated")
    zr = _ramp(nt)
    zr.color_ramp.interpolation = "EASE"
    e = zr.color_ramp.elements
    e[0].position, e[0].color = 0.0, tuple(c * 0.5 for c in base) + (1.0,)
    e[1].position, e[1].color = 1.0, (1.0, 1.0, 1.0, 1.0)
    nt.links.new(sep.outputs["Z"], zr.inputs["Fac"])
    m1 = _mix(nt, "MULTIPLY", 1.0)
    nt.links.new(color_socket, m1.inputs["Color1"])
    nt.links.new(zr.outputs["Color"], m1.inputs["Color2"])

    # 2) 竖丝暗线：atan2(X,Y)*44 → sin → 0.5+0.5 → EASE ramp（Multiply 0.75）
    osep = _separate(nt, coord, "Object")
    th = nt.nodes.new("ShaderNodeMath")
    th.operation = "ARCTAN2"
    nt.links.new(osep.outputs["X"], th.inputs[0])
    nt.links.new(osep.outputs["Y"], th.inputs[1])
    k = nt.nodes.new("ShaderNodeMath")
    k.operation = "MULTIPLY"
    k.inputs[1].default_value = 44.0
    nt.links.new(th.outputs[0], k.inputs[0])
    sn = nt.nodes.new("ShaderNodeMath")
    sn.operation = "SINE"
    nt.links.new(k.outputs[0], sn.inputs[0])
    half = nt.nodes.new("ShaderNodeMath")
    half.operation = "MULTIPLY"
    half.inputs[1].default_value = 0.5
    nt.links.new(sn.outputs[0], half.inputs[0])
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    add.inputs[1].default_value = 0.5
    nt.links.new(half.outputs[0], add.inputs[0])
    lr = _ramp(nt)
    lr.color_ramp.interpolation = "EASE"
    le = lr.color_ramp.elements
    le[0].position, le[0].color = 0.0, tuple(c * 0.62 for c in base) + (1.0,)
    le[1].position, le[1].color = 0.30, (1.0, 1.0, 1.0, 1.0)
    nt.links.new(add.outputs[0], lr.inputs["Fac"])
    m2 = _mix(nt, "MULTIPLY", 0.75)
    nt.links.new(m1.outputs["Color"], m2.inputs["Color1"])
    nt.links.new(lr.outputs["Color"], m2.inputs["Color2"])

    # 3) 天使环：Facing∈[0.42,0.66] ∧ Z∈[0.76,0.93] → SCREEN 0.85
    rng = []
    for lo, hi, src in ((0.42, 0.66, lw.outputs["Facing"]), (0.76, 0.93, sep.outputs["Z"])):
        a = nt.nodes.new("ShaderNodeMath")
        a.operation = "GREATER_THAN"
        a.inputs[1].default_value = lo
        nt.links.new(src, a.inputs[0])
        b = nt.nodes.new("ShaderNodeMath")
        b.operation = "LESS_THAN"
        b.inputs[1].default_value = hi
        nt.links.new(src, b.inputs[0])
        both = nt.nodes.new("ShaderNodeMath")
        both.operation = "MULTIPLY"
        nt.links.new(a.outputs[0], both.inputs[0])
        nt.links.new(b.outputs[0], both.inputs[1])
        rng.append(both)
    both2 = nt.nodes.new("ShaderNodeMath")
    both2.operation = "MULTIPLY"
    nt.links.new(rng[0].outputs[0], both2.inputs[0])
    nt.links.new(rng[1].outputs[0], both2.inputs[1])
    ring = nt.nodes.new("ShaderNodeMixRGB")
    ring.blend_type = "SCREEN"
    nt.links.new(both2.outputs[0], ring.inputs["Fac"])
    nt.links.new(m2.outputs["Color"], ring.inputs["Color1"])
    ring.inputs["Color2"].default_value = (0.98, 0.99, 1.0, 1.0)
    return ring.outputs["Color"]


def build_material(src_mat=None, hair=False, name="cel"):
    """建一份 cel 材质（Emission 输出，不带贴图采样）。"""
    base = _srgb_base(src_mat)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0

    # 纯 Diffuse：Principled 的镜面会把色阶抹成一条光滑高光（实测腿部反光穿透四阶）
    bsdf = nt.nodes.new("ShaderNodeBsdfDiffuse")
    bsdf.inputs["Color"].default_value = tuple(base) + (1.0,)
    bsdf.inputs["Roughness"].default_value = 1.0

    s2rgb = nt.nodes.new("ShaderNodeShaderToRGB")
    nt.links.new(bsdf.outputs[0], s2rgb.inputs[0])

    ramp = _ramp(nt)
    nt.links.new(s2rgb.outputs["Color"], ramp.inputs["Fac"])
    elems = ramp.color_ramp.elements
    for i, (pos, col) in enumerate(zip(_STEP_POS, _steps(base))):
        e = elems[i] if i < len(elems) else elems.new(pos)
        e.position, e.color = pos, col

    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.30

    color = ramp.outputs["Color"]
    if hair:
        color = _hair_layer(nt, color, base, lw)

    # rim：Facing 0.62–0.86 亮边，SCREEN 0.55
    rr = _ramp(nt)
    rr.color_ramp.interpolation = "EASE"
    e0, e1 = rr.color_ramp.elements
    e0.position, e0.color = 0.90, (0, 0, 0, 1)
    e1.position, e1.color = 0.99, (0.85, 0.92, 1.0, 1.0)
    nt.links.new(lw.outputs["Facing"], rr.inputs["Fac"])
    mr = _mix(nt, "SCREEN", 0.55)
    nt.links.new(color, mr.inputs["Color1"])
    nt.links.new(rr.outputs["Color"], mr.inputs["Color2"])

    nt.links.new(mr.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    return m


def apply(objects, hair=False):
    """把 cel 材质覆盖到这些网格的每个材质槽（只改内存，不落盘）。返回材质数。"""
    cache = {}

    def mat_for(src):
        key = (src.name if src is not None else "", hair)
        if key not in cache:
            cache[key] = build_material(src, hair=hair,
                                        name="cel_%s%s" % (src.name if src else "none",
                                                          "_hair" if hair else ""))
        return cache[key]

    for ob in objects:
        me = ob.data
        if not len(me.materials):
            me.materials.append(mat_for(None))
            continue
        for i, src in enumerate(list(me.materials)):
            me.materials[i] = mat_for(src)
    return len(cache)
