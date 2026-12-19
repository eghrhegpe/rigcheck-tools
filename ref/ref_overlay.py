# AI生成
"""ref_overlay.py — 设定图(立绘)正视图 叠 模型正视图：轮廓对照 + 辅助读数

    python _rigcheck/ref_overlay.py --glb x.glb --ref 立绘.png --out out.png [--json out.json]

定位（重要，别拿它当闸门）：
  这是**辅助尺子**，不是第五道闸门。
  * 它测的是「轮廓/比例差」，量纲是 IoU（0~1 无量纲），与四条闸门的
    「边长绝对增量 mm」不可换算 → **不进 pass/fail**（先例：接缝错位是第五条检测，
    至今没进闸门，因为阈值没标定；docs/001）。
  * 立绘多为**动态姿势 + 透视 + 艺术夸张**，模型是**正交 T/A-pose**：
    轮廓差的主导项是姿势差，不是还原度差 → 数字**只能横向比较**
    （同一资产换版本 / 换立绘 / 换对齐方式），没有绝对合格线。

会做的：
  1. 参考图抠像（真 alpha / 边框 flood fill 两条路），量轮廓 bbox。
  2. 调 blender 渲一张**与参考图同尺度同底边**的模型轮廓蒙版
     （ref_overlay_render.py；正面轴自动判，见 facing.py）。
  3. 出数：整体 IoU、10 段高度带 IoU、躯干带宽度误差、长宽比差。
  4. 出**反自欺对照**：镜像对照 ΔIoU、横向压缩 80% 对照 IoU。
     这两个数决定这个指标在本资产上是否失敏。
  5. 出三联图：设定图 | 模型轮廓 | 叠加（红=仅设定图，绿=仅模型，灰=重合）。

依赖：numpy + PIL（不引新依赖）。数值只认探针/渲染输出，本脚本不产形变指标。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from infrastructure.registry.blender_path import find_blender, blender_argv  # 唯一实现（blender_path.py）

import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw
from infrastructure.registry import limits as LIM
from proc_io import run_capture, write_json  # noqa: E402
from paths_hash import bytes_digest  # noqa: E402  摘要唯一实现

HERE = os.path.dirname(os.path.abspath(__file__))
FILL = (255, 0, 255)
DBG = bool(os.environ.get("REF_OVERLAY_DEBUG"))


# ---------------------------------------------------------------- 工具



def _largest_component_bbox(mask, max_w=200):
    """最大连通域的外接框（降采样后 BFS，纯 numpy/python，避开 scipy 依赖）。

    为什么要：渐变底/带阴影的立绘，纯阈值或 flood fill 会把整张图算成前景
    （实测丛雨 611×1450 白底图前景覆盖 99%）。用「最大连通域」把背景碎块与
    噪点剔掉，只留主体。
    """
    h, w = mask.shape
    if w > max_w:
        small = np.array(Image.fromarray((mask * 255).astype(np.uint8))
                         .resize((max_w, max(1, int(h * max_w / w))), Image.BOX)) > 127
    else:
        small = mask
    sh, sw = small.shape
    seen = np.zeros_like(small, bool)
    best = (0, None)
    ys, xs = np.where(small)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        cells = []
        while stack:
            y, x = stack.pop()
            cells.append((y, x))
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < sh and 0 <= nx < sw and small[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        if len(cells) > best[0]:
            arr = np.array(cells)
            best = (len(cells), (int(arr[:, 0].min()), int(arr[:, 0].max()) + 1,
                                 int(arr[:, 1].min()), int(arr[:, 1].max()) + 1))
    if best[1] is None:
        return None
    y0, y1, x0, x1 = best[1]
    sy, sx = w / float(sw), h / float(sh)
    return (int(y0 * sy), int(y1 * sy) + 1, int(x0 * sx), int(x1 * sx) + 1)


def _grow_into_near_bg(bg, near, rounds=12):
    """把「背景区」沿**近底色像素**向外生长 rounds 步（纯 numpy 位移，避开 scipy）。

    用途：渐变底 + flood fill 只填到角上，剩下没填掉的底色**与人物连成一片**
    （实测丛雨 congyu.png：前景 bbox 撑满整幅 1120×2080），
    直接用会把整张底当人物 → 对齐尺度全错。
    这里让已识别的背景**沿着近底色像素继续吃掉背景**，
    而被描边/明暗包住的**白头发、白衬里**（不与底色连通）会留下。
    """
    grow = bg.copy()
    for _ in range(rounds):
        nb = np.zeros_like(grow)
        nb[1:, :] |= grow[:-1, :]
        nb[:-1, :] |= grow[1:, :]
        nb[:, 1:] |= grow[:, :-1]
        nb[:, :-1] |= grow[:, 1:]
        new = grow | (nb & near)
        if np.array_equal(new, grow):
            break
        grow = new
    return grow


def _largest_component_mask(mask, max_w=300):
    """只保留最大连通域（降采样 BFS 定位 → 全分辨率按格子剔除）。

    为什么必须真按连通域剔而不是只取外接框：立绘角落常有**水印/署名/签名**
    （实测丛雨 congyu.png 右下角「元宝AI生成」），它与人物**不连通**，
    但只要留着，就会把轮廓 bbox 撑到画面边 → 渲染的尺度锚点全错（人物被缩得偏小）。
    做法：降采样做 BFS 找最大域 → 把域外格子的像素全部剔除。
    """
    h, w = mask.shape
    if w > max_w:
        sh = max(1, int(h * max_w / w))
        small = np.array(Image.fromarray((mask * 255).astype(np.uint8))
                         .resize((max_w, sh), Image.BOX)) > 127
    else:
        small = mask
    sh, sw = small.shape
    seen = np.zeros_like(small, bool)
    best_cells, best_n = None, 0
    ys, xs = np.where(small)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        cells = []
        while stack:
            y, x = stack.pop()
            cells.append((y, x))
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < sh and 0 <= nx < sw and small[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        if len(cells) > best_n:
            best_n, best_cells = len(cells), cells
    if best_cells is None:
        return mask
    keep_small = np.zeros_like(small)
    arr = np.array(best_cells)
    keep_small[arr[:, 0], arr[:, 1]] = True
    # 域外格子 → 全分辨率对应像素全部剔除（水印、噪点、碎发丝小块）
    if small.shape != mask.shape:
        up = np.array(Image.fromarray((keep_small * 255).astype(np.uint8))
                      .resize((w, h), Image.NEAREST)) > 127
    else:
        up = keep_small
    return mask & up


def _mask_floodfill(arr, key):
    """从四边 flood fill 抠背景：认**边缘**，白色头发这类与底色同色但有描边/明暗的部分能保住。
    对渐变底无效（底色不匀就填不动 → 前景覆盖接近 100%）。"""
    work = Image.fromarray(arr.astype(np.uint8).copy())
    h, w = arr.shape[:2]
    for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        try:
            ImageDraw.floodfill(work, xy, FILL, thresh=key)
        except Exception:
            pass
    filled = np.array(work)
    return ~np.all(filled == np.array(FILL, np.uint8), axis=2)


def _mask_bgmodel(arr, key):
    """底色模型 + 最大连通域：认**渐变底**（flood fill 失效时用），但会把与底色同色的
    浅色部件（白头发/白袜）一起吃掉 → 所以只在 flood fill 明显失效时才启用。"""
    H, W = arr.shape[:2]
    ring = np.concatenate([arr[:6].reshape(-1, 3), arr[-6:].reshape(-1, 3),
                           arr[:, :6].reshape(-1, 3), arr[:, -6:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    dist = np.abs(arr - bg).max(axis=2)
    mask = dist > key
    bb = _largest_component_bbox(mask)
    if bb is not None:
        keep = np.zeros_like(mask)
        keep[bb[0]:bb[1], bb[2]:bb[3]] = True
        mask = mask & keep
    return mask, dist


def ref_mask(path, key=24):
    """设定图抠像 → (mask bool HxW, 方式, 警告列表)

    两条路线择优（实测）：
      * flood fill：白底 + 白色部件（芳乃白发、白水手服）→ 靠描边/明暗保住主体，**首选**；
      * 底色模型 + 最大连通域：渐变底（丛雨 611×1450 白底图）→ flood fill 失效时的退路，
        代价是浅色部件会被吃掉。
    判据用**前景像素占比**（>90% = 底色没分离 = 失败），
    不用 bbox 覆盖：立绘撑满画框是常态，用 bbox 会误杀好结果。
    """
    warns = []
    im = Image.open(path)
    if im.mode in ("RGBA", "LA"):
        a = np.array(im.convert("RGBA"))[..., 3]
        if a.min() < 250 and (a > 5).any() and (a < 250).any():
            return a > 128, "alpha", warns
        warns.append("有 alpha 通道但基本全不透明 → 按底色处理")
    rgb = im.convert("RGB")
    arr = np.array(rgb).astype(np.int16)
    H, W = arr.shape[:2]

    ff = _mask_floodfill(arr, key)
    ff_frac = float(ff.mean())
    if ff_frac <= 0.90:
        mask, mode, dist = ff, "floodfill", np.abs(arr - np.median(
            np.concatenate([arr[:20, :20].reshape(-1, 3), arr[:20, -20:].reshape(-1, 3),
                             arr[-20:, :20].reshape(-1, 3), arr[-20:, -20:].reshape(-1, 3)]),
            axis=0)).max(axis=2)
    else:
        bm, dist = _mask_bgmodel(arr, key)
        bm_frac = float(bm.mean())
        if bm_frac <= 0.90:
            mask, mode = bm, "bg-model+largest-component"
            warns.append(f"底色不匀（flood fill 失效，前景占比 {ff_frac:.0%}）→ 改用底色模型；"
                         f"浅色部件可能被吃掉，看 KEY_WARN")
        else:
            mask, mode = bm, "bg-model+largest-component"
            warns.append(f"抠像失败：两种路线前景占比都 >90%（{ff_frac:.0%}/{bm_frac:.0%}）"
                         f" → 这张图底色没分离干净，多半不是单体竖版立绘")

    near_bg = float((mask & (dist <= key + 6)).sum()) / max(int(mask.sum()), 1)
    if mode.startswith("bg-model"):
        grade = ("不可靠" if LIM.over("ref_overlay", "bg_bad", near_bg)
                 else ("注意" if LIM.over("ref_overlay", "bg_caution", near_bg) else "可接受"))
        warns.append(f"KEY_WARN[{grade}] 掩膜内 {near_bg:.0%} 像素接近底色 → 底色模型可能吃掉了"
                     f"白/浅色部件（白发、白袜、白围裙）；建议换带 alpha 的设定图或手办图（docs/405）")
    else:
        # flood fill 路线：近底色像素是**被保留下来的白头发/白衬里**（填充没吃掉它们），
        # 不是缺陷。反过来：一旦这条线上的像素被吃掉，轮廓就会缺一块 → 记一条提醒。
        warns.append(f"浅色部件保留 {near_bg:.0%} 像素（近底色但被描边/明暗分开，flood fill 未吃掉）"
                     f"—— 若改走底色模型路线这些像素会丢失")
    return mask, mode, warns


def refine_mask(arr, mask, key=24):
    """抠像后处理：① 背景沿近底色像素继续生长 ② 只保留最大连通域。

    为什么（实测丛雨 congyu.png 1120×2080）：渐变底 + flood fill 只填掉四角，
    剩下的底色与人物**连成一片**，前景 bbox 被撑成整幅 1120×2080
    → 渲染时的尺度/中心锚点全错，IoU 变成废数。
    ① 修「底没吃干净」；② 修「零散噪点把 bbox 撑大」。
    """
    warns = []
    H, W = mask.shape
    ring = np.concatenate([arr[:6].reshape(-1, 3), arr[-6:].reshape(-1, 3),
                           arr[:, :6].reshape(-1, 3), arr[:, -6:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    near = np.abs(arr - bg).max(axis=2) <= key
    bgm = ~mask
    grown = _grow_into_near_bg(bgm, near)
    m2 = ~grown
    if float(m2.sum()) < 0.15 * float(mask.sum()):
        # 生长过头（把人物也吃掉了）→ 放弃生长，保留原掩膜
        warns.append("背景生长会吃掉主体 → 已回退（沿用 flood fill 原掩膜）")
        m2 = mask
    elif abs(float(m2.mean()) - float(mask.mean())) > 0.01:
        warns.append(f"背景生长修正：前景 {float(mask.mean()):.0%} → {float(m2.mean()):.0%}"
                     f"（原 flood fill 没吃干净的渐变底）")
    m3 = _largest_component_mask(m2)
    if float(m3.sum()) < 0.9 * float(m2.sum()):
        warns.append(f"最大连通域筛选：{float(m2.sum()) / max(float(m3.sum()), 1):.2f}× 前景被保留"
                     f"（其余为噪点/碎块，已剔除）")

    # ③ 满幅条带清理（2026-12-02，docs/223 §8.4）：底部地面线/边框这类伪影会降采样后
    #    与人物脚部连通（芳乃私服 front 实测：脚底 y=975 有 49 列、y=980 满幅 814 列，中间
    #    4 行空白被 BOX 缩放填平）→ 逃过最大连通域剔除 → bbox 横向撑满 → 守卫误判「背景混入」。
    #    正常立绘内容不可能连续铺满整幅宽度（那要两臂横到贴两边框）——满幅整行/整列只可能是伪影。
    #    只剔全宽整行与全高整列，不碰部分行（头发/手臂的正常横跨保留）。
    W3 = m3.shape[1]
    H3 = m3.shape[0]
    fullrows = np.where(m3.sum(1) >= W3)[0]
    fullcols = np.where(m3.sum(0) >= H3)[0]
    if len(fullrows) or len(fullcols):
        if len(fullrows):
            m3[fullrows, :] = False
        if len(fullcols):
            m3[:, fullcols] = False
        warns.append(f"满幅条带清理：剔整宽行 {len(fullrows)} 行（y={fullrows[:4].tolist()}）、"
                     f"整高列 {len(fullcols)} 列（地面线/边框伪影，降采样后曾与主体连通）")
    return m3, warns


def bbox_of(mask):
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return None
    return int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1


def iou(a, b):
    inter = int(np.logical_and(a, b).sum())
    union = int(np.logical_or(a, b).sum())
    return (inter / union if union else 0.0), inter, union


def band_ious(ma, mb, y0, y1, n=10):
    """按参考图轮廓高度切 n 段，逐段 IoU（整体 IoU 会把局部问题藏住）"""
    out = []
    h = y1 - y0
    for i in range(n):
        ry0 = y0 + round(i * h / n)
        ry1 = y0 + round((i + 1) * h / n)
        sa = ma[ry0:ry1]
        sb = mb[ry0:ry1]
        v, _, _ = iou(sa, sb)
        out.append({"band": i, "y0": ry0, "y1": ry1, "iou": round(v, 4)})
    return out


def width_profile(mask, y0, y1):
    return mask[y0:y1].sum(axis=1).astype(float)


def torso_band(y0, y1, frac=0.30, frac2=0.70):
    h = y1 - y0
    return y0 + round(frac * h), y0 + round(frac2 * h)


def band_center(mask, y0, y1):
    """某行区间内掩膜的横向中心（用该区间的轮廓左右端点中点）。"""
    if y1 <= y0 or y1 > mask.shape[0]:
        return None
    rows = mask[y0:y1]
    xs = np.where(rows.any(axis=0))[0]
    if len(xs) == 0:
        return None
    return float(xs.min() + xs.max()) / 2.0


def squeeze_mask(mask, k=0.8):
    """横向压缩对照：把掩膜绕自身 bbox 中心缩到 k（模拟「比例被压扁」）"""
    bb = bbox_of(mask)
    if bb is None:
        return mask
    _, _, x0, x1 = bb
    cx = (x0 + x1) / 2.0
    w = x1 - x0
    img = Image.fromarray((mask * 255).astype(np.uint8))
    nw = max(1, int(round(w * k)))
    small = np.array(img.resize((nw, mask.shape[0]), Image.BILINEAR)) > 127
    out = np.zeros_like(mask)
    xs = np.clip((np.arange(nw) + cx - nw / 2.0).round().astype(int), 0, mask.shape[1] - 1)
    out[:, xs] = small
    return out


# ---------------------------------------------------------------- 主流程

def _mtime(path):
    import datetime
    try:
        return datetime.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")
    except OSError:
        return None


def _tool_version():
    """工具版本 = 两个脚本源码的 sha256 短哈希（代码一改就变）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    chunks = []
    for nm in ("ref_overlay.py", "ref_overlay_render.py"):
        fp = os.path.join(here, nm)
        try:
            with open(fp, "rb") as f:
                chunks.append(f.read())
        except OSError:
            pass
    return bytes_digest(b"".join(chunks), short=12)


