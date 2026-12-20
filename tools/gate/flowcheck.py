#!/usr/bin/env python3
"""flowcheck — 流程完整性体检：按 S0..S6 逐阶段验证，抓「漏步骤/带病前进」。

为什么需要：芳乃实测（docs/405）——budget 只看面/骨数字，S0 碎壳体、S3 事后 UV
两个病根一路带到 S5 贴图才炸（反投 55% / Tripo 马赛克），回溯浪费三整轮。
本命令把误差链变成顺序扫描：每个阶段一个硬指标，第一次亮红的位置 = 漏步骤的位置。

用法:
  python _rigcheck/flowcheck.py <资产目录或OBJ/GLB路径> [--json out.json]

判定原则（与 AGENTS.md 一致）:
  - 数字只认事实读数，不猜；
  - 亮红 = 「该阶段产物不适合进下一阶段」，不是「资产坏」；
  - OBJ/混合资产优先（贴图/拆件管线主吃 OBJ），GLB 只查绑定侧。
"""
import os as _path_boot_os, sys as _path_boot_sys  # noqa: E402
_path_boot_sys.path.insert(0, _path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import sys, os, json, argparse, subprocess, re
from collections import defaultdict
from pathlib import Path

HERE = str(TOOL_REPO_ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from proc_io import py_argv  # noqa: E402
from infrastructure.registry.blender_path import try_find  # noqa: E402  Blender 发现的唯一实现
from infrastructure.registry.pipeline_spec import FLOWCHECK_STAGES  # noqa: E402  阶段顺序单源
from diagnostics.probes import obj_peek  # noqa: E402  （R10-F9：OBJ 解析唯一实现，obj_stats 复用）
from tools.uv import uv_peek  # noqa: E402  （147 B5：UV 岛数唯一实现）
from rigcheck_util import (ensure_utf8_stdio, ledger_path, auto_bind_root,  # noqa: E402
                           read_json,
                           load_obj_faces, write_json, run_capture)  # noqa: E402
ensure_utf8_stdio()


def face_has_uv(tokens):
    """f 行 token 是否带纹理坐标：`v/vt` 或 `v/vt/vn` 算；`v//vn` 只有法线，不算。

    旧实现只看行里有没有 `/`，于是 `f 1//1 2//2 3//3` 被当成有 UV——丛雨生成源
    0 条 vt 却报 100% 覆盖率的来源（R41-F6）。
    """
    for tok in tokens:
        parts = tok.split('/')
        if len(parts) >= 2 and parts[1] != '':
            return True
    return False


def obj_stats(obj_path):
    """OBJ 拓扑统计：复用 obj_peek.peek（唯一解析实现，R10-F9），只补 UV 两数。

    S0/S1 用**焊后**口径：`peek` 的 `components` 是原始索引块数，生成源逐面拆点时会
    虚高（丛雨 852 vs 焊后 42）。判据文字一直写「焊后应 < 60」，代码此前读的是原始数。
    UV 覆盖率按 token 判定，`v//vn` 不算有 UV；UV 岛数走 `uv_island_count` 的焊后映射。
    """
    r = obj_peek.peek(obj_path)
    uv_faces, islands, uv_err = _uv_stats(obj_path)
    return {
        'verts': r['verts'], 'weld_verts': r['weld_verts'], 'faces': r['faces'],
        'tris': r['tri_equiv'],
        'components': r['weld_components'], 'components_raw': r['components'],
        'uv_faces': uv_faces,
        'uv_coverage': uv_faces / r['faces'] if r['faces'] else 0.0,
        'uv_islands': islands, 'uv_island_err': uv_err,
    }


def _uv_stats(obj_path):
    """(带 UV 面数, 焊后 UV 岛数, 错误) —— 一次 parse_uv + 一次焊接映射。

    无 vt 的 OBJ 返回 `(0, 0, None)`；岛数调用方在覆盖率为 0 时按「不适用」处理，
    不让 `0 岛 <= 60` 冒充 PASS。
    """
    try:
        faces_v, faces_vt, vt, v_count, _mtl, _tex = uv_peek.parse_uv(obj_path)
        uv_faces = sum(1 for ft in faces_vt if ft and all(t is not None for t in ft))
        if not vt:
            return uv_faces, 0, None
        remap = load_obj_faces(obj_path)[3]
        islands = uv_peek.uv_island_count(faces_v, faces_vt, vt, v_count,
                                          weld_remap=remap)
        return uv_faces, islands, None
    except Exception as e:
        return 0, None, str(e)[:60]

# Blender 路径统一走 blender_path.try_find()（RIGCHECK_BLENDER / BLENDER_EXE 都认），
# 不再在这里硬编码版本——硬编码 5.2 在换版本时会让 uv_island_count 静默失败。

def uv_island_count(obj_path):
    """兼容入口：返回 (焊后 UV 岛数, 错误)。口径与 `obj_stats` 的 `_uv_stats` 同源。"""
    _faces, islands, err = _uv_stats(obj_path)
    return islands, err


def _glb_gate_probe(glb_path):
    """跑一次 glb_gate，返回 (rc, 单件读数, joints)。

    rc>=2 = glb_gate 自己崩了，S2/S4 读数不可信（调用方单独亮红）；
    rc=1 是「判定 FAIL 但报告有效」，照读。读数文件用系统临时文件，读完即删。
    """
    import tempfile
    fd, gj_path = tempfile.mkstemp(prefix='flowcheck_glb_', suffix='.json')
    os.close(fd)
    try:
        g = run_capture(py_argv(os.path.join(HERE, 'tools/glb/glb_gate.py'), glb_path, '--out', gj_path), timeout=600, encoding='utf-8', errors='replace')
        gate_rc = g.returncode
    except Exception:
        gate_rc = -1
    gj, joints = {}, None
    if os.path.exists(gj_path):
        try:
            rep = read_json(gj_path)
            # glb_gate --out 写的是**报告包装体** {counts, records[], ...}，
            # 单文件读数在 records[0]。
            gj = (rep.get('records') or [{}])[0] if 'records' in rep else rep
            joints = gj.get('joints', 0)
        except (OSError, ValueError, TypeError, AttributeError, IndexError):
            pass
        finally:
            try:
                os.remove(gj_path)
            except OSError:
                pass
    return gate_rc, gj, joints


def _stage_context(obj_st, glb_path, s3_target, topo_hard):
    """收集 check_stage 各检查项所需读数（外部副作用只在这里发生）。"""
    has_glb = bool(glb_path and os.path.exists(glb_path))
    gate_rc, gj, joints = (None, {}, None)
    if has_glb:
        gate_rc, gj, joints = _glb_gate_probe(glb_path)
    return {'obj_st': obj_st, 's3_target': s3_target, 'topo_hard': topo_hard,
            'has_glb': has_glb, 'gate_rc': gate_rc, 'gj': gj, 'joints': joints}


_REMESH_HINT = ('补救：回 S0 重生成（--face-count 60000 控面）或拓扑后分件'
                '（茅场序 docs/014 §5.3）；入口命令见 docs/003 S0；'
                '本地无解再联网搜 "quad remesh weld manifold fix"')


def _chk_s0_components(c):
    """S0/S1：拓扑健康（焊后口径，R41-F6）。"""
    st = c['obj_st']
    if st is None:
        return ()
    comp, topo_hard = st['components'], c['topo_hard']
    if topo_hard:
        ok = comp <= 60
        hint = (f'>60 = 生成端碎片遗产未清（原始索引 {st.get("components_raw", "?")} 块）。'
                + _REMESH_HINT) if comp > 60 else ''
    else:
        ok = None
        hint = '已有交付指针：拓扑只披露不拦（下游已证明可绑）' if comp > 60 else ''
    return (('OBJ 连通块数（0.1mm 焊后应 < 60，茅场少岛大块口径）',
             comp, ok, hint),)


def _chk_s1_frag_ratio(c):
    """S1：每千焊后顶点碎块数。"""
    st = c['obj_st']
    if st is None:
        return ()
    verts = st.get('weld_verts') or st['verts']
    frag_ratio = st['components'] / max(verts / 1000, 1)  # 判据用未取整值
    topo_hard = c['topo_hard']
    ok = (frag_ratio < 2) if topo_hard else None
    if topo_hard and frag_ratio >= 2:
        hint = '偏高 = 焊接后仍留碎片。' + _REMESH_HINT
    else:
        hint = ''
    return (('非流形/碎块率（每千焊后顶点块数 < 2）',
             round(frag_ratio, 2), ok, hint),)


def _chk_s3_uv_obj(c):
    """S3：无交付指针时判生成源 OBJ 的 UV 覆盖/岛数。"""
    st = c['obj_st']
    if st is None or c['s3_target'] != 'obj':
        return ()
    uv_cov = st['uv_coverage']
    islands = st.get('uv_islands')
    uv_err = st.get('uv_island_err')
    cov_row = ('UV 覆盖率（带 vt 的面占比，应 > 0.9）',
               round(uv_cov, 3), uv_cov > 0.9,
               ('无 vt 或 UV 是事后补/没展；贴图管线上游失格' if uv_cov <= 0.9 else ''))
    if islands is None:
        return (cov_row, ('UV 岛数（< 60 为宜；茅场少岛大块口径）',
                          f'ERR({(uv_err or "unknown")[:40]})', None,
                          '环境/解析问题：不判过也不判红；修好读取后重跑'))
    if uv_cov <= 0:
        return (cov_row, ('UV 岛数（无 UV，不适用）', '—', None,
                          'OBJ 没有 vt：先展 UV 再数岛；覆盖率一行已亮红'))
    if islands == 0:
        return (cov_row, ('UV 岛数（自洽性）', 0, False,
                          '覆盖率 > 0 但岛数 = 0 = 解析自洽性错误：查 UV 读取/文件，别当 PASS'))
    ok_isl = islands <= 60
    hint = ('碎岛过多 = 反投/逐岛贴图必翻车。补救：分件后逐件展 UV'
            '（docs/014 §5.3），或贴图走手办图+像素对齐路线（docs/405 步骤 1-4）；'
            '本地无解再联网搜 "auto uv segmentation low island count"') if not ok_isl else ''
    return (cov_row,
            ('UV 岛数（< 60 为宜；茅场少岛大块口径）', islands, ok_isl, hint))


def _chk_s3_uv_info(c):
    """有 files.glb 指针：OBJ 源 UV 只出信息行，不参与 S3 判词。"""
    st = c['obj_st']
    if st is None or c['s3_target'] == 'obj':
        return ()
    uv_cov = st['uv_coverage']
    islands = st.get('uv_islands')
    return (('OBJ 源 UV（信息位，不判）',
             f'覆盖 {uv_cov:.1%} / 岛 {islands if islands is not None else "ERR"}', None,
             '有 files.glb 指针：S3 判指针 GLB；此数只说明生成源 OBJ 是否已展 UV'),)


def _chk_s2_gate_rc(c):
    if not c['has_glb'] or c['gate_rc'] in (0, 1):
        return ()
    return (('GLB 闸门运行失败', f'rc={c["gate_rc"]}', False,
             'glb_gate 非判定退出（崩溃/启动失败）：S2/S4 读数不可信，先修环境/命令'),)


def _chk_s2_joints(c):
    if not c['has_glb']:
        return ()
    skin_ok = bool(c['joints'])
    hint = ('0/None = 该 GLB 无骨架：引擎/动画交付须用 绑定成品/ 的带骨架版；'
            '若本身就该有骨架 → 回 S2 绑骨（AGENTS §新资产绑骨入口）') if not skin_ok else ''
    return (('GLB joints > 0（有骨架）', c['joints'], skin_ok, hint),)


def _chk_s2_anatomy(c):
    """S2 第二问：骨在不在、权重在不在**主骨**上（docs/130）。"""
    if not c['has_glb']:
        return ()
    anat = (c['gj'] or {}).get('anatomy') or {}
    if anat:
        bad = [f for f in anat.get('flags', [])
               if f.startswith(('TWIST_FED', 'EMPTY_CHAIN'))]
        hint = (('主骨几乎不背权重：形变靠 twist 子骨或整族空链，引擎里「能动但不弯」。'
                 '不在坏权重上增量修补（docs/130）——重绑或换件；'
                 '读数见 glb_gate 的 anatomy.families' + '；' + ' / '.join(bad[:3]))
                if bad else '')
        return (('主骨承载（TWIST_FED / EMPTY_CHAIN 应为 0）',
                 len(bad), not bad, hint),)
    return (('主骨承载（未读到 anatomy）', '-', True,
             'glb_gate 旧版报告，重跑一次即得'),)


def _chk_s3_glb_texture(c):
    """S3 第三问：材质在、贴图不在 = 白模交付（docs/135 §五#2）。"""
    if not c['has_glb']:
        return ()
    mats, imgs = c['gj'].get('materials') or 0, c['gj'].get('images') or 0
    if not mats:
        return ()
    if c['s3_target'] == 'obj':
        return (('GLB 贴图（信息位，未登记指针）',
                 f'{mats} mat / {imgs} img', None,
                 '无 files.glb 指针：S3 判 OBJ 源；此 GLB 不参与判词，'
                 '要让它成为交付件先登记 files.glb'),)
    return (('材质带贴图（materials>0 时 images 应 >0）',
             f'{mats} mat / {imgs} img', imgs > 0,
             '有材质但零贴图＝白模交付：贴图源文件多半已从盘上消失（导出时报 '
             'PACK_FAIL|missing）。别在材质里塞纯色糊过去——找回源图或从上游件重烘'
             if imgs == 0 else ''),)


def _chk_s4_anim_live(c):
    """S4：动作是活的还是常量（docs/133）。"""
    if not c['has_glb']:
        return ()
    keys = c['gj'].get('anim_keys') or []
    if not keys:
        return ()
    dead = [x['name'] for x in keys if x['max_keys'] <= 2]
    hint = ('常量动作：引擎里播起来不动。修：重导出前把骨架所有 pose bone '
            'rotation_mode 设为 QUATERNION（四元数键在欧拉骨上被静默忽略）'
            '——' + ' / '.join(dead[:3])) if dead else ''
    return (('动作非常量（每段至少一条通道 >2 帧）',
             f'{len(keys)} 段/死 {len(dead)}', not dead, hint),)


def _chk_s2_glb_absent(c):
    if c['has_glb']:
        return ()
    return (('GLB 未提供（可选：贴图管线主吃 OBJ）', '-', True, ''),)


# 检查表：顺序即输出顺序（状态机语义）；阶段标签只在表里声明一次（functions 只回
# 4 元组 name/value/ok/hint），并与 pipeline_spec.FLOWCHECK_STAGES 同源校验。
# 新增一项 = 在表里加一行，不再往 check_stage 里补 if / out.append。
STAGE_CHECKS = (
    ('S0/S1', 's0_components', _chk_s0_components),
    ('S1', 's1_frag_ratio', _chk_s1_frag_ratio),
    ('S3', 's3_uv_obj', _chk_s3_uv_obj),
    ('S3', 's3_uv_info', _chk_s3_uv_info),
    ('S2', 's2_gate_rc', _chk_s2_gate_rc),
    ('S2', 's2_joints', _chk_s2_joints),
    ('S2', 's2_anatomy', _chk_s2_anatomy),
    ('S3', 's3_glb_texture', _chk_s3_glb_texture),
    ('S4', 's4_anim_live', _chk_s4_anim_live),
    ('S2', 's2_glb_absent', _chk_s2_glb_absent),
)
_bad_stages = sorted({st for st, _cid, _fn in STAGE_CHECKS if st not in FLOWCHECK_STAGES})
if _bad_stages:
    raise ValueError(f'flowcheck STAGE_CHECKS 含 pipeline_spec.FLOWCHECK_STAGES 未登记阶段: {_bad_stages}')


def check_stage(obj_st, glb_path, obj_path=None, s3_target=None, topo_hard=True):
    """返回 [(stage, name, value, ok, hint)]，顺序即状态机。

    R38-F34：obj_st 可为 None（单给 .glb 的调用形态）——跳过 S0/S1，**GLB 侧照判**
    （S2 骨架/主骨承载、S3 贴图、S4 动作）。

    R41-F6：S3 的判据对象由 `s3_target` 明确：
      - `glb` = 有 `files.glb` 指针，S3 判指针 GLB 的贴图；OBJ 源 UV 只出信息行（ok=None）；
      - `obj` = 没有交付指针，S3 判生成源 OBJ 的 UV 覆盖/岛数；GLB 贴图只出信息行。
    这样不会让「未展 UV 的生成源 OBJ」和「已带贴图的交付 GLB」互相冒充。
    """
    if s3_target is None:
        s3_target = ('obj' if obj_st is not None else
                     ('glb' if glb_path and os.path.exists(glb_path) else None))
    ctx = _stage_context(obj_st, glb_path, s3_target, topo_hard)
    out = []
    for stage, _cid, build in STAGE_CHECKS:
        for row in build(ctx):
            out.append((stage,) + tuple(row))
    return out

def _rel_in_ledger(tgt, ledger_root, rel):
    """账本里的相对路径 → 绝对路径。

    候选基准：资产目录本身 + 成品区根（+成品区根/<资产名>）；
    相对路径两种写法都试——带资产名前缀（dist 账本）与不带（生成源相对资产根）：
    生成源字节住资源区（rigcheck-assets），成品字节住成品区（rigcheck-dist），
    账本在 dist、但 gen_obj 要按资源区根解析才找得到。"""
    if not rel:
        return None
    rel = str(rel).replace('\\', '/')
    if os.path.isabs(rel):
        return rel if os.path.exists(rel) else None
    asset = os.path.basename(os.path.normpath(tgt))
    bases = [os.path.normpath(tgt)]
    if ledger_root:
        bases += [os.path.normpath(ledger_root), os.path.join(ledger_root, asset)]
    cands = []
    for b in bases:
        cands.append(os.path.join(b, rel))
        if asset and rel.startswith(asset + '/'):
            cands.append(os.path.join(b, rel[len(asset) + 1:]))
    return next((c for c in cands if os.path.exists(c)), None)


def resolve_targets(target):
    """目录/单文件 → {obj, glb, glb_is_pointer, s3_target, obj_registered, ledger}。

    R41-F6：S3 的判据对象必须按「有没有交付指针」定，而不是抓目录里第一个 OBJ：
      - `files.glb` 在盘 → `s3_target='glb'`（S3 判指针 GLB 的贴图）；
      - 没有指针但有 OBJ → `s3_target='obj'`（S3 判生成源 UV）；
      - 只有 GLB → `s3_target='glb'`。
    OBJ 优先用 `files.gen_obj`（若登记）；没登记才回退第一个非 .work OBJ，并标
    `obj_registered=False`，让调用方在输出里说明这是「未登记的目录首件」。
    """
    obj_path = glb_path = None
    glb_is_pointer = False
    obj_registered = False
    ledger = None
    if not os.path.isdir(target):
        if target.endswith('.obj'):
            obj_path = target
        elif target.endswith('.glb'):
            glb_path = target
            glb_is_pointer = True          # 显式给 GLB = 调用方指定它作判据对象
        s3 = 'glb' if glb_path else ('obj' if obj_path else None)
        return {'obj': obj_path, 'glb': glb_path, 'glb_is_pointer': glb_is_pointer,
                's3_target': s3, 'obj_registered': obj_registered, 'ledger': ledger}

    tgt = os.path.abspath(target)
    glbs, objs = [], []
    for root, _, files in os.walk(tgt):
        for fn in files:
            if fn.endswith('.obj'): objs.append(os.path.join(root, fn))
            if fn.endswith('.glb'): glbs.append(os.path.join(root, fn))

    # 账本可能在成品区（2026-12-03 分层）；dist 账本的 files 相对 dist 根，
    # 老资产根账本则相对资产目录——两个基准都试。
    ptr = Path(ledger_path(Path(tgt), auto_bind_root(Path(tgt).parent)))
    ledger_root = None
    files = {}
    if ptr.exists():
        ledger = str(ptr)
        ledger_root = os.path.dirname(os.path.dirname(str(ptr)))
        try:
            files = read_json(ptr).get('files', {}) or {}
        except Exception:
            files = {}

    # OBJ：先认 gen_obj，再回退目录首件（排除 .work/ 实验中间件，R38-F35）
    p = files.get('gen_obj')
    if isinstance(p, dict):
        p = p.get('raw') or p.get('path')
    obj_path = _rel_in_ledger(tgt, ledger_root, p)
    obj_registered = bool(obj_path)
    if obj_path is None:
        obj_path = next((x for x in objs if '.work' not in x), objs[0] if objs else None)

    # GLB：先认 files.glb 指针；找不到才回退 绑定成品/ 首件（仍标非指针）
    p = files.get('glb')
    if isinstance(p, dict):
        p = p.get('raw') or p.get('path')
    glb_path = _rel_in_ledger(tgt, ledger_root, p)
    glb_is_pointer = bool(glb_path)
    if glb_path is None:
        glb_path = next((x for x in glbs if '绑定成品' in x), glbs[0] if glbs else None)

    s3 = 'glb' if glb_is_pointer else ('obj' if obj_path else ('glb' if glb_path else None))
    return {'obj': obj_path, 'glb': glb_path, 'glb_is_pointer': glb_is_pointer,
            's3_target': s3, 'obj_registered': obj_registered, 'ledger': ledger}


def main(argv=None):
    """argv 显式传入可直接跑单资产；不给则取 sys.argv（CLI）。返回 0/1。"""
    ap = argparse.ArgumentParser()
    ap.add_argument('target')
    ap.add_argument('--json', dest='json_out')
    a = ap.parse_args(argv)
    target = a.target
    tg = resolve_targets(target)
    obj_path, glb_path = tg['obj'], tg['glb']
    glb_is_pointer, s3_target = tg['glb_is_pointer'], tg['s3_target']
    # R38-F34 附带：显式给了路径却不存在 = 调用错误，不许静默落成「全绿」。
    if obj_path and not os.path.exists(obj_path):
        print(f"flowcheck: OBJ 路径不存在：{obj_path}")
        return 1
    if glb_path and not os.path.exists(glb_path):
        print(f"flowcheck: GLB 路径不存在：{glb_path}")
        return 1
    if not obj_path:
        print('flowcheck: 没找到 OBJ（贴图管线的第一交付物），只查 GLB 侧')
        if glb_path and os.path.exists(glb_path):
            # R38-F34：GLB 侧必须真判（骨架/主骨承载/贴图/动作），不许落占位行。
            rows = check_stage(None, glb_path, None, s3_target='glb')
        else:
            rows = [('S0-S3', '无 OBJ 可查', '-', True, '给目录或 .obj 路径可查拓扑/UV')]
    else:
        if os.path.isdir(target) and not tg['obj_registered']:
            print(f'flowcheck: OBJ = {obj_path}  ← 目录首件（账本未登记 gen_obj，仅供参考）')
        elif os.path.isdir(target):
            print(f'flowcheck: OBJ = {obj_path}  ← 账本 gen_obj')
        else:
            print(f'flowcheck: OBJ = {obj_path}  ← 显式指定文件')
        st = obj_stats(obj_path)
        print(f'  顶点 {st["verts"]} / 面 {st["faces"]} / 三角 {st["tris"]} / '
              f'连通块(焊后) {st["components"]} / UV 占比 {st["uv_coverage"]:.2%}')
        # 有交付指针 = 下游（glb_gate/绑定）已证明可绑：拓扑数只披露不拦；
        # 没指针的进行中资产照旧硬判（flowcheck 的存在意义 = 拦「带病进下一阶段」）。
        topo_hard = not glb_is_pointer
        rows = check_stage(st, glb_path, obj_path, s3_target=s3_target, topo_hard=topo_hard)
    print()
    first_red = True
    out_json = []
    for stage, name, val, ok, hint in rows:
        if ok is None:
            mark = 'SKIP'          # 未判定（环境缺失等）：不判过、也不判红
        elif ok:
            mark = 'PASS'
        elif first_red:
            mark = 'FAIL'          # 第一次亮红即「漏步骤点」
            first_red = False
        else:
            mark = 'WARN'
        line = f'[{mark}] {stage:<8} {name}: {val}'
        if hint: line += f'\n         ↳ {hint}'
        print(line)
        out_json.append({'stage': stage, 'check': name, 'value': str(val),
                         'ok': ok, 'first_red': mark == 'FAIL', 'hint': hint})
    if first_red:
        print('\n结论：全绿。各阶段产物符合进入下一阶段的口径。')
    else:
        print('\n结论：存在首次亮红项——它就是「漏步骤」的位置，先修它，别跳过继续。')
    if a.json_out:
        write_json(a.json_out, out_json, indent=1)
    # 退出码：原先隐性返回 None → CLI 永远 0，doctor 收不到结论（2026-11-29 修）
    return 0 if first_red else 1

if __name__ == '__main__':
    sys.exit(main())
