# AI生成
"""glb_uv_peek.py — GLB 侧 UV/贴图检查（uv_peek 的 GLB 分身, 2026-11-29）.

用法: python _rigcheck/glb_uv_peek.py x.glb [--json 读数.json] [--uvmap 分色图.png [--uvmap-size 1024]]
背景: 四边面智能UV路线与三角面拆件路线的最终交付件都是 GLB，uv_peek 只吃 OBJ 文本；
两条路线做差异化对比时需要同一口径的读数。指标与判读阈值沿用 uv_peek，另加：
- uv_islands: UV 连通岛数（>200 → 不做岛选/反投, AGENTS 岛数闸门）
- texel 密度: px/m 中位数 + p10/p90（离散度大 = 拉伸不均, 贴图糊/过密并存）
- textures: 张数 × 尺寸 → 总 texel（显存/加载成本, 103 张 vs 4 张的直观读数）

纯 Python 无依赖 (json + struct 直读 GLB), 与 uv_peek 判读口径一致。

**本工具回答三问，别把它们混成一个「UV 分」**（页面呈现见 defect_viewer UV 页）：
1. **归属**：有没有 UV、几套材质、贴图落单图集还是逐件小图（vt / materials / textures / tex_desc）
   → 决定进不进得了贴图阶段、引擎侧几个 draw call。
2. **方法**：岛数 vs UV_ISLAND_GATE → 只决定「能不能用采样型取色」，不决定好坏（>200 走结构型平涂，602 实证）。
3. **观感**：岛级 texel 密度 median / worst 岛 + 其世界坐标 / spread_x / degenerate_tri
   → 决定「哪里会糊、改哪、写不写 known_limits」。阈值见 rigcheck_util（REV 2026-12-01b 起按真尺寸重定）。

REV 变更史：2026-12-01a 修 JPEG SOF 偏移（旧读法把「分量数<<8|首分量id」当宽，RGB 恒 769）；
2026-12-01b 密度阈值/判词在新尺子上重定。旧 rev 的读数不可与新读数横比。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import riglib
import sys, os, json, struct, math

from core import glbchunk  # noqa: E402  （容器+accessor 唯一实现，R9-F5/R16-F7）
import rigcheck_util  # noqa: E402  （sys.path 已含本目录：UTF-8 stdio 兜底）
from core.image_header import png_dimensions, pot_dimensions, pot_summary  # noqa: E402
from mesh.mesh_topo import lazy_union_find  # noqa: E402  UV 岛并查集（角键惰性建根）
from proc_io import write_json  # noqa: E402

rigcheck_util.ensure_utf8_stdio()

# 读数指纹：改解析/改判据必须 +1（viewer 与 doctor 据此判「重导过没重固化」，同 overlay 的 tool_version 口径）
# 2026-12-01a: JPEG SOF 偏移修正（旧版把「分量数<<8|首分量id」读成宽=769）→ tex_desc / texel 密度 / total_texels 全重算
# 2026-12-01b: 判词拆成三问（方法/观感/成本）+ 会糊改按**面积**判 + 阈值收进 rigcheck_util → 旧 rev 读数不可横比
from core.uv_peek_rev import REV  # noqa: E402  单一实现在 core（基础设施 docgen 也要读）


def load_glb(path):
    return riglib.load_glb_or_exit(path)


# JPEG SOF0..SOF15（单色/逐行/渐进都算），但要剔掉夹在中间的 DHT(C4)/JPG(C8)/DAC(CC)
SOF_MARKERS = set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def image_size(blob):
    """贴图字节 → (宽, 高)；解不出回 (0, 0)。PNG 取 IHDR，JPEG 取第一个 SOF 段。

    JPEG SOF 段布局：`FF Cx | 段长(2) | precision(1) | **高(2) @ i+5** | **宽(2) @ i+7** | 分量数(1) @ i+9 | 分量表…`
    ⚠️ 2026-12-01 修：原版在 `i+7` 连读两个 u16 当 (h, w)——第一个数其实是**宽**，第二个数落到
    「分量数<<8 | 首分量 id」。RGB JPEG 恒为 `0x0301` = **769**，于是三分量贴图全报成「769 宽」，
    真高整个丢掉（docs/139 的 texel 普查表即在此错尺子下出）。密度用 `sqrt(uva*tw*th/p3a)`，
    方图按 sqrt(769/真宽) 系统性低估（4096² → ×0.433），小图方向不定。单测见 test_image_size.py。
    """
    if blob[:3] == b"\xff\xd8\xff":
        i = 2
        while i + 9 < len(blob):
            if blob[i] != 0xFF:            # 不在 marker 上，逐字节找
                i += 1
                continue
            m = blob[i + 1]
            if m in (0x00, 0xFF):          # 填充字节 / 熵数据里的假 marker
                i += 1
                continue
            if m in SOF_MARKERS:
                h, w = struct.unpack_from(">HH", blob, i + 5)
                return int(w), int(h)
            if m == 0xD8 or 0xD0 <= m <= 0xD9:   # SOI / RSTn / EOI：无长度字段
                i += 2
                continue
            seg = struct.unpack_from(">H", blob, i + 2)[0]
            i += 2 + (seg if seg >= 2 else 2)    # 畸形长度也要前进，否则死循环
    return png_dimensions(blob) or (0, 0)


def acc(js, binb, i):
    """accessor → 扁平数值序列（原实现语义：uv/pos/索引按标量下标读）。

    R16-F7：实现收进 glbchunk.read_accessor（带 byteStride 对齐与 sparse 检测，
    修复原版格式表缺 5122(h) 与漏 stride 的隐患）。sparse 在此视为空。
    """
    rows = glbchunk.read_accessor(js, binb, i)
    if rows is None:
        return []
    return [x for row in rows for x in row]


def _rel_to_root(p):
    """落盘路径一律写「仓库相对」（AGENTS 硬规矩：绝对路径换机即废，docs/183 遗留项）。"""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap = os.path.abspath(p)
    return ap[len(root) + 1:].replace("\\", "/") if ap.startswith(root) else p


def write_png(path, w, h, rgb):
    """bytearray(RGB) → PNG（stdlib zlib，无第三方依赖）。"""
    import zlib
    raw = b"".join(b"\x00" + bytes(rgb[y * w * 3:(y + 1) * w * 3]) for y in range(h))

    def chunk(typ, data):
        return (struct.pack(">I", len(data)) + typ + data
                + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def draw_uvmap(path, tris_uv, root_of, isl_color, size=1024):
    """UV 岛分色图：逐岛按密度档平涂（**真岛，不是网格连通块**，docs/139 五轮 / docs/165）。

    tris_uv: [(u0,v0,u1,v1,u2,v2, uvid), ...]；root_of(uvid)→岛根；isl_color[root]→(r,g,b)。
    纯 Python 扫描线填充；成本 = 覆盖像素总数（岛铺满 0~1 单位方 ≈ size² 次内测试算），与面数弱相关。
    """
    W = H = size
    buf = bytearray(b"\x0b\x0d\x10") * (W * H)          # 底色：岛间隙
    for u0, v0, u1, v1, u2, v2, ia in tris_uv:
        col = isl_color.get(root_of(ia))
        if col is None:
            continue
        xs = (u0 * W, u1 * W, u2 * W)
        ys = ((1.0 - v0) * H, (1.0 - v1) * H, (1.0 - v2) * H)   # UV 原点在左下，图像 y 向下
        x_lo, x_hi = max(0, int(min(xs)) - 1), min(W, int(max(xs)) + 2)
        y_lo, y_hi = max(0, int(min(ys)) - 1), min(H, int(max(ys)) + 2)
        if x_hi <= x_lo or y_hi <= y_lo:
            continue
        ax, ay = u0 * W, (1.0 - v0) * H
        bx, by = u1 * W, (1.0 - v1) * H
        cx, cy = u2 * W, (1.0 - v2) * H
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-9:
            continue
        for py in range(y_lo, y_hi):
            row = py * W
            for px in range(x_lo, x_hi):
                s = ((by - cy) * (px + 0.5 - cx) + (cx - bx) * (py + 0.5 - cy)) / d
                t = ((cy - ay) * (px + 0.5 - cx) + (ax - cx) * (py + 0.5 - cy)) / d
                if s < 0 or t < 0 or s + t > 1:
                    continue
                o = (row + px) * 3
                buf[o] = col[0]; buf[o + 1] = col[1]; buf[o + 2] = col[2]
    return write_png(path, W, H, buf)


def grade(m):
    """三问各自的判词 + 机器码（REV 2026-12-01b 起，取代旧的一句话 verdict）。

    **为什么要拆**：旧 verdict 只由「岛数>200」一个条件决定，存量 16 份读数 100% 输出同一句
    「岛数超标 → 只可结构型平涂, 禁采样型取色」——页面上等于零信息，而且它对**已经带着生成端贴图的交付件**
    喊「禁采样」，是一件我们根本不做的事（贴图由生成端/G2 网页贴图 提供，本地不取色）。三问各管一个决定，互不覆盖：

      method  = 岛数 vs 闸门 → 只回答「本地能不能采样取色」，不评价好坏；
      quality = 会糊岛的**面积**（不是岛数）→ 回答「观感要不要修 / 写不写 known_limits」；
      cost    = 材质数 + 贴图字节 + 2 的幂 → 回答「引擎侧付的是 draw call 还是显存」。

    m 用字典传，字段缺省即不判该轨（白模/零贴图件走这里）。
    返回的 `verdict` 是三行合成串（人读），`verdict_code` 是最严重一轨（页面着色/排序用）。
    """
    out = {}

    # —— 问一：归属与方法（岛数）——
    if m.get("vt", 0) == 0:
        out["method"], out["method_code"] = "零 UV → 当前件无 UV 可采样；G2 贴图：单网格走网页 Smart UV（G2 网页 UV，Save 后导出），拆分件走拆分补全→网页贴图（G2 拆分→补全→网页贴图；602/730）", "NO_UV"
    elif m["islands"] > rigcheck_util.UV_ISLAND_GATE:
        out["method"], out["method_code"] = (
            f"岛数 {m['islands']} > {rigcheck_util.UV_ISLAND_GATE}：本地采样型取色（立绘投影/岛均值/反投烘）禁做"
            "（602 四条全灭）；结构型逐岛平涂与直接用生成端贴图不受限", "SAMPLE_FORBIDDEN")
    else:
        out["method"], out["method_code"] = f"岛数 {m['islands']} ≤ {rigcheck_util.UV_ISLAND_GATE}：采样型取色可用", "SAMPLE_OK"

    # —— 问二：观感（会糊面积优先于岛数）——
    unread = m.get("unknown_size_textures", 0)
    if unread and not m.get("blur_n"):
        out["quality"], out["quality_code"] = (
            f"{unread} 条纹理尺寸未验证，不能据已知子集断言整体清晰度", "IMAGE_SIZE_UNKNOWN")
    elif m.get("total_texels"):
        bn, bp = m.get("blur_n", 0), m.get("blur_area_pct", 0.0)
        wm, worst = m.get("worst_major"), m.get("isl_worst")
        if bn == 0:
            out["quality"], out["quality_code"] = (
                f"无 <{rigcheck_util.UV_BLUR_PX_PER_M}px/m 岛（岛级 median {m.get('isl_median')}、最糊 {worst}）→ 观感过", "OK")
        elif (bp or 0) >= rigcheck_util.UV_MAJOR_ISLAND_AREA_PCT or (wm and wm < rigcheck_util.UV_BLUR_PX_PER_M):
            out["quality"], out["quality_code"] = (
                f"大面积会糊：低密度岛合计占表面 {bp:.1f}%、大岛最糊 {wm}px/m（median {m.get('isl_median')}）"
                f" → 该部位扩 UV 或写 known_limits", "BLUR_MAJOR")
        else:
            out["quality"], out["quality_code"] = (
                f"{bn} 个小岛 <{rigcheck_util.UV_BLUR_PX_PER_M}px/m，但合计仅占表面 {bp:.2f}%"
                f"（大岛最糊 {wm}px/m）→ 碎贴片代价，观感可不修、留档", "BLUR_MINOR")
        if m.get("spread_x", 0) > rigcheck_util.UV_SPREAD_X_WARN and out["quality_code"] != "BLUR_MAJOR":
            out["quality"] += f"；极差 {m['spread_x']}× >{rigcheck_util.UV_SPREAD_X_WARN} → 局部糊/过密并存，反投不可"
    else:
        out["quality"], out["quality_code"] = "无贴图 → 密度不可算（贴图由生成端 / G2 网页贴图 G2 网页贴图 提供，602）", "NO_TEX"

    # —— 问三：成本（draw call vs 显存，两笔分开说）——
    nm, tex = m.get("materials", 0), m.get("total_texels", 0)
    vram = tex * 4 / 1e6  # RGBA8 解码后占显存，1 texel = 4 B（JPEG/PNG 只省包体与带宽，不省显存）
    bits = [f"{tex / 1e6:.1f}M texel ≈ {vram:.0f} MB 显存(RGBA8)" if tex else "无已知贴图尺寸" if unread else "无贴图"]
    if nm > rigcheck_util.UV_DRAWCALL_BAD:
        bits.append(f"{nm} 材质 ≈ {nm} draw call → 严重碎片化")
        out["cost_code"] = "DRAWCALL_BAD"
    elif nm > rigcheck_util.UV_DRAWCALL_WARN:
        bits.append(f"{nm} 材质 ≈ {nm} draw call → 偏高，考虑合图集")
        out["cost_code"] = "DRAWCALL_WARN"
    else:
        bits.append(f"{nm} 材质" + ("（单图集 ✓）" if nm <= 1 else ""))
        out["cost_code"] = "OK"
    if unread:
        bits.append(f"{unread} 条纹理尺寸未验证；成本仅计已读尺寸")
        if out["cost_code"] == "OK":
            out["cost_code"] = "IMAGE_SIZE_UNKNOWN"
    if m.get("pot_ok") is False:
        bits.append("⚠ 实测边长不符合项目的 2 的幂尺寸要求")
        out["cost_code"] = "NON_POT"
    out["cost"], out["vram_mb"] = " · ".join(bits), round(vram, 1)

    order = ["NO_UV", "BLUR_MAJOR", "NON_POT", "DRAWCALL_BAD", "DRAWCALL_WARN", "IMAGE_SIZE_UNKNOWN", "BLUR_MINOR"]
    # 方法轨（岛数）与 NO_TEX 不进主判词：它们是「能不能本地取色」与「贴图还没来」两种状态，不是缺陷。
    # SPREAD（极差 >3×）同样**故意不进排序**——16 份真读数极差全在 6.9~11.7×，一旦当红线就又变成
    # 人人相同的常量（旧 verdict 的病因）。它只作为观感轨的一句说明保留。
    # 实测依据（REV 2026-12-01b）：8 件在册资产的低密度岛合计占表面最多 0.081%。
    codes = [out["quality_code"], out["cost_code"]]
    if out["method_code"] == "NO_UV":
        codes.insert(0, "NO_UV")
    prim = next((c for c in order if c in codes), "PASS")
    out["verdict_code"] = prim
    out["verdict"] = {"PASS": "PASS（观感与成本无红线；取色方法见「①方法」）",
                      "BLUR_MINOR": "PASS（仅碎贴片低密度，占表面 <0.5%，观感可不修）",
                      "BLUR_MAJOR": "PASS_WITH_LIMITS（大面积会糊，须扩 UV 或写 known_limits）",
                      "NON_POT": "PASS_WITH_LIMITS（实测贴图边长非 2 的幂）",
                      "IMAGE_SIZE_UNKNOWN": "PASS_WITH_LIMITS（贴图尺寸未验证，不代表非 2 的幂）",
                      "DRAWCALL_WARN": "PASS_WITH_LIMITS（材质数偏高，建议合图集）",
                      "DRAWCALL_BAD": "PASS_WITH_LIMITS（材质严重碎片化，引擎侧 draw call 超标）",
                      "NO_UV": "BLOCKED（零 UV：当前件无 UV 可采样，先补 UV 再贴图）"}[prim]
    return out


def main(path, json_out=None, uvmap_out=None, uvmap_size=1024):
    js, binb = load_glb(path)
    imgs = js.get("images", [])
    want_uvmap = bool(uvmap_out)

    # 解贴图真尺寸: GLB images 是 bufferView 里的 PNG/JPG, 抠头
    tex_sizes = {}
    for ti, t in enumerate(js.get("textures", [])):
        im = glbchunk.object_at(imgs, t.get("source"))
        blob = glbchunk.embedded_image_bytes(js, binb, im)
        tex_sizes[ti] = image_size(blob) if blob is not None else (0, 0)

    # 材质 → 贴图尺寸映射 (用 baseColorTexture 当代表)
    mat_tex = {}
    for mi, m in enumerate(js.get("materials", [])):
        pbr = m.get("pbrMetallicRoughness", {})
        bt = pbr.get("baseColorTexture")
        mat_tex[mi] = tex_sizes.get(bt.get("index"), (0, 0)) if bt else (0, 0)

    # 岛定义: uv 顶点 = (位置, UV坐标) 都相同; 三角形三个角点相连 → 面邻接的并查集
    find, union, count_roots = lazy_union_find()

    uv_area_sum = 0.0
    # UV 包围盒（2026-12-12 加）：此前工具只出岛面积和，**没有填充率**，
    # 于是占用率只能人手写进文件名/目录名——千恋万花-常陆茉子 同一张布局图
    # 被写成 `75.2pct`（资产侧 _backup 目录名）和 `75.1`（reports 侧文件名），
    # 实测两者都不是真值。填充率 = 岛面积和 ÷ 包围盒面积，见 uv_fill_pct。
    _uu0, _uu1, _vv0, _vv1 = 1e9, -1e9, 1e9, -1e9
    dens = []  # px/m
    n_tri = 0
    n_vt = 0
    degenerate = 0
    used_mats = set()
    uvid = {}          # (poskey, uvkey) -> uv 顶点序号
    tris_uvids = []    # 每三角形 3 个 uvid (面邻接连通性用)
    tris_uv = []       # --uvmap 用：(u0,v0,u1,v1,u2,v2, uvid)，只在要出图时收集
    tri_px_area = {}   # uvid -> 该三角形贴图像素面积 (岛级密度用)
    tri_world = {}     # uvid -> 该三角形世界面积
    tri_center = {}    # uvid -> 三角形世界重心 (定位会糊岛用)

    # 节点世界矩阵 (拆件 mesh 各带变换, 同世界位置才算同位置)
    def node_mat(node):
        import math as _m
        m = node.get("matrix")
        if m:
            return [m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13], m[2], m[6], m[10], m[14], m[3], m[7], m[11], m[15]]
        s = node.get("scale", [1, 1, 1])
        r = node.get("rotation", [0, 0, 0, 1])
        t = node.get("translation", [0, 0, 0])
        q = r
        R = [
            1 - 2 * (q[1] ** 2 + q[2] ** 2), 2 * (q[0] * q[1] - q[2] * q[3]), 2 * (q[0] * q[2] + q[1] * q[3]),
            2 * (q[0] * q[1] + q[2] * q[3]), 1 - 2 * (q[0] ** 2 + q[2] ** 2), 2 * (q[1] * q[2] - q[0] * q[3]),
            2 * (q[0] * q[2] - q[1] * q[3]), 2 * (q[1] * q[2] + q[0] * q[3]), 1 - 2 * (q[0] ** 2 + q[1] ** 2),
        ]
        return [R[0] * s[0], R[1] * s[1], R[2] * s[2], t[0],
                R[3] * s[0], R[4] * s[1], R[5] * s[2], t[1],
                R[6] * s[0], R[7] * s[1], R[8] * s[2], t[2],
                0, 0, 0, 1]

    def mat_mul(a, b):
        return [sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]

    world_mats = {}

    def collect(ni, pm):
        nd = js["nodes"][ni]
        wm = mat_mul(pm, node_mat(nd))
        world_mats[ni] = wm
        for c in nd.get("children", []):
            collect(c, wm)

    scenes = js.get("scenes", [{"nodes": [js.get("scene", 0)]}])
    for sc in scenes:
        for r in sc.get("nodes", []):
            collect(r, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])

    def xform(wm, p):
        return (wm[0] * p[0] + wm[1] * p[1] + wm[2] * p[2] + wm[3],
                wm[4] * p[0] + wm[5] * p[1] + wm[6] * p[2] + wm[7],
                wm[8] * p[0] + wm[9] * p[1] + wm[10] * p[2] + wm[11])

    mesh_nodes = {nd["mesh"]: ni for ni, nd in enumerate(js.get("nodes", [])) if "mesh" in nd}
    for mesh_idx, p in enumerate(js.get("meshes", [])):
        for pr in p.get("primitives", []):
            attrs = pr.get("attributes", {})
            if "TEXCOORD_0" not in attrs or "POSITION" not in attrs:
                continue
            uv = acc(js, binb, attrs["TEXCOORD_0"])
            pos = acc(js, binb, attrs["POSITION"])
            wm = world_mats.get(mesh_nodes.get(mesh_idx, -1))
            n = len(uv) // 2
            n_vt += n
            used_mats.add(pr.get("material", -1))
            wmm = world_mats.get(mesh_nodes.get(mesh_idx, -1))
            idx = pr.get("indices")
            tri = []
            tris = []
            if idx is not None:
                ia = acc(js, binb, idx)
                tris = [(ia[k], ia[k + 1], ia[k + 2]) for k in range(0, len(ia), 3)]
            else:
                tris = [(k, k + 1, k + 2) for k in range(0, n, 3)]
            tw, th = mat_tex.get(pr.get("material", -1), (0, 0))
            # 角点 → uv 顶点 id (位置+UV 相同 = 同一 uv 顶点); 变换后世界位置参与
            def uvv(k):
                p = (pos[3 * k], pos[3 * k + 1], pos[3 * k + 2])
                if wmm:
                    p = xform(wmm, p)
                key = ((round(p[0], 5), round(p[1], 5), round(p[2], 5)),
                       (round(uv[2 * k], 5), round(uv[2 * k + 1], 5)))
                i = uvid.setdefault(key, len(uvid))
                find(i)          # 建根（懒并查集里 find 会 setdefault）
                return i
            for a, b, c in tris:
                u0, v0 = uv[2 * a], uv[2 * a + 1]
                u1, v1 = uv[2 * b], uv[2 * b + 1]
                u2, v2 = uv[2 * c], uv[2 * c + 1]
                # UV 空间面积。2026-12-12：此前用 u0..v2 这组局部量，实测与直接从
                # uv[] 取值**相差 284 倍**（同一三角：0.000537 vs 1.89e-06，同表达式
                # 当场重算也是 1.89e-06）——于是 uv_area_sum 一直是错的：这份 glb 报
                # 32.0955，而单图集内岛面积和物理上不能 >1。改成直取 uv[] 后与 bpy /
                # 独立 struct 解析三方一致（0.7512）。填充率字段依赖这个值，必须准。
                uva = abs((uv[2 * b] - uv[2 * a]) * (uv[2 * c + 1] - uv[2 * a + 1])
                          - (uv[2 * c] - uv[2 * a]) * (uv[2 * b + 1] - uv[2 * a + 1])) / 2
                for _u, _v in ((uv[2 * a], uv[2 * a + 1]), (uv[2 * b], uv[2 * b + 1]),
                               (uv[2 * c], uv[2 * c + 1])):
                    if _u < _uu0: _uu0 = _u
                    if _u > _uu1: _uu1 = _u
                    if _v < _vv0: _vv0 = _v
                    if _v > _vv1: _vv1 = _v
                # 3D 空间面积
                p0 = (pos[3 * a], pos[3 * a + 1], pos[3 * a + 2])
                p1 = (pos[3 * b], pos[3 * b + 1], pos[3 * b + 2])
                p2 = (pos[3 * c], pos[3 * c + 1], pos[3 * c + 2])
                e1 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
                e2 = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
                cx = e1[1] * e2[2] - e1[2] * e2[1]
                cy = e1[2] * e2[0] - e1[0] * e2[2]
                cz = e1[0] * e2[1] - e1[1] * e2[0]
                p3a = math.sqrt(cx * cx + cy * cy + cz * cz) / 2
                if uva > 0 and p3a > 1e-12 and tw and th:
                    dens.append(math.sqrt(uva * tw * th / p3a))
                    tri_px_area[uvv(a)] = tri_px_area.get(uvv(a), 0.0) + uva * tw * th
                    tri_world[uvv(a)] = tri_world.get(uvv(a), 0.0) + p3a
                    ctr = ((p0[0] + p1[0] + p2[0]) / 3, (p0[1] + p1[1] + p2[1]) / 3, (p0[2] + p1[2] + p2[2]) / 3)
                    if wmm:
                        ctr = xform(wmm, ctr)
                    tri_center[uvv(a)] = ctr
                uv_area_sum += uva
                if uva <= 0:
                    degenerate += 1
                n_tri += 1
                # 三角形把三个 uv 顶点连成一体 (面邻接连通性)
                ia, ib, ic = uvv(a), uvv(b), uvv(c)
                if want_uvmap:
                    tris_uv.append((u0, v0, u1, v1, u2, v2, ia))
                union(ia, ib)
                union(ib, ic)
                union(ia, ic)

    islands = count_roots()

    # 岛级密度: 把 uvid 名下的像素/世界面积按岛根归组, 找「会糊」的低密度岛
    isl_px, isl_world, isl_ctr, isl_sz = {}, {}, {}, {}
    for u, px in tri_px_area.items():
        r = find(u)
        isl_px[r] = isl_px.get(r, 0.0) + px
        isl_world[r] = isl_world.get(r, 0.0) + tri_world.get(u, 0.0)
        c = tri_center.get(u)
        if c:
            x0, y0, z0 = isl_ctr.get(r, (0.0, 0.0, 0.0))
            isl_ctr[r] = (x0 + c[0] * px, y0 + c[1] * px, z0 + c[2] * px)  # 面积加权累加
            isl_sz[r] = isl_sz.get(r, 0.0) + px
    isl_rows = []
    for r, px in isl_px.items():
        w = isl_world.get(r, 0.0)
        if w > 1e-9:
            tot = isl_sz.get(r, 1.0)
            c = isl_ctr.get(r, (0, 0, 0))
            # 像素面积加权重心 (旧版跑动平均偏向末三角形, x/z 精度不可信)
            isl_rows.append((math.sqrt(px / w), (c[0] / tot, c[1] / tot, c[2] / tot), w))
    isl_dens = sorted(d for d, _, _ in isl_rows)  # px/m (面积开根)
    # 「会糊」要带面积说话：莲 113 个低密度岛若全是 32² 碎贴片，观感代价与小面积裙摆完全不同
    world_total = sum(w for _, _, w in isl_rows) or 1.0
    blur = [x for x in isl_rows if x[0] < rigcheck_util.UV_BLUR_PX_PER_M]
    blur_area_pct = 100.0 * sum(x[2] for x in blur) / world_total
    major = [x for x in isl_rows
             if 100.0 * x[2] / world_total >= rigcheck_util.UV_MAJOR_ISLAND_AREA_PCT]
    worst_major = round(min((d for d, _, _ in major), default=0.0), 1) if major else None

    # --uvmap：逐岛按密度档平涂出图（页面 ②观感 轨的主画面，取代「连通块着色」那张误导图）
    uvmap_bytes = 0
    if want_uvmap and isl_rows:
        band = [(rigcheck_util.UV_BLUR_PX_PER_M, (226, 75, 74)),        # 会糊：红
                (rigcheck_util.UV_AMPLE_PX_PER_M, (186, 117, 23)),      # 临界：橙
                (rigcheck_util.UV_OVER_PX_PER_M, (55, 138, 221)),       # 富余：蓝
                (float("inf"), (123, 216, 143))]                       # 过密：绿
        isl_color = {}
        for r, px in isl_px.items():
            w = isl_world.get(r, 0.0)
            d = math.sqrt(px / w) if w > 1e-9 else 0.0
            for lim, col in band:
                if d < lim:
                    isl_color[r] = col
                    break
        os.makedirs(os.path.dirname(os.path.abspath(uvmap_out)), exist_ok=True)
        uvmap_bytes = draw_uvmap(uvmap_out, tris_uv, find, isl_color, uvmap_size)
        print(f"uvmap → {uvmap_out}（{uvmap_bytes / 1024:.0f} KB，{len(isl_color)} 岛上色）")

    dens.sort()

    def pct(p):
        return dens[min(int(len(dens) * p), len(dens) - 1)] if dens else 0

    iden = (lambda p: isl_dens[min(int(len(isl_dens) * p), len(isl_dens) - 1)]) if isl_dens else (lambda p: 0)

    known = [(w, h) for w, h in tex_sizes.values() if w > 0 and h > 0]
    total_texels = sum(w * h for w, h in known)
    tex_desc = "×".join("%dx%d" % dims for dims in sorted(set(known))) or ("未知" if tex_sizes else "无")
    pot_ok, unread = pot_summary(pot_dimensions(w, h) for w, h in tex_sizes.values())

    g = grade({"vt": n_vt, "islands": islands,
               "spread_x": round(pct(0.9) / max(pct(0.1), 1), 1) if dens else 0,
               "isl_median": round(iden(0.5), 1) if isl_dens else None,
               "isl_worst": round(isl_dens[0], 1) if isl_dens else None,
               "worst_major": worst_major, "blur_n": len(blur),
               "blur_area_pct": round(blur_area_pct, 3),
               "materials": len(used_mats), "total_texels": total_texels, "pot_ok": pot_ok,
               "unknown_size_textures": unread})

    print("glb_uv_peek:", os.path.basename(path), "rev", REV)
    print(f"  vt={n_vt} (uv-tri={n_tri})")
    print(f"  uv_islands={islands}   (>{rigcheck_util.UV_ISLAND_GATE} → 禁岛选/采样取色, AGENTS 岛数闸门)")
    if dens:
        print(f"  texel_density px/m: median={pct(0.5):.0f}  p10={pct(0.1):.0f}  p90={pct(0.9):.0f}"
              f"  (p90/p10={pct(0.9) / max(pct(0.1), 1):.1f}x → >{rigcheck_util.UV_SPREAD_X_WARN:g}x = 拉伸不均)")
    else:
        print("  texel_density: 无贴图可算")
    if isl_dens:
        print(f"  岛级密度 ({len(isl_dens)} 带贴图岛): median={iden(0.5):.0f}  p10={iden(0.1):.0f}"
              f"  p90={iden(0.9):.0f}  worst={isl_dens[0]:.0f}  大岛(≥{rigcheck_util.UV_MAJOR_ISLAND_AREA_PCT}%面积)最糊={worst_major}")
        print(f"    密度分档: <{rigcheck_util.UV_BLUR_PX_PER_M}px/m({len(blur)}岛, 占表面 {blur_area_pct:.2f}%)  "
              f"{rigcheck_util.UV_BLUR_PX_PER_M}-{rigcheck_util.UV_AMPLE_PX_PER_M}("
              f"{sum(1 for d_ in isl_dens if rigcheck_util.UV_BLUR_PX_PER_M <= d_ < rigcheck_util.UV_AMPLE_PX_PER_M)})  "
              f">={rigcheck_util.UV_AMPLE_PX_PER_M}({sum(1 for d_ in isl_dens if d_ >= rigcheck_util.UV_AMPLE_PX_PER_M)})")
        for d, c, w in sorted(isl_rows)[:5]:
            print(f"    {'会糊岛' if d < rigcheck_util.UV_BLUR_PX_PER_M else '最稀岛'}: {d:.0f} px/m 占表面 {100.0 * w / world_total:.2f}%"
                  f" @ 世界坐标 ≈({c[0]:+.2f}, {c[1]:+.2f}, {c[2]:+.2f}) m")
    print(f"  uv_area_sum={uv_area_sum:.2f}  degenerate_tri={degenerate}")
    print(f"  materials={len(used_mats)}  textures={len(tex_sizes)} ({tex_desc})"
          f"  total_texels={total_texels / 1e6:.1f}M  2的幂={pot_ok}")
    print(f"  images={len(imgs)}")
    print(f"  ①方法: {g['method']}")
    print(f"  ②观感: {g['quality']}")
    print(f"  ③成本: {g['cost']}")
    print(f"  判读: {g['verdict']}  [{g['verdict_code']}]")
    verdict, mat_note = g["verdict"], g["cost"]

    # 142/E1c：--json 落盘（字段名=本脚本变量名，viewer F6 贴图UV页只读此 JSON 不现算）。
    # stdout 输出与判读口径一字不动，JSON 是同一批数的镜像。
    if json_out:
        def _p(p):
            return round(pct(p), 1) if dens else None
        rep = {
            "rev": REV, "glb_sha256": rigcheck_util.sha256_of(path, short=16),
            # R38-F8：裸 `rev` 在规则 16 里说不上「是谁算的」（值有日期串/整数两种语义），
            # 补具名键后新读数天然可归属；`rev` 保留给既有消费方（viewer 贴图UV页读 rev）。
            "tool_rev": REV,
            "file": os.path.basename(path),
            "vt": n_vt, "uv_tri": n_tri, "uv_islands": islands,
            "texel_density_px_per_m": {"median": _p(0.5), "p10": _p(0.1), "p90": _p(0.9),
                                       "spread_x": round(pct(0.9) / max(pct(0.1), 1), 1) if dens else None},
            "island_density": ({"n": len(isl_dens), "median": round(iden(0.5), 1), "worst": round(isl_dens[0], 1),
                                "blurred_lt500": len(blur), "blur_area_pct": round(blur_area_pct, 3),
                                "worst_major": worst_major, "blur_px_per_m": rigcheck_util.UV_BLUR_PX_PER_M,
                                "major_island_area_pct": rigcheck_util.UV_MAJOR_ISLAND_AREA_PCT,
                                # 2026-12-01：分档边上行读数的理由同 blur_px_per_m——页面热区/图例
                                # 不再依赖 configs.js 的镜像常量（旧镜像是 195 记过的「双源漂移」口子）。
                                "ample_px_per_m": rigcheck_util.UV_AMPLE_PX_PER_M,
                                "over_px_per_m": rigcheck_util.UV_OVER_PX_PER_M}
                               if isl_dens else None),
            "worst_islands_world": [{"px_per_m": round(d_, 1),
                                     "center_xyz_m": [round(c, 3) for c in ctr],
                                     "area_pct": round(100.0 * w / world_total, 3)}
                                    for d_, ctr, w in sorted(isl_rows)[:5]],
            "uv_area_sum": round(uv_area_sum, 4), "degenerate_tri": degenerate,
            # 填充率（2026-12-12）：单图集「岛面积和 ÷ 包围盒面积」。
            # 与 uv_peek 的 uv_coverage/uv_bbox_area 是**两件事**：那两个是「包围盒占 0-1 空间
            # 的比例」（实测 0.9965，接近 1 只因 UV 铺到了 0.9988/0.9977），
            # 不是「图集被填满多少」。混用会把 75% 说成 99.6%。
            # 多材质件各材质有独立 0-1 空间，叠算会虚高 → 只在单材质件给值。
            "uv_bbox_uv": ([round(_uu0, 4), round(_uu1, 4), round(_vv0, 4), round(_vv1, 4)]
                           if n_tri and _uu1 > _uu0 and _vv1 > _vv0 else None),
            "uv_fill_pct": (round(100.0 * uv_area_sum / ((_uu1 - _uu0) * (_vv1 - _vv0)), 3)
                            if n_tri and _uu1 > _uu0 and _vv1 > _vv0 and len(used_mats) <= 1 else None),
            "uv_fill_note": (None if len(used_mats) <= 1 else
                             f"{len(used_mats)} 材质各有独立 0-1 空间，叠算的填充率无意义；按材质分开算再取均值"),
            "materials": len(used_mats), "textures": len(tex_sizes),
            "tex_desc": tex_desc, "total_texels": total_texels, "images": len(imgs),
            "pot_ok": pot_ok, "vram_mb": g["vram_mb"], "unknown_size_textures": unread,
            "uvmap": _rel_to_root(uvmap_out) if uvmap_bytes else None,
            "uvmap_bytes": uvmap_bytes or None,
            # 多材质件每个材质都有自己的 0~1 贴图空间，叠在同一张图上必然重合——
            # 图上的「重叠」不是 UV 重叠缺陷（真重叠看 uv_peek 的 overlap 口径），页面必须带这句提示。
            "uvmap_note": (f"{len(used_mats)} 材质各有独立 0~1 空间，图上重叠≠UV 重叠"
                           if len(used_mats) > 1 else None),
            "mat_note": mat_note, "verdict": verdict, "verdict_code": g["verdict_code"],
            # 三问分开落字段：页面按轨渲染。app.js 现在仍拿 verdict 串做 `/禁|超标|只可/` 正则分支，
            # UV 页改版（docs 见 R3）后应改读 check_*.code，别再猜措辞。
            "check_method": {"text": g["method"], "code": g["method_code"]},
            "check_quality": {"text": g["quality"], "code": g["quality_code"]},
            "check_cost": {"text": g["cost"], "code": g["cost_code"]},
        }
        os.makedirs(os.path.dirname(os.path.abspath(json_out)), exist_ok=True)
        write_json(json_out, rep, indent=1)
        print(f"json → {json_out}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:]]

    def _take(flag):
        if flag in args:
            j = args.index(flag)
            if j + 1 >= len(args):
                print(f"{flag} 需要参数值"); sys.exit(2)
            val = args[j + 1]
            del args[j:j + 2]
            return val
        return None

    jout = _take("--json")
    uvmap = _take("--uvmap")
    size = int(_take("--uvmap-size") or 1024)
    if not args:
        print(__doc__)
        sys.exit(1)
    main(args[0], json_out=jout, uvmap_out=uvmap, uvmap_size=size)