def main(argv):
    ap = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            key = a[2:]
            if key in ("no-render", "quiet"):
                ap[key] = True
                i += 1
            else:
                ap[key] = argv[i + 1]
                i += 2
        else:
            i += 1
    glb = ap.get("glb", "") or ap.get("model", "")
    ref = ap.get("ref", "")
    out_png = ap.get("out", "")
    out_json = ap.get("json", "")
    view = (ap.get("view", "front") or "front").lower()
    key_tol = int(ap.get("key", 24))
    from rigcheck_util import sha256_of   # 指纹共享版（分块读+截断，2026-12-02 收口）
    if view not in ("front", "back"):
        print("用法: --view 只认 front|back（side 未接线，docs/223）")
        return 2
    if not (glb and ref and out_png):
        print("用法: python _rigcheck/ref_overlay.py --model x.obj|x.glb --ref 参考图.png --out out.png "
              "[--json out.json] [--view front|back]")
        return 2
    if not os.path.isfile(glb) or not os.path.isfile(ref):
        print("输入文件不存在")
        return 2
    out_png = os.path.abspath(out_png)
    out_json = os.path.abspath(out_json or os.path.splitext(out_png)[0] + ".json")
    os.makedirs(os.path.dirname(out_png) or ".", exist_ok=True)

    # 1) 参考图抠像 + bbox
    rmask, how, warns = ref_mask(ref, key_tol)
    _arr = np.array(Image.open(ref).convert("RGB")).astype(np.int16)
    rmask, rw = refine_mask(_arr, rmask, key_tol)
    warns += rw
    rbb = bbox_of(rmask)
    if rbb is None:
        print("参考图抠像失败：没有前景像素")
        return 2
    ry0, ry1, rx0, rx1 = rbb
    H, W = rmask.shape
    # 守卫：抠像没分离出主体（几乎整张图都成前景）→ 这不是「模型不像」，是输入用错了。
    # 典型误用：拿三视图合成图/横版图当立绘。宁可报错，也不产出看起来像数的废数。
    # 判据用**前景像素占比**（立绘撑满画框是常态，bbox 覆盖会误杀好结果）。
    fg_frac = float(rmask.mean())
    if fg_frac > 0.90:
        print(f"抠像失败：前景占 {fg_frac:.0%} 像素 → 这张图底色没分离干净"
              f"（多半不是单体竖版立绘，是合成图/横版图）。换单张立绘再跑。")
        return 2
    # 守卫：轮廓**横向撑满整幅** → 掩膜里混进了背景（底色没分离干净）。
    # 实测：碧蓝航线独角兽立绘（jpg，底色不匀）前景占 71%，bbox 横向占满 700/700，
    # 后面所有尺度/锚点都建立在这个坏 bbox 上 —— 出的 IoU 0.336 是废数。
    # 「宁可报错，也不产出看起来像数的废数」。
    if rx0 <= 1 and rx1 >= W - 1:
        print(f"抠像失败：前景横向撑满整幅（bbox x[{rx0},{rx1}) / 宽 {W}）→ "
              f"掩膜里混进了背景，尺度与锚点都会是废的。"
              f"换带 alpha 的设定图，或裁掉背景后再跑。")
        return 2
    if fg_frac > 0.60:
        warns.append(f"前景占 {fg_frac:.0%} 像素（>60%）：抠像可能吃进背景，"
                     f"读数按「参考图可信度下降」对待")
    if (rx1 - rx0) > (ry1 - ry0):
        print(f"抠像失败：轮廓是横宽 {(rx1 - rx0)}×{(ry1 - ry0)} → 不是竖版人物。"
              f"请提供单张竖版立绘/正面全身图。")
        return 2
    print(f"REF mask={how} size={W}x{H} bbox=y[{ry0},{ry1}) x[{rx0},{rx1}) "
          f"h={ry1 - ry0}px w={rx1 - rx0}px 前景={fg_frac:.0%}")
    for wmsg in warns:
        print("  " + wmsg)

    # 2) 渲染模型轮廓蒙版（与参考图同尺度同底边）
    bl = find_blender()
    if not bl:
        print("找不到 blender.exe（设 RIGCHECK_BLENDER）")
        return 2
    # 中间件走系统临时目录，不落在 reports/（reports/ 只放成品读数与渲染）
    import tempfile
    tdir = tempfile.mkdtemp(prefix="ref_overlay_")
    pf = os.path.join(tdir, "params.json")
    mask_png = os.path.join(tdir, "model_mask.png")

    def frame_needs(fl):
        """从 FRAME 行取模型在世界里的宽度与像素尺度，算出该画布需要多宽。"""
        mw = s_ = None
        for tok in fl.split():
            if tok.startswith("model_w_world="):
                mw = float(tok.split("=")[1])
            elif tok.startswith("px_per_world="):
                s_ = float(tok.split("=")[1])
        if not mw or not s_:
            return None
        return mw * s_          # 模型在设定图尺度下占的像素宽

    cx_px = (rx0 + rx1) / 2.0
    bottom_px = ry1 - 1
    # 横向锚点用**躯干带中心**，不用整幅轮廓 bbox 中心：
    # 立绘常有一侧偏的大长发/宽袖，bbox 中心会被拽偏（实测芳乃的头发全在一侧），
    # 拿 bbox 中心对齐 = 模型看着「整体偏移」，其实是锚点选错。
    tb0, tb1 = torso_band(ry0, ry1)
    ref_tc = band_center(rmask, tb0, tb1)

    def load_mask():
        m = np.array(Image.open(mask_png).convert("RGBA"))[..., 3] > 128
        return m

    # 2b) 三个坑，都在同一处修：
    #   (1) 画布按**高度**定尺 → T-pose 资产比画幅宽时会被裁掉
    #       （实测芳乃/茉子/小春旧读数 model_bbox x0=0 = 左边被切）。
    #       → 横向扩画布，设定图两侧补同样的空白，**像素尺度不变**。
    #   (2) 原来按**顶点包围盒**居中，而包围盒含被遮挡的隐藏几何
    #       （实测芳乃：顶点宽 0.4227 m，可见轮廓只有 0.384 m）→ 轮廓被推偏。
    #   (3) 原来按**整幅轮廓 bbox 中心**横向对齐，而立绘常有一侧偏的大长发/宽袖
    #       （实测芳乃头发全在一侧）→ bbox 中心被拽偏，模型看着「整体偏移」。
    #
    # 做法：横向锚点换成**躯干带中心**（30%–70% 身高，不受头发/下摆影响），
    #       并且**先渲一张宽画布（保证不裁）量准，再解析地算出最终画布与相机**：
    #         宽画布上量：轮廓像素宽 w_s、躯干中心相对相机的偏移 k2
    #         pad   = 使模型完整落进最终画布所需的左右补白
    #         cx    = (立绘躯干中心 + pad) − k2      ← 让模型躯干中心落到立绘躯干中心
    #       最后渲最终画布并复核（不裁边、躯干对得上）。
    pad = 0
    last = {"frame": "", "stdout": ""}

    def render_mask(W_, H_, cx_px_, bottom_px_):
        """渲一张模型轮廓蒙版（canvas W_ x H_），返回 FRAME 行。"""
        p_ = {"W": W_, "H": H_, "h_ref_px": ry1 - ry0,
              "cx_px": cx_px_, "bottom_px": bottom_px_, "view": view,
              "facing_front": ap.get("front", "")}
        write_json(pf, p_)
        cmd = blender_argv(bl, os.path.join(HERE, "ref_overlay_render.py"), "--model", os.path.abspath(glb), "--params", pf, "--out", mask_png, factory_startup=True, exit_code=None, python_flag='--python')
        pr = run_capture(cmd, timeout=900)
        last["stdout"] = pr.stdout or ""
        fl = ""
        for ln in last["stdout"].splitlines():
            if ln.startswith("FRAME "):
                fl = ln
        last["frame"] = fl
        return fl

    # 第 1 遍：渲一张**宽画布**（保证模型不被裁），量准轮廓宽与躯干中心偏移
    need = frame_needs(render_mask(W, H, cx_px, bottom_px))
    if not os.path.isfile(mask_png):
        print("渲染失败:" + chr(10) + chr(10).join(last["stdout"].splitlines()[-12:]))
        return 2
    W_wide = W + 2 * (int(np.ceil(need)) + 40 if need else 200)
    render_mask(W_wide, H, W_wide / 2.0, bottom_px)
    m_wide = load_mask()
    b_wide = bbox_of(m_wide)
    if b_wide is None:
        print("模型蒙版为空（渲染没拍到东西）")
        return 2
    w_s = float(b_wide[3] - b_wide[2])       # 轮廓像素宽（未裁，真实值）
    if DBG:
        print(f"DBG wide: W_wide={W_wide} H={H} bbox={b_wide} "
              f"torso_wide={band_center(m_wide, tb0, tb1)} k2={band_center(m_wide, tb0, tb1) - W_wide / 2.0:.2f}")
    tc_wide = band_center(m_wide, tb0, tb1)  # 宽画布上的躯干带中心
    k2 = (tc_wide - W_wide / 2.0) if tc_wide is not None else 0.0

    # 解析地算最终画布与相机
    # 宽画布上的像素 → 最终画布上的像素：px_final = cx_final + (px_wide − W_wide/2)
    # （模型包围盒中心在宽画布上就落在 W_wide/2，与相机 cx 一一对应）
    if ref_tc is None:
        ref_tc = cx_px
    x0w, x1w = float(b_wide[2]), float(b_wide[3])
    # (a) 轮廓完整落进 [0, W+2pad]；(b) 躯干中心 = 立绘躯干中心 + pad
    A = k2 - x0w + W_wide / 2.0 - ref_tc
    B = ref_tc - k2 + x1w - W_wide / 2.0 - W
    pad = int(np.ceil(max(A, B, 0.0))) + 6
    cx_final = (ref_tc + pad) - k2

    # 第 2 遍：最终画布 + 最终相机
    frame_line = render_mask(W + 2 * pad, H, cx_final, bottom_px)
    mbb = bbox_of(load_mask())
    if mbb is None:
        print("模型蒙版为空（渲染没拍到东西）")
        return 2
    # 自检：模型没被裁 + 躯干中心真的落在立绘躯干中心上（否则读数是废数）
    W_fin = W + 2 * pad
    _bb = bbox_of(load_mask())
    _clip = bool(_bb[2] <= 0 or _bb[3] >= W_fin)
    _tc_fin = band_center(load_mask(), tb0, tb1)
    _terr = abs(_tc_fin - (ref_tc + pad)) if _tc_fin is not None else -1.0
    if DBG:
        print(f"DBG pad={pad} k2={k2:.1f} w_s={w_s:.0f} bbox={_bb} "
              f"cx_final={cx_final:.1f} torso_target={ref_tc + pad:.1f} "
              f"torso_err={_terr:.1f} clipped={_clip}")
    if _clip:
        warns.append("模型轮廓被画幅裁切（读数不可用）")
    if _terr > 2.0:
        warns.append(f"躯干对齐偏差 {_terr:.1f}px（读数不可用）")
    print("  " + frame_line)
    if pad:
        print(f"  轮廓比画幅宽 → 画布横向扩到 {W + 2 * pad}px（左右各补 {pad}px，"
              f"像素尺度不变）；横向按**躯干带中心**对齐设定图")
        warns.append(f"模型轮廓比设定图画幅宽：画布已横向扩到 {W + 2 * pad}px"
                     f"（左右各补 {pad}px，像素尺度不变），并按渲染轮廓重新居中")
        rmask2 = np.zeros((H, W + 2 * pad), bool)
        rmask2[:, pad:pad + W] = rmask
        rmask = rmask2
        W = W + 2 * pad
        rx0 += pad
        rx1 += pad
    mmask = load_mask()
    mbb = bbox_of(mmask)
    if mbb is None:
        print("模型蒙版为空（渲染没拍到东西）")
        return 2

    # 3) 指标
    v_all, inter, union = iou(rmask, mmask)
    bands = band_ious(rmask, mmask, ry0, ry1, 10)
    wr = width_profile(rmask, ry0, ry1)
    wm = width_profile(mmask, ry0, ry1)
    denom = np.maximum(wr, 1.0)
    err = np.abs(wm - wr) / denom
    t0, t1 = tb0 - ry0, tb1 - ry0
    torso_err_mean = float(err[t0:t1].mean())
    torso_err_max = float(err[t0:t1].max())

    v_mirror, _, _ = iou(rmask, mmask[:, ::-1])
    v_sq, _, _ = iou(rmask, squeeze_mask(mmask, 0.8))

    aspect_r = (rx1 - rx0) / max(ry1 - ry0, 1)
    aspect_m = (mbb[3] - mbb[2]) / max(mbb[1] - mbb[0], 1)

    # 4) 三联图
    ref_rgb = Image.open(ref).convert("RGB")
    if pad:
        padded = Image.new("RGB", (W, H), (28, 28, 30))
        padded.paste(ref_rgb, (pad, 0))
        ref_rgb = padded
    mm = np.zeros((H, W, 3), np.uint8)
    mm[rmask] = (60, 60, 70)
    mm[mmask & ~rmask] = (40, 200, 160)     # 仅模型
    mm[rmask & ~mmask] = (220, 40, 160)     # 仅设定图
    mm[rmask & mmask] = (150, 150, 165)     # 重合
    panels = [ref_rgb, Image.fromarray(mm)]
    wsum = sum(p.width for p in panels) + 20
    canvas = Image.new("RGB", (wsum, max(p.height for p in panels)), (28, 28, 30))
    x = 0
    for p_ in panels:
        canvas.paste(p_, (x, 0))
        x += p_.width + 10
    # 12-07 统一审阅长边 1024：叠合图也按同一长边落盘，避免同一次联审里 910×1450 与 1024² 混排
    if canvas.height != 1024:
        canvas = canvas.resize((max(1, round(canvas.width * 1024 / canvas.height)), 1024),
                               Image.BILINEAR)
    # 12-07 单帧统一 1024²：两列（立绘 + 叠合）按高 1024 放进方画布，留深底边，不压扁
    if canvas.size != (1024, 1024):
        sq = Image.new("RGB", (1024, 1024), (28, 28, 30))
        sq.paste(canvas, ((1024 - canvas.width) // 2, (1024 - canvas.height) // 2))
        canvas = sq
    canvas.save(out_png)

    res = {
        "glb": os.path.basename(glb),
        "view": view,                    # 白模对照：front|back（对 GLB 骨架件同样生效）
        "front_axis": ap.get("front", "") or "auto",   # auto=工具自判；±X/±Y=调用方登记
        "ref": os.path.basename(ref),
        "out_png": os.path.basename(out_png),
        # ---- 指纹：让「这读数对应哪个工具版本/哪个文件状态」机器可查 ----
        # 2026-11-29 实测教训：同一天另一条线重导了四件交付件（mtime 变了），
        # 旧读数当场作废，而 JSON 里原本**没有任何东西能看出这一点**。
        "tool_version": _tool_version(),
        "glb_sha256": sha256_of(glb, short=16),   # 收口走共享版（2026-12-02），part_peek 同款
        "glb_mtime": _mtime(glb),
        "ref_sha256": sha256_of(ref, short=16),
        "ref_mtime": _mtime(ref),
        "ref_mask_mode": how,
        "ref_bbox": {"y0": ry0, "y1": ry1, "x0": rx0, "x1": rx1,
                     "w": rx1 - rx0, "h": ry1 - ry0},
        "model_bbox": {"y0": mbb[0], "y1": mbb[1], "x0": mbb[2], "x1": mbb[3]},
        "canvas_pad_px": pad,
        "model_clipped": bool(mbb[2] <= 0 or mbb[3] >= W),
        "iou": round(v_all, 4),
        "iou_intersection": inter,
        "iou_union": union,
        "bands": bands,
        "torso_band": {"y0": tb0, "y1": tb1},
        "torso_width_err_mean": round(torso_err_mean, 4),
        "torso_width_err_max": round(torso_err_max, 4),
        "aspect_ref": round(aspect_r, 4),
        "aspect_model": round(aspect_m, 4),
        "aspect_ratio_model_over_ref": round(aspect_m / aspect_r, 4) if aspect_r else None,
        "controls": {
            # 镜像对照的强度：实测四件 Δ 只有 0.002–0.086（三件甚至「镜像后略更贴」），
            # 因为它只对**轮廓**做左右翻转，而近对称站姿翻转后形状仍相近。
            # 所以它**不能单独用来判镜像**（docs/125 §四）——字段里写清楚，
            # 免得有人只看到 Δ 就下结论。判镜像看 chirality_* 的判词。
            "mirror_signal_strength": "weak（近对称站姿无判别力，勿据此判镜像）",
            "iou_mirrored_model": round(v_mirror, 4),
            "delta_iou_mirror": round(abs(v_all - v_mirror), 4),
            "iou_model_squeezed_0.8": round(v_sq, 4),
            "delta_iou_squeeze": round(v_all - v_sq, 4),
        },
        "warnings": warns,
        "frame": frame_line,
        "reading": ("IoU/分带/宽度误差只做同资产横向比较（换版本/换立绘/换对齐），"
                    "没有绝对合格线；controls 两项决定该指标在本资产是否失敏"),
    }
    write_json(out_json, res, indent=2)

    print(f"IoU={res['iou']:.4f}  躯干带宽度误差 均 {torso_err_mean:.1%} / 峰 {torso_err_max:.1%}  "
          f"长宽比 模型/设定图 = {res['aspect_ratio_model_over_ref']}")
    print(f"对照(弱信号·近对称站姿上无判别力，勿据此判镜像): "
          f"镜像 IoU={v_mirror:.4f} (Δ={res['controls']['delta_iou_mirror']:.4f})  "
          f"横向压 80% IoU={v_sq:.4f} (Δ={res['controls']['delta_iou_squeeze']:.4f})")
    print("判镜像看上面 chirality 的判词；横向比例失真看压扁 Δ")
    print(f"输出: {out_png} / {out_json}")
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main(sys.argv[1:]))
