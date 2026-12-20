# -*- coding: utf-8 -*-
"""uv_swap_core 的单测（不依赖 bpy；端到端在 uv_swap.py 里跑）

覆盖三个真出过事的地方：
1. Blender Z-up → OBJ Y-up 的坐标换算（漏了 16396 面全不匹配）
2. 面键对面内角顺序不敏感
3. 逐面重采样的像素行序（翻转过一次，渲染上下颠倒，A/C 差 0.429）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_swap_core as C
FAIL = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def test_to_obj_space():
    # Blender 里头顶朝 +Z：obj 里应该朝 +Y
    assert C.to_obj_space((1.0, 2.0, 3.0)) == (1.0, 3.0, -2.0)
    check("to_obj_space Z-up→Y-up", True)


def test_face_key_order_invariant():
    tri = [(0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 0.0)]
    rot = [tri[1], tri[2], tri[0]]
    flipped = [tri[2], tri[1], tri[0]]
    k1 = C.face_key(tri, 1e-4)
    check("face_key 顺序无关", k1 == C.face_key(rot, 1e-4) and k1 == C.face_key(flipped, 1e-4))
    near = [(0 + 3e-5, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 0.0)]
    check("face_key 1e-4 量化吸收浮点抖动", k1 == C.face_key(near, 1e-4))
    check("face_key 1e-5 时该抖动仍会断开", k1 != C.face_key(near, 1e-5))


def test_read_obj_roundtrip(tmp="/tmp/_uvswap_test.obj"):
    with open(tmp, "w") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\n")
    V, VT, F = C.read_obj(tmp)
    check("read_obj 读出 3 点/3 uv/1 面",
          V.shape == (3, 3) and VT.shape == (3, 2) and len(F) == 1)
    check("read_obj 保留 vt 索引", F[0][1] == [1, 2, 3])
    os.remove(tmp)


def test_read_obj_normalizes_negative_indices():
    tmp = "/tmp/_uvswap_neg_test.obj"
    with open(tmp, "w") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                 "vt 0 0\nvt 1 0\nvt 0 1\n"
                 "f -3/-3 -2/-2 -1/-1\n")
    try:
        V, VT, F = C.read_obj(tmp)
    finally:
        os.remove(tmp)
    check("read_obj 负索引按当前顶点数归一", F == [([1, 2, 3], [1, 2, 3])], repr(F))
    check("read_obj 负索引后坐标可用", V[F[0][0][2] - 1].tolist() == [0.0, 1.0, 0.0]
          and VT[F[0][1][1] - 1].tolist() == [1.0, 0.0])


def test_bake_row_order():
    """左半黑右半白，整幅 UV 一面；新 UV 不动 → 搬完必须还是左黑右白（第 0 行 = 底边）"""
    res = 64
    img = np.zeros((res, res, 3), np.float32)
    img[:, res // 2:] = 1.0
    quad = np.array([np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]),
                     np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 1.0]])])
    out, mask = C.bake_by_faces(quad, quad, img, res, pad_iters=0)
    mid = res // 2
    left = out[res // 4:3 * res // 4, 4:mid - 4].mean()
    right = out[res // 4:3 * res // 4, mid + 4:-4].mean()
    check("bake 左右不串", left < 0.05 and right > 0.95, "left=%.3f right=%.3f" % (left, right))
    check("bake 铺满整幅", mask.mean() > 0.95, "coverage=%.3f" % mask.mean())


def test_bake_direction():
    """新 UV 把 v 翻过来 → 搬完应上下颠倒（检验映射方向，不是原样复制）"""
    res = 48
    img = np.zeros((res, res, 3), np.float32)
    img[: res // 2] = 1.0  # 下半白（v 小）
    old = np.array([np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]),
                    np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 1.0]])])
    newv = old.copy()
    newv[..., 1] = 1.0 - newv[..., 1]  # 整幅上下翻
    out, _ = C.bake_by_faces(old, newv, img, res, pad_iters=0)
    top = out[4:res // 2 - 4].mean()
    bot = out[res // 2 + 4:-4].mean()
    check("bake 跟随 UV 翻转（映射方向对）", top < 0.1 and bot > 0.9, "top=%.2f bot=%.2f" % (top, bot))


def test_checker_orientation():
    img = C.checker_image(128, cells=8)
    check("checker 形状/范围", img.shape == (128, 128, 3) and 0.0 <= img.min() and img.max() <= 1.0)
    check("checker u 边为红（第 0 列，避开角落）", img[4:, 0, 0].all() and img[4:, 0, 1].max() < 0.4)
    check("checker v 边为蓝（第 0 行 = 底边）", img[0, :, 2].all() and img[0, :, 0].max() < 0.4)


def _two_charts(res=96):
    """两块岛拼成方块；旧 UV 连续，纹理竖条纹（模拟发丝）"""
    h = w = 256
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.zeros((h, w, 3), np.float32)
    st = ((xx // 5) % 2).astype(np.float32)
    img[..., 0] = st; img[..., 1] = 1 - st; img[..., 2] = 0.5
    pos = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                    [[1, 0, 0], [1, 1, 0], [0, 1, 0]]], np.float32)
    src = np.array([[[0, 0], [1, 0], [0, 1]],
                    [[1, 0], [1, 1], [0, 1]]], np.float32)
    dst = np.array([[[0, 0], [0.48, 0], [0, 0.48]],
                    [[0.52, 0], [0.52, 0.48], [0.04, 0.48]]], np.float32)
    return img, pos, src, dst, res


def test_feather_is_identity_on_continuous_texture():
    """跨缝羽化是恒等变换：纹理连续时两侧采到同一个旧 UV 颜色，没有跳变可混。

    这条锁住一个结论——「缝邻域软混合」在 bake_by_swap 管线里没有收益，
    能改的只有 padding 和分辨率。若哪天变得不恒等，说明采样口径变了。
    """
    img, pos, src, dst, res = _two_charts()
    a, _m = C.bake_by_faces(src, dst, img, res, pad_iters=3)
    before = C.seam_step(a, dst, pos, res, 0.5)
    b, n = C.feather_across_seams(a.copy(), src, dst, img, pos, res, blend_px=3)
    after = C.seam_step(b, dst, pos, res, 0.5)
    check("羽化确实改到了边界像素", n > 100, "改了 %d 像素" % n)
    check("跨缝跳变不变（羽化是恒等）",
          abs(before["mean"] - after["mean"]) < 0.5,
          "前 %.2f → 后 %.2f" % (before["mean"], after["mean"]))


def test_aniso_padding_grows_along_y():
    """各向异性 padding：沿 y 多走轮能扩到更远，且不能靠跳步（跳步会留洞）"""
    img, pos, src, dst, res = _two_charts(res=64)
    out1, m1 = C.bake_by_faces(src, dst, img, res, pad_iters=2, aniso=(1, 1))
    out3, m3 = C.bake_by_faces(src, dst, img, res, pad_iters=2, aniso=(1, 3))
    col = int(0.25 * res)
    rows1 = np.flatnonzero(m1[:, col]); rows3 = np.flatnonzero(m3[:, col])
    check("(1,3) 的竖向覆盖不少于 (1,1)",
          len(rows3) >= len(rows1), "覆盖行 %d vs %d" % (len(rows3), len(rows1)))


def test_tangent_normal_bake_identity_and_rotation():
    from tools.uv import uv_swap_core as SW
    # 单三角平面 XY，源/目标 UV 都是平面投影；给源法线一个倾斜常量，目标同 UV 时 RGB 应近似不变
    P = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]]], float)
    src_uv = np.array([[[0.1, 0.1], [0.9, 0.1], [0.1, 0.9]]], float)
    dst_uv = src_uv.copy()
    n = np.array([0.3, 0.4, np.sqrt(max(1 - 0.09 - 0.16, 0.0))], float)
    img = np.ones((64, 64, 3), np.float32) * (0.5 + 0.5 * n)[None, None, :]
    out, mask = SW.bake_tangent_normal_by_faces(P, src_uv, dst_uv, img, 96, pad_iters=0)
    assert mask.any()
    got = out[mask].mean(axis=0) * 2.0 - 1.0
    assert np.allclose(got, n, atol=0.03), (got, n)
    # 目标 UV 相对源绕 z(UV 平面内)旋转 90°：目标 x 轴对应源 -y 方向，法线 x/y 分量应旋转
    c = src_uv.mean(axis=1, keepdims=True)
    rel = src_uv - c
    rot = np.stack([-rel[..., 1], rel[..., 0]], axis=-1)
    dst_rot = c + rot
    out2, mask2 = SW.bake_tangent_normal_by_faces(P, src_uv, dst_rot, img, 96, pad_iters=0)
    got2 = out2[mask2].mean(axis=0) * 2.0 - 1.0
    # 法线仍是单位长，且与源法线角度差符合 90° 旋转（world 重建验证）
    fs = SW.tangent_frame_from_tri(P[0], src_uv[0]); ft = SW.tangent_frame_from_tri(P[0], dst_rot[0])
    nw_src = n[0] * fs[0] + n[1] * fs[1] + n[2] * fs[2]
    nw_dst = got2[0] * ft[0] + got2[1] * ft[1] + got2[2] * ft[2]
    nw_src /= np.linalg.norm(nw_src); nw_dst /= np.linalg.norm(nw_dst)
    assert float(np.dot(nw_src, nw_dst)) > 0.99, (nw_src, nw_dst, got2)
    assert not np.allclose(got2[:2], n[:2], atol=0.05), (got2, n)  # 不能直接复制 RGB
    print("OK tangent_normal_bake_identity_and_rotation", got, got2)


def _nw_from_enc(enc, frame):
    n = np.asarray(enc, float) * 2.0 - 1.0
    n = n / max(float(np.linalg.norm(n)), 1e-12)
    return n[0] * frame[0] + n[1] * frame[1] + n[2] * frame[2]


def test_tangent_normal_plane_rotations_and_mirrors():
    """平面单三角：旋转 45/90/180°、U 镜像、V 镜像后，目标 TBN 重建回世界法线必须一致。"""
    from tools.uv import uv_swap_core as SW
    P = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]]], float)
    src_uv = np.array([[[0.1, 0.1], [0.8, 0.15], [0.2, 0.8]]], float)
    n = np.array([0.25, -0.35, np.sqrt(1 - 0.25**2 - 0.35**2)], float)
    img = np.ones((128, 128, 3), np.float32) * (0.5 + 0.5 * n)[None, None, :]
    c = src_uv.mean(axis=1, keepdims=True); rel = src_uv - c
    cases = {'identity': src_uv.copy()}
    for deg in (45, 90, 180):
        th = np.radians(deg); R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
        cases['rot%d' % deg] = c + rel @ R.T
    m = src_uv.copy(); m[..., 0] = 2 * c[..., 0] - m[..., 0]; cases['mirror_u'] = m
    m = src_uv.copy(); m[..., 1] = 2 * c[..., 1] - m[..., 1]; cases['mirror_v'] = m
    fs = SW.tangent_frame_from_tri(P[0], src_uv[0])
    nw_ref = _nw_from_enc(0.5 + 0.5 * n, fs)
    for name, dst_uv in cases.items():
        out, mask, diag = SW.bake_tangent_normal_by_faces(P, src_uv, dst_uv, img, 128, pad_iters=0, return_diag=True)
        core = diag['core']
        assert core.any() and diag['face_id'][core].min() == 0
        got = np.clip(out[core][:, :, None] if out[core].ndim == 1 else out[core], 0, 1)
        mean_enc = out[core].mean(axis=0)
        ft = SW.tangent_frame_from_tri(P[0], dst_uv[0])
        nw = _nw_from_enc(mean_enc, ft)
        nw = nw / max(float(np.linalg.norm(nw)), 1e-12)
        dot = float(np.dot(nw_ref, nw))
        assert dot > 0.999, (name, dot, nw_ref, nw)
        assert np.isfinite(out).all(), name
    # 镜像不是直接复制 RGB：目标 x 分量应相对源值反号
    out_m, core_m, d_m = SW.bake_tangent_normal_by_faces(P, src_uv, cases['mirror_u'], img, 128, pad_iters=0, return_diag=True)
    got_m = out_m[d_m['core']].mean(axis=0) * 2 - 1
    assert abs(float(got_m[0] + n[0])) < 0.05, (got_m, n)
    check("平面旋转/镜像 UV 法线世界重建一致", True)


def test_tangent_normal_tiny_triangle_and_degenerate():
    from tools.uv import uv_swap_core as SW
    P = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]]], float)
    src_uv = np.array([[[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]], float)
    n = np.array([0.2, 0.3, np.sqrt(1 - 0.04 - 0.09)], float)
    img = np.ones((64, 64, 3), np.float32) * (0.5 + 0.5 * n)[None, None, :]
    c = np.array([0.5, 0.5])
    for scale, expect_core in ((1e-4, True), (1e-7, True)):
        u = (c + (src_uv[0] - c) * scale)[None, ...]
        out, mask, diag = SW.bake_tangent_normal_by_faces(P, u, u, img, 64, pad_iters=0, return_diag=True)
        assert np.isfinite(out).all()
        # 极小但非退化三角形不可产生 NaN/乱码；若被光栅化到，应接近源法线
        if diag['core'].any():
            ft = SW.tangent_frame_from_tri(P[0], u[0])
            nw = _nw_from_enc(out[diag['core']].mean(axis=0), ft)
            nw_ref = _nw_from_enc(0.5 + 0.5 * n, SW.tangent_frame_from_tri(P[0], u[0]))
            assert float(np.dot(nw, nw_ref)) > 0.99, (scale, nw, nw_ref)
    # 真退化 UV：frame 为 None，不崩溃且不产生非有限值
    deg = np.array([[[0.5, 0.5], [0.5, 0.5], [0.5, 0.5]]], float)
    out, mask, diag = SW.bake_tangent_normal_by_faces(P, deg, deg, img, 64, pad_iters=0, return_diag=True)
    assert np.isfinite(out).all() and not diag['core'].any()
    check("极小/退化 UV 三角形 TBN 数值稳定", True)


def test_tangent_normal_hard_edge_isolation():
    """90° 硬边两三角各自独立：每片内部法线按自身 TBN 重建，不串到邻片。"""
    from tools.uv import uv_swap_core as SW
    P = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                  [[0, 0, 0], [1, 0, 0], [0, 0, 1]]], float)
    src_uv = np.array([[[0.05, 0.05], [0.45, 0.05], [0.05, 0.45]],
                       [[0.55, 0.05], [0.95, 0.05], [0.55, 0.45]]], float)
    n = np.array([0.2, -0.25, np.sqrt(1 - 0.04 - 0.0625)], float)
    img = np.ones((128, 128, 3), np.float32) * (0.5 + 0.5 * n)[None, None, :]
    out, mask, diag = SW.bake_tangent_normal_by_faces(P, src_uv, src_uv, img, 128, pad_iters=0, return_diag=True)
    for ti in (0, 1):
        core = diag['core'] & (diag['face_id'] == ti)
        assert core.sum() > 20, (ti, int(core.sum()))
        ft = SW.tangent_frame_from_tri(P[ti], src_uv[ti])
        nw = _nw_from_enc(out[core].mean(axis=0), ft)
        nw_ref = _nw_from_enc(0.5 + 0.5 * n, SW.tangent_frame_from_tri(P[ti], src_uv[ti]))
        assert float(np.dot(nw, nw_ref)) > 0.999
    # 两片硬边世界法线不同（不是把同一纹理 RGB 同时当世界法线）
    f0 = SW.tangent_frame_from_tri(P[0], src_uv[0]); f1 = SW.tangent_frame_from_tri(P[1], src_uv[1])
    assert not np.allclose(f0[2], f1[2], atol=0.5)
    check("硬边分片 TBN 独立且不串色", True)


def test_tangent_normal_cross_island_boundary_no_bleed():
    """两块相邻 UV 岛使用不同法线常量；边界/外扩不得把邻居法线混入核心区域。"""
    from tools.uv import uv_swap_core as SW
    P = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                  [[1, 0, 0], [1, 1, 0], [0, 1, 0]]], float)
    src_uv = np.array([[[0.02, 0.02], [0.44, 0.02], [0.02, 0.44]],
                       [[0.56, 0.02], [0.98, 0.02], [0.56, 0.44]]], float)
    img = np.zeros((128, 128, 3), np.float32); img[:] = 0.5
    na = np.array([0.1, 0.0, np.sqrt(1 - 0.01)], float); nb = np.array([-0.5, 0.2, np.sqrt(1 - 0.25 - 0.04)], float)
    h, w = img.shape[:2]; yy, xx = np.mgrid[0:h, 0:w]
    img[(xx / w) < 0.5] = 0.5 + 0.5 * na
    img[(xx / w) >= 0.5] = 0.5 + 0.5 * nb
    out, mask, diag = SW.bake_tangent_normal_by_faces(P, src_uv, src_uv, img, 128, pad_iters=4, return_diag=True)
    for ti, nsrc in ((0, na), (1, nb)):
        core = diag['core'] & (diag['face_id'] == ti)
        assert core.sum() > 100
        ft = SW.tangent_frame_from_tri(P[ti], src_uv[ti])
        nw = _nw_from_enc(out[core].mean(axis=0), ft)
        nw_ref = _nw_from_enc(0.5 + 0.5 * nsrc, ft)
        assert float(np.dot(nw, nw_ref)) > 0.999, (ti, nw, nw_ref)
        # 岛上所有核心像素都只属于本 face id
        assert set(np.unique(diag['face_id'][core]).tolist()) == {ti}
    check("跨岛边界核心区无邻居法线污染", True)


def test_bake_by_faces_diag_face_bary_src_xy():
    """bake_by_faces(return_diag=True) 必须记录每像素 face_id / 重心 / 源 UV 采样点。"""
    src_uv = np.array([[[0.02, 0.02], [0.44, 0.02], [0.02, 0.44]],
                       [[0.56, 0.02], [0.98, 0.02], [0.56, 0.44]]], float)
    dst_uv = src_uv.copy()
    img = np.zeros((64, 64, 3), np.float32)
    img[:, :32] = np.array([1.0, 0.0, 0.0], np.float32)
    img[:, 32:] = np.array([0.0, 0.0, 1.0], np.float32)
    out, mask, diag = C.bake_by_faces(src_uv, dst_uv, img, 64, pad_iters=4, return_diag=True)
    fid = diag['face_id']; bary = diag['bary']; sxy = diag['src_xy']; core = diag['core']
    assert fid.shape == (64, 64) and bary.shape == (64, 64, 3) and sxy.shape == (64, 64, 2)
    for ti in (0, 1):
        pm = core & (fid == ti)
        assert pm.sum() > 100, (ti, int(pm.sum()))
        # 重心坐标非负且和为 1
        b = bary[pm]; assert np.all(b >= -1e-5) and np.allclose(b.sum(axis=1), 1.0, atol=1e-4)
        # 源采样点应落在对应源三角内（凸包内）且与目标 UV 重心一致
        tri = src_uv[ti]
        xy = sxy[pm]
        exp = b @ tri
        assert np.allclose(xy, exp, atol=1e-4), (ti, float(np.abs(xy - exp).max()))
        # 岛内核心像素的 owner 应为该岛 chart
        assert set(np.unique(diag['owner'][pm]).tolist()) == {int(diag['owner'][pm][0])}
    # padding 像素不应伪造 face_id / bary
    pad = ~core & mask
    assert int((fid[pad] >= 0).sum()) == 0 and float(np.abs(bary[pad]).max()) == 0.0
    check("bake_by_faces 诊断字段 face_id/bary/src_xy", True)


def test_tangent_normal_zero_source_and_background_fallback():
    """无效零法线(0.5,0.5,0.5)与未覆盖背景必须回落到切线空间平法线(0.5,0.5,1.0)，不能靠浮点余数随机定向。"""
    from tools.uv import uv_swap_core as SW
    P = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]]], float)
    uv = np.array([[[0.1, 0.1], [0.9, 0.1], [0.1, 0.9]]], float)
    neutral = np.array([0.5, 0.5, 1.0])
    for fill in (0.5, 0.5 + 1e-7):
        img = np.full((64, 64, 3), fill, np.float32)
        out, mask = SW.bake_tangent_normal_by_faces(P, uv, uv, img, 96, pad_iters=0)
        assert mask.any()
        assert np.allclose(out[mask], neutral, atol=1e-3), (fill, out[mask].min(axis=0), out[mask].max(axis=0))
        assert np.allclose(out[~mask], neutral, atol=1e-6), out[~mask].mean(axis=0)
    check("零法线源/背景回落平法线", True)


def test_grow_new_pixel_uses_only_valid_neighbors():
    """外扩新像素只能平均有效邻居，不能把未覆盖处的默认填充值也加进分子。"""
    from tools.uv import uv_swap_core as C
    out = np.full((5, 5, 3), 0.8, np.float32)
    mask = np.zeros((5, 5), bool); owner = np.full((5, 5), -1, np.int64)
    mask[2, 2] = True; out[2, 2] = np.array([0.2, 0.3, 0.4], np.float32); owner[2, 2] = 7
    out2, mask2, owner2 = C._grow(out.copy(), mask.copy(), owner.copy(),
                                   [(1, 0), (-1, 0), (0, 1), (0, -1)], 1)
    for y, x in ((2, 1), (2, 3), (1, 2), (3, 2)):
        assert mask2[y, x] and owner2[y, x] == 7
        assert np.allclose(out2[y, x], [0.2, 0.3, 0.4], atol=1e-6), (y, x, out2[y, x])
    check("_grow 新像素只平均有效邻居", True)


for fn in list(globals().values()):
    if callable(fn) and getattr(fn, "__name__", "").startswith("test_"):
        fn()

_NTESTS = sum(1 for _v in globals().values()
              if callable(_v) and getattr(_v, "__name__", "").startswith("test_"))
print("\n%d/%d PASS" % (_NTESTS - len(FAIL), _NTESTS) if not FAIL else "\nFAILED: %s" % FAIL)
sys.exit(1 if FAIL else 0)
