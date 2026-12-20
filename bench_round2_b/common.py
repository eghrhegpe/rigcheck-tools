"""B 组（混合烘焙 + 自适应面数预算）公共口径。

复用 full/scripts/analyze_bake_full.py 的指标定义，不改动 full/ 历史基线与已有
tb_Sxxx / tb_tight_Sxxx 缓存。所有新烘焙结果写入 <临时目录>/bench_full/bake/r2_* 目录
（临时根默认系统 tempfile.gettempdir()，可用 BENCH_TMP_DIR 覆盖；bake/remesh/assets 子目录
也可分别用 BENCH_BAKE_DIR / BENCH_REMESH_DIR / BENCH_ASSETS_DIR 覆盖）。

线程约束：重计算单进程，OMP/OPENBLAS/RAYON 线程数 1–2。
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__)))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import os, re, json, time, subprocess, sys, tempfile

_ROOT = str(TOOL_REPO_ROOT)
from proc_io import run_capture, write_json  # noqa: E402

from pathlib import Path
from paths_hash import REPO_ROOT as _MAIN_REPO, get_roots

def _bench_root():
    env = os.environ.get("BENCH_UPSTREAM_ROOT")
    if env:
        return env
    try:
        _rooted_main = get_roots().main_root / "upstream"
    except Exception:  # noqa: BLE001
        _rooted_main = Path(_MAIN_REPO) / "upstream"
    for base in (_rooted_main,
                 Path(_MAIN_REPO) / "upstream",
                 Path(_ROOT).parent / "upstream"):
        cand = base / "bench-2026-12-19"
        if cand.is_dir():
            return str(cand)
    return str(Path(_MAIN_REPO) / "upstream" / "bench-2026-12-19")

ROOT = _bench_root()
FULL = os.path.join(ROOT, 'full')
TB = os.environ.get("TEXTURE_BAKER_BIN") or os.path.join(
    os.path.dirname(ROOT), 'ref', 'texture-baker', 'target', 'release', 'texture-baker')
_TMP_ROOT = os.environ.get("BENCH_TMP_DIR") or tempfile.gettempdir()
_FULL_TMP = os.path.join(_TMP_ROOT, "bench_full")
BAKE = os.environ.get("BENCH_BAKE_DIR") or os.path.join(_FULL_TMP, "bake")
REMESH = os.environ.get("BENCH_REMESH_DIR") or os.path.join(_FULL_TMP, "remesh")
ASSETS = os.environ.get("BENCH_ASSETS_DIR") or os.path.join(_FULL_TMP, "assets")
from infrastructure.registry import blender_path  # noqa: E402
BLENDER = blender_path.try_find() or os.environ.get("BLENDER", "")
UVENV_PY = os.environ.get("UVENV_PY") or sys.executable

WIDTH, HEIGHT, DILATION = 512, 512, 4

# B3 自适应候选集（相对包围盒对角线的距离分数；曲率半径分数）
AO_DIST_CANDIDATES = [0.05, 0.08, 0.12, 0.20, 0.35]
CURV_DIST_CANDIDATES = [0.05, 0.12]
CURV_RADIUS_CANDIDATES = [0.001, 0.002, 0.004]
# AO 可行阈值：black_pct 不超过 max(1%, default 的 ao_black_pct)
AO_TARGET_FLOOR_PCT = 1.0
# 曲率 std 塌缩下限：不低于 tight 基线 std 的 50%
CURV_STD_FLOOR_RATIO = 0.5

ENV = dict(os.environ)
ENV.update({
    'OMP_NUM_THREADS': '1',
    'OPENBLAS_NUM_THREADS': '1',
    'OPENBLAS_MAIN_FREE': '1',
    'RAYON_NUM_THREADS': '2',
})


def load_analysis():
    return json.load(open(os.path.join(FULL, 'bake_full_analysis.json')))


def load_assets():
    return {a['asset']: a for a in json.load(open(os.path.join(FULL, 'full_assets.json')))}


def black_assets(analysis=None):
    """29 个 AO 黑洞资产：tight 配置 ao_black_pct > 5%（与 full/bake_full_report.md 口径一致）。"""
    analysis = analysis or load_analysis()
    out = [k for k, v in analysis['tight'].items()
           if v.get('ao_black_pct', 0) > 5.0]
    return sorted(out)


def _read_log(d):
    p = os.path.join(d, 'bake.log')
    return open(p).read() if os.path.exists(p) else ''


def analyze_mixed(norm_dir, ao_dir, curv_dir):
    """按 map 来源目录合并测量；口径同 full/scripts/analyze_bake_full.py。

    - 法线指标（tilt_* / zn_neg_pct / 覆盖率）取自 norm_dir
    - AO 指标（ao_mean / ao_black_pct）取自 ao_dir
    - 曲率指标（curv_std / curv_missed_pct）取自 curv_dir
    """
    import numpy as np, cv2
    rec = {}
    nlog = _read_log(norm_dir)
    for src, log in ((norm_dir, nlog),):
        m = re.search(r'(\d+) texels covered \(([\d.]+)% of texture\)', log)
        if m:
            rec['covered_texels'] = int(m.group(1)); rec['coverage_pct'] = float(m.group(2))
    mask = None
    pn = os.path.join(norm_dir, 'bake_normal.png')
    if os.path.exists(pn):
        raw = cv2.imread(pn, cv2.IMREAD_UNCHANGED).astype(np.float32) / 65535.0 * 2.0 - 1.0
        img = raw[:, :, ::-1]
        bg = (np.abs(img[:, :, 0]) < 0.02) & (np.abs(img[:, :, 1]) < 0.02) & (img[:, :, 2] > 0.98)
        fg = ~bg; mask = fg
        ln = np.linalg.norm(img, axis=2); valid = ln > 1e-3
        nzimg = np.clip(img[:, :, 2] / np.maximum(ln, 1e-6), -1, 1)
        tilt = np.degrees(np.arccos(nzimg))
        if fg.sum() > 0:
            rec['tilt_mean'] = round(float(tilt[fg].mean()), 2)
            rec['tilt_p95'] = round(float(np.percentile(tilt[fg], 95)), 2)
            rec['tilt_gt60_pct'] = round(float(100 * (tilt[fg] > 60).mean()), 2)
            rec['zn_neg_pct'] = round(float(100 * (nzimg[fg] < 0).mean()), 2)
    pa = os.path.join(ao_dir, 'bake_ao.png')
    if os.path.exists(pa):
        ao = cv2.imread(pa, cv2.IMREAD_UNCHANGED).astype(np.float32) / 65535.0
        fg = mask if (mask is not None and mask.shape == ao.shape) else (ao < 0.999)
        if fg.sum() > 0:
            rec['ao_mean'] = round(float(ao[fg].mean()), 4)
            rec['ao_black_pct'] = round(float(100 * (ao[fg] < 0.05).mean()), 2)
    pc = os.path.join(curv_dir, 'bake_curvature.png')
    clog = _read_log(curv_dir)
    m = re.search(r'curvature: (\d+) of (\d+) covered texels \(([\d.]+)%\) missed', clog)
    if m:
        rec['curv_missed'] = int(m.group(1)); rec['curv_missed_pct'] = float(m.group(3))
    if os.path.exists(pc):
        cu = cv2.imread(pc, cv2.IMREAD_UNCHANGED).astype(np.float32) / 65535.0
        if cu.ndim == 3:
            cu = cu[:, :, 0]
        fg = mask if (mask is not None and mask.shape == cu.shape) else (np.abs(cu - 0.5) > 1e-4)
        if fg.sum() > 0:
            rec['curv_std'] = round(float(cu[fg].std()), 4)
    return rec


def _base_cmd(low, high, out_dir):
    return [TB, '-l', low, '-H', high, '-o', out_dir,
            '--width', str(WIDTH), '--height', str(HEIGHT), '--dilation', str(DILATION)]


def tight_flags():
    return ['--relative-to-bounding-box', '--frontal-distance', '0.05', '--rear-distance', '0.05']


def bake(low, high, out_dir, flags=(), keep=('normal', 'ao', 'curvature'), force=False):
    """跑一次 texture-baker。keep 控制 --no-* 开关；返回 dict(wall, rc, files)。"""
    os.makedirs(out_dir, exist_ok=True)
    wanted = {f'bake_{m}.png' for m in keep}
    if not force and wanted <= {f for f in os.listdir(out_dir) if f.endswith('.png')}:
        log = open(os.path.join(out_dir, 'bake.log')).read() if os.path.exists(os.path.join(out_dir, 'bake.log')) else ''
        m = re.search(r'Total time: ([\d.]+)s', log)
        return dict(wall=round(float(m.group(1)), 2) if m else None, rc=0, skipped=True)
    cmd = _base_cmd(low, high, out_dir) + list(flags)
    for m in ('normal', 'ao', 'curvature'):
        if m not in keep:
            cmd.append('--no-' + m)
    t0 = time.time()
    p = run_capture(cmd, timeout=600, env=ENV)
    dt = time.time() - t0
    open(os.path.join(out_dir, 'bake.log'), 'w').write(p.stdout + p.stderr)
    return dict(wall=round(dt, 2), rc=p.returncode, skipped=False)


def select_ao(readings, target):
    """AO 自适应纯规则：升序候选中第一个 black_pct ≤ target 的距离；都不满足取末位（default 回退）。

    readings: [dict(dist=..., ao_black_pct=...)]，需按候选距离升序（default 置末位）。
    返回 (chosen_reading, feasible_list)。
    """
    feasible = [r for r in readings if r['ao_black_pct'] is not None and r['ao_black_pct'] <= target]
    if feasible:
        return feasible[0], feasible
    return readings[-1], feasible


def select_curv(readings, std_floor):
    """曲率自适应纯规则：过滤 std 塌缩（< std_floor）后，漏投最低；平局取 std 高、半径小。

    readings: [dict(dist=..., radius=..., curv_missed_pct=..., curv_std=...)]
    返回 chosen reading。
    """
    feasible = [r for r in readings if r['curv_std'] is not None and
                (std_floor is None or r['curv_std'] >= std_floor)]
    pool = feasible or readings
    pool = sorted(pool, key=lambda r: (
        r['curv_missed_pct'] if r['curv_missed_pct'] is not None else 1e9,
        -(r['curv_std'] or 0), r['radius']))
    return pool[0]


def b3_ao_dir(aid, dist):
    return os.path.join(BAKE, f'r2_b3_{aid}_ao_{dist:g}')


def b3_curv_dir(aid, dist, rad):
    return os.path.join(BAKE, f'r2_b3_{aid}_c_{dist:g}_{rad:g}')


def low_uv(aid, tag=''):
    suffix = ('_' + tag) if tag else ''
    return os.path.join(BAKE, f'{aid}{suffix}_low_uv.obj')


def low_mesh(aid, target=None):
    if target is None:
        return os.path.join(REMESH, f'{aid}__dec_welded_t5000.obj')
    return os.path.join(REMESH, f'{aid}__dec_welded_t{target}.obj')


def high_mesh(aid):
    return os.path.join(ASSETS, f'{aid}_welded.obj')
