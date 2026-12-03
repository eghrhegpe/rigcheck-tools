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
import sys, os, json, argparse, subprocess, re
from collections import defaultdict
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from blender_path import try_find  # noqa: E402  Blender 发现的唯一实现
import obj_peek  # noqa: E402  （R10-F9：OBJ 解析唯一实现，obj_stats 复用）
import uv_peek  # noqa: E402  （147 B5：UV 岛数唯一实现）
from rigcheck_util import ensure_utf8_stdio, ledger_path, auto_bind_root  # noqa: E402  （GBK 管道下 ↳/⬜ 会崩，2026-11-30 实测；账本权威在 dist 2026-12-03）
ensure_utf8_stdio()

def obj_stats(obj_path):
    """OBJ 拓扑统计：复用 obj_peek.peek（唯一解析实现，R10-F9），只补 uv_coverage。

    此前这里自写了一份并查集 OBJ 解析（与 obj_peek 两套口径并存，漂移风险）。
    peek 提供 verts/faces/tri_equiv/components；uv_faces 是 flowcheck 特有指标在此补算。
    """
    r = obj_peek.peek(obj_path)
    uv_faces = 0
    with open(obj_path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            if line.startswith('f ') and '/' in line:
                uv_faces += 1
    return {
        'verts': r['verts'], 'faces': r['faces'], 'tris': r['tri_equiv'],
        'components': r['components'], 'uv_faces': uv_faces,
        'uv_coverage': uv_faces / r['faces'] if r['faces'] else 0.0,
    }

# Blender 路径统一走 blender_path.try_find()（RIGCHECK_BLENDER / BLENDER_EXE 都认），
# 不再在这里硬编码版本——硬编码 5.2 在换版本时会让 uv_island_count 静默失败。

def uv_island_count(obj_path):
    """数 UV 岛（147 B5：改吃 uv_peek 纯 Python 同口径实现，免开 Blender）。

    旧版内联 30 行 bpy 脚本跑 blender -b 数岛——启动 1~2s/资产且与 uv_peek 双实现并存。
    口径（loop 邻接 + 同顶点同 UV 合并，round 4）在 uv_peek.uv_island_count 唯一定义。
    返回 (岛数, 错误)——签名兼容旧调用方。
    """
    try:
        faces_v, faces_vt, vt, v_count, _mtl, _tex = uv_peek.parse_uv(obj_path)
        n = uv_peek.uv_island_count(faces_v, faces_vt, vt, v_count)
        return (n, None)
    except Exception as e:
        return (None, str(e)[:60])


def check_stage(obj_st, glb_path, obj_path=None):
    """返回 [(stage, name, value, ok, hint)]，顺序即状态机。

    R38-F34：obj_st 可为 None（单给 .glb 的调用形态）——跳过 S0/S1/S3 的 OBJ 行，
    **GLB 侧照判**（S2 骨架/主骨承载、S3 贴图、S4 动作）。原先单 GLB 模式根本不调
    本函数，带骨架的 GLB 也恒报「全绿」。
    """
    out = []
    if obj_st is not None:
            # S0/S1：拓扑健康（唯一 OBJ 来源事实）
        comp = obj_st['components']
        verts = obj_st['verts']
        frag_ratio = comp / max(verts / 1000, 1)  # 每千顶点碎块数
        remesh = ('补救：回 S0 重生成（--face-count 60000 控面）或拓扑后分件'
                  '（茅场序 docs/014 §5.3）；入口命令见 docs/003 S0；'
                  '本地无解再联网搜 "quad remesh weld manifold fix"')
        out.append(('S0/S1', 'OBJ 连通块数（焊后应 < 60，茅场少岛大块口径）',
                    comp, comp <= 60,
                    '>60 = 生成端碎片遗产未清。' + remesh if comp > 60 else ''))
        out.append(('S1', '非流形/碎块率（每千顶点块数 < 2）',
                    round(frag_ratio, 2), frag_ratio < 2,
                    ('偏高 = 焊接后仍留碎片。' + remesh) if frag_ratio >= 2 else ''))
        # S3：UV 覆盖
        uv_cov = obj_st['uv_coverage']
        out.append(('S3', 'UV 覆盖率（带 vt 的面占比，应 > 0.9）',
                    round(uv_cov, 3), uv_cov > 0.9,
                    '低 = UV 是事后补或没展；贴图管线上游失格' if uv_cov <= 0.9 else ''))
        # UV 岛数：贴图反投/逐岛工具的生死指标（芳乃实测 1294 岛 = 反投 55% 根因）
        islands, err = uv_island_count(obj_path) if obj_path else (None, 'no obj path')
        if islands is None:
            out.append(('S3', 'UV 岛数（< 60 为宜；茅场少岛大块口径）', f'ERR({err[:40]})',
                        None, '环境问题（Blender 未找到/读取失败）：不判过也不判红；装好 Blender 后重跑'))
        else:
            ok_isl = islands <= 60
            out.append(('S3', 'UV 岛数（< 60 为宜；茅场少岛大块口径）', islands, ok_isl,
                        ('碎岛过多 = 反投/逐岛贴图必翻车。补救：分件后逐件展 UV'
                         '（docs/014 §5.3），或贴图走手办图+像素对齐路线（docs/405 步骤 1-4）；'
                         '本地无解再联网搜 "auto uv segmentation low island count"')
                        if not ok_isl else ''))
    # S2/S4：GLB 侧（有才查）
    if glb_path and os.path.exists(glb_path):
        # R38/218：这是单次诊断的中间件，读数**不进 reports/ 根级**（根级冻结，新读数进
        # defect/part/<资产>/）。用系统临时文件，读完即删——原先落 reports/_flowcheck_glb.json，
        # 一跑就多一个根级散件（toollint/reports-root-frozen 当场红）。
        import tempfile
        fd, gj_path = tempfile.mkstemp(prefix='flowcheck_glb_', suffix='.json')
        os.close(fd)
        # R38-F36：返回码进判定——rc>=2 = glb_gate 自己崩了，S2/S4 读数不可信（单独亮红）；
        # rc=1 是「判定 FAIL 但报告有效」，照读。`sh()` 把非零一律吞成 None，分不出这两种。
        try:
            g = subprocess.run([sys.executable, os.path.join(HERE, 'glb_gate.py'),
                                glb_path, '--out', gj_path],
                               capture_output=True, text=True, timeout=600,
                               encoding='utf-8', errors='replace')
            gate_rc = g.returncode
        except Exception:
            gate_rc = -1
        if gate_rc not in (0, 1):
            out.append(('S2', 'GLB 闸门运行失败', f'rc={gate_rc}', False,
                        'glb_gate 非判定退出（崩溃/启动失败）：S2/S4 读数不可信，先修环境/命令'))
        joints = None
        gj = {}
        if os.path.exists(gj_path):
            try:
                rep = json.load(open(gj_path, encoding='utf-8'))
                # glb_gate --out 写的是**报告包装体** {counts, records[], ...}，
                # 单文件读数在 records[0]。早先这里按顶层读 joints，恒得 0，
                # 于是「有骨架」这一行在带骨架的资产上也亮 WARN —— 假红灯。
                gj = (rep.get('records') or [{}])[0] if 'records' in rep else rep
                joints = gj.get('joints', 0)
            except Exception:
                pass
            finally:
                try:
                    os.remove(gj_path)
                except OSError:
                    pass
        skin_ok = bool(joints)
        out.append(('S2', 'GLB joints > 0（有骨架）', joints, skin_ok,
                    ('0/None = 该 GLB 无骨架：引擎/动画交付须用 绑定成品/ 的带骨架版；'
                     '若本身就该有骨架 → 回 S2 绑骨（AGENTS §新资产绑骨入口）')
                    if not skin_ok else ''))
        # S2 第二问：骨在不在、权重在不在**主骨**上（docs/130）。
        # 骨数>0 只说明「有骨架」；四肢主骨零权重时骨架在、权重也在，但肢体只能整块刚性平移。
        # 形变探针查不出这一层（量的是边长拉伸，刚性转动拉伸为 0），所以必须单独一行。
        anat = (gj or {}).get('anatomy') or {}
        if anat:
            bad = [f for f in anat.get('flags', [])
                   if f.startswith(('TWIST_FED', 'EMPTY_CHAIN'))]
            out.append(('S2', '主骨承载（TWIST_FED / EMPTY_CHAIN 应为 0）',
                        len(bad), not bad,
                        ('主骨几乎不背权重：形变靠 twist 子骨或整族空链，引擎里「能动但不弯」。'
                         '不在坏权重上增量修补（docs/130）——重绑或换件；'
                         '读数见 glb_gate 的 anatomy.families' + '；' + ' / '.join(bad[:3]))
                        if bad else ''))
        else:
            out.append(('S2', '主骨承载（未读到 anatomy）', '-', True,
                        'glb_gate 旧版报告，重跑一次即得'))
        # S3 第三问：材质在、贴图不在 = 白模交付（docs/135 §五#2）。
        # 小春 17:39 那版起就是 images=0 / materials=1，材质里 baseColorTexture 为 None，
        # 而四条闸门没有一条把「有材质但零贴图」当红项 —— 它在引擎里是纯灰模。
        # 放进 flowcheck 而不是全树闸门：全树 62 件里 14 件命中，大半是 upstream 示例
        # 与已废弃的中间版本（congyu_animated / *_rigged_v2 …），整树报会把真问题淹掉。
        mats, imgs = gj.get('materials') or 0, gj.get('images') or 0
        if mats:
            out.append(('S3', '材质带贴图（materials>0 时 images 应 >0）',
                        f'{mats} mat / {imgs} img', imgs > 0,
                        '有材质但零贴图＝白模交付：贴图源文件多半已从盘上消失（导出时报 '
                        'PACK_FAIL|missing）。别在材质里塞纯色糊过去——找回源图或从上游件重烘'
                        if imgs == 0 else ''))
        # S4：动作是活的还是常量（docs/133）。
        # GLB 里 channels=219 看着一切正常，但整段没一条通道超过 2 帧 = 定格。
        keys = gj.get('anim_keys') or []
        if keys:
            dead = [x['name'] for x in keys if x['max_keys'] <= 2]
            out.append(('S4', '动作非常量（每段至少一条通道 >2 帧）',
                        f"{len(keys)} 段/死 {len(dead)}", not dead,
                        ('常量动作：引擎里播起来不动。修：重导出前把骨架所有 pose bone '
                         'rotation_mode 设为 QUATERNION（四元数键在欧拉骨上被静默忽略）'
                         '——' + ' / '.join(dead[:3])) if dead else ''))
    else:
        out.append(('S2', 'GLB 未提供（可选：贴图管线主吃 OBJ）', '-', True, ''))
    return out

def main(argv=None):
    """argv 显式传入可直接跑单资产；不给则取 sys.argv（CLI）。返回 0/1。"""
    ap = argparse.ArgumentParser()
    ap.add_argument('target')
    ap.add_argument('--json', dest='json_out')
    a = ap.parse_args(argv)
    target = a.target

    # 找 OBJ：目录则抓第一个 .obj；路径则直接用
    obj_path = None
    glb_path = None
    if os.path.isdir(target):
        # **先认指针件**（asset.json.files.glb）——文件名不等于指针：
        # 绑定成品/ 里同目录并存 rigged/animated/sym_animated/tripo_animated 多个版本，
        # 骨架与左右标签都不同。按目录里「第一个 绑定成品 glb」抓，会闸到废弃件：
        # 实测鞍马小春被闸的是 koharu_animated.glb（PASS），而指针 koharu_sym_animated.glb
        # 前臂/手整族 0 权重——闸门看了个没在用的文件（2026-11-29）。
        glbs, objs = [], []
        for root, _, files in os.walk(target):
            for fn in files:
                if fn.endswith('.obj'): objs.append(os.path.join(root, fn))
                if fn.endswith('.glb'): glbs.append(os.path.join(root, fn))
        # R38-F35：.work/ 是实验中间件区（废弃版/dbg_/试验产物），不能排在真实生成件前面。
        obj_path = next((p for p in objs if '.work' not in p), objs[0] if objs else None)
        glb_path = None
        # 账本可能在成品区（2026-12-03 分层）；dist 账本的 files.glb 是 dist 根相对，
        # 老资产根账本则相对资产目录——两个基准都试，取第一个真在盘上的。
        tgt = os.path.abspath(target)
        ptr = str(ledger_path(Path(tgt), auto_bind_root(Path(tgt).parent)))
        if os.path.exists(ptr):
            try:
                p = json.load(open(ptr, encoding='utf-8')).get('files', {}).get('glb')
                if p and not os.path.isabs(p):
                    ledger_root = os.path.dirname(os.path.dirname(ptr))  # 账本父的父
                    cands = [os.path.join(tgt, p),
                             os.path.join(ledger_root, p),
                             os.path.join(ledger_root, os.path.basename(tgt), p)]
                    p = next((c for c in cands if os.path.exists(c)), None)
                if p and os.path.exists(p):
                    glb_path = p
            except Exception:
                pass
        if glb_path is None:
            glb_path = next((p for p in glbs if '绑定成品' in p), glbs[0] if glbs else None)
    else:
        if target.endswith('.obj'): obj_path = target
        elif target.endswith('.glb'): glb_path = target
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
            rows = check_stage(None, glb_path, None)
        else:
            rows = [('S0-S3', '无 OBJ 可查', '-', True, '给目录或 .obj 路径可查拓扑/UV')]
    else:
        print(f'flowcheck: OBJ = {obj_path}')
        st = obj_stats(obj_path)
        print(f'  顶点 {st["verts"]} / 面 {st["faces"]} / 三角 {st["tris"]} / '
              f'连通块 {st["components"]} / UV 占比 {st["uv_coverage"]:.2%}')
        rows = check_stage(st, glb_path, obj_path)
    # GLB 路径修正：目录模式可能没抓到根目录的 glb
    if os.path.isdir(target) and glb_path is None:
        for fn in os.listdir(target):
            if fn.endswith('.glb'):
                glb_path = os.path.join(target, fn)
                break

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
        json.dump(out_json, open(a.json_out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # 退出码：原先隐性返回 None → CLI 永远 0，doctor 收不到结论（2026-11-29 修）
    return 0 if first_red else 1

if __name__ == '__main__':
    sys.exit(main())
