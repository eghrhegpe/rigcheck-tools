"""资产控制台的本地服务：静态页 + /api 读数 + 分析导出；接口清单见 docs/1056。"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402
import registry  # noqa: E402  分层脚本定位唯一入口
from pathlib import Path

from proc_io import read_json, run_capture  # noqa: E402
from infrastructure.registry import slots
from infrastructure.registry.blender_path import find_blender, blender_argv  # 唯一实现（blender_path.py）
import argparse, array, base64, copy, glob, io, json, os, subprocess, sys, re, time, threading, shutil, uuid
from concurrent.futures import Future, TimeoutError as FutureTimeout
from collections import OrderedDict
from datetime import date, datetime
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from tools.asset import pathwarn
from urllib.parse import urlparse, quote, unquote, parse_qs

from paths_hash import sha256_file, sha256_of, reports_root, LOGICAL_TOOL_PREFIX, text_digest, bytes_digest  # noqa: E402
from paths import reports_url as _reports_url, tool_url as _tool_url  # noqa: E402
from core import glbchunk  # noqa: E402
from core.asset_locate import asset_bases as _asset_bases_core, locate_asset_file, find_asset_glb, find_asset_glb_norm  # noqa: E402
from rigcheck_util import TEXTURE_VERDICT_FILE, TEXTURE_VERDICT_LEGACY, ensure_utf8_stdio, write_json  # noqa: E402  （UTF-8 stdio 兜底唯一实现）
from rigcheck_util import duplicate_variant_scope, variant_readout_stem
from rigcheck_util import implicit_main_outfit
from rigcheck_util import repo_rel
from rigcheck_util import resolve
from rigcheck_util import asset_dir_candidates
from tools.uv.outfit_scope import build_index as _outfit_index, with_outfit as _stamp_outfit  # noqa: E402  读数服装水印单一判据
from tools.viewer.jobs import JobQueue  # noqa: E402

REPO = str(TOOL_REPO_ROOT)   # 工具仓根（_rigcheck）
HERE = REPO                                                          # 兼容既有 HERE=仓根引用
ROOT = str(REPO_ROOT)                                               # 资产库根
_TRAVERSAL_DENIED = ".__denied_traversal__"
REPORTS = str(reports_root())
PY = sys.executable
VIEWER_SHA = sha256_of(os.path.abspath(__file__), short=12) or "unknown"
VIEWER_STARTED = time.time()
THREE_VERSION_FILE = os.path.join(HERE, "defect_viewer", "THREE_VERSION")


def _three_rev():
    """vendor 实际 REVISION；页面元信息与 doctor 版本闸共用同一读法（three 拆包后 REVISION 在 core.js，只认头 64KB）。"""
    for fn in ("three.core.js", "three.module.js"):
        p = os.path.join(HERE, "defect_viewer", "vendor", fn)
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                head = f.read(65536)
        except OSError:
            continue
        m = re.search(r"const REVISION\s*=\s*['\"](\d+)['\"]", head)
        if m:
            return m.group(1)
    return None


THREE_REV = _three_rev()
# 作业状态落盘（R46-F15）：重启后可见「上次进程里还在跑的作业」（标 orphaned）。
# 落的是状态记录不是作业本体；队列本体仍在进程内。
_JOBS_PATH = os.path.join(REPORTS, "jobs.json")
_JOBS = JobQueue(persist_path=_JOBS_PATH)

def _run(cmd, timeout):
    """统一子进程调用。`text=True` 按 **locale** 解码"""
    t0 = time.time()
    label = " ".join(os.path.basename(str(c)) for c in cmd[:4])
    _oplog("subproc start %s", label)
    try:
        p = run_capture(cmd, encoding="utf-8", errors="replace", timeout=timeout, cwd=ROOT)
    except subprocess.TimeoutExpired:
        _oplog("subproc TIMEOUT %s (>%.0fs)", label, timeout)
        raise
    _oplog("subproc end %s rc=%d %.1fs out=%dB err=%dB", label,
           p.returncode, time.time() - t0, len(p.stdout or ""), len(p.stderr or ""))
    return p


def _oplog(msg, *args):
    """操作日记（155）：subprocess 起止/耗时/rc、响应错误原因，全走这里 → stderr。"""
    try:
        sys.stderr.write("[serve] %s %s\n" % (
            time.strftime("%H:%M:%S"), msg % args if args else msg))
    except Exception:
        pass


def _clear_stale_out(out):
    """跑前删旧产物（155 B2）：defect/animdefect 重跑命中同一文件名，exporter 不清旧件，"""
    try:
        if os.path.isfile(out):
            os.remove(out)
    except OSError:
        pass


BLENDER = find_blender()

def _refresh_failed(rc: int) -> bool:
    """`run.py status` 的退出码语义：0=全绿 / 1=有红但 status.json 已写出 / ≥2=真失败"""
    return rc not in (0, 1)


_STATUS_LOCK = threading.Lock()     # run.py status 会写 status.json, 并发请求串行化
_STATUS_BG_LOCK = threading.Lock()  # 过期 status 的后台刷新状态（只合并，不阻塞读请求）
_STATUS_BG_RUNNING = False
_STATUS_BG_FAIL_AT = 0.0
_STATUS_BG_FAIL_MSG = ""
_STATUS_BG_FAIL_COOLDOWN = 30       # 后台刷新失败后 30s 内不反复拉子进程
_DEFECT_LOCK = threading.Lock()     # 同理, defect_<stem>.json
_NEW_ASSET_LOCK = threading.Lock()  # new_asset.py 幂等拒绝（已存在→exit）+ status 刷新，并发建同名需串行（E7/P3）
_RENDER_LOCK = threading.Lock()     # part_color 按需渲图（151）：同机 blender -b 并发会抢 GPU/内存，串行
_VERDICT_LOCK = threading.Lock()
_BLENDER_HINT = ("Blender 未找到。三种配法任选："
                 "① 环境变量 RIGCHECK_BLENDER=blender.exe 的完整路径（R9-F4：路径只许出现在 blender_path.py）；"
                 "② 把 blender.exe 所在目录加进 PATH；"
                 "③ 装到 blender_path.py 的默认发现位（blender_path.py 自动发现）。"
                 "配好后重启 serve（run.py serve）即生效。")
_META_CACHE = OrderedDict()         # {fp: (sig, meta)} — datasources 首屏不再每次全量解析
_META_SIG_SMALL = 256 * 1024
_META_MAX_ENTRIES = 48              # 现存 16 份 × 3 余量；pattern 可扩
_META_MAX_BYTES = 512 * 1024 * 1024  # 16 份全驻留 102MB 的 5 倍，防大件被逐出后反复重解析
_RAW_JSON_CACHE = {}                # {fp: (mtime, bytes)} — obj-three 命中后直通序列化好的字节
_PROBE_ARM_CACHE = {}               # {fp: (mtime, armature)} — 探针只扫头部字段，不整份 json.load
_SRC_SHA_CACHE = {}                 # {fp: (file stamp, full sha256)}
_STATUS_CACHE = []                  # [(mtime,size), assets 列表] — _status_asset 与 60s 目录名缓存脱节的重复读
_INTAKE_CACHE = {}                  # {fp: (mtime, size, row)} — intake 逐份 txt 的 flags/asset 现算结果
_UV_MESH_CACHE = OrderedDict()
_UV_GLB_CACHE = {}                  # {(adir, stem): (glb_path|None, matched|None, at)}
_UV_MESH_INFLIGHT = {}              # {(key, glb, sig): Future(bytes)} — 冷缓存并发只解析一次
_UV_CACHE_LOCK = threading.Lock()
_UV_MESH_MAX_ENTRIES = 24
_UV_MESH_WAIT_TIMEOUT = 18          # 前端 /api/uvmesh 20s，等待同件解析失败要更早返回
_UV_GLB_NONE_TTL = 15               # 缺件结果短缓存：导出后新 GLB 落盘最多 15s 可见
_STAGE_INFLIGHT = {}                # {(cache_path, parts_digest, source_sha, version): Future((payload, code))}
_STAGE_INFLIGHT_LOCK = threading.Lock()
_STAGE_WAIT_TIMEOUT = 120           # 等待同身份舞台构建的上限（秒）
_THUMB_CACHE = OrderedDict()
_THUMB_LOCK = threading.Lock()
_THUMB_MAX_ENTRIES = 128
_DS_PATTERNS = ("defect/*/defect_*.json", "defect/*/animdefect_*.json",
                "defect_*.json", "animdefect_*.json",
                "*obj_peek*.json", "*objpeek*.json",
                "*part_peek*.json", "*rigfit*.json", "*uv_peek*.json", "e1_*.json",
                "ref_overlay_*.json")

_FIXTURE_ENV = "RIGCHECK_FIXTURE_DATASOURCES"


def _fixture_entries():
    root = os.environ.get(_FIXTURE_ENV) or ""
    if not root or not os.path.isdir(root):
        return []
    out = []
    for fp in sorted(glob.glob(os.path.join(root, "defect", "*", "defect_*.json"))):
        try:
            raw = defect_meta(fp)
        except Exception as e:                 # 夹具坏了要能看见，不许静默消失
            print(f"[fixture] 读数解析失败 {fp}: {e}", file=sys.stderr)
            continue
        meta = {k: v for k, v in raw.items() if k != "src"}
        out.append({"file": "/" + os.path.relpath(fp, ROOT).replace(os.sep, "/"),
                    "rel": os.path.relpath(fp, ROOT).replace(os.sep, "/"),
                    "kind": "defect", "name": os.path.basename(fp),
                    "mtime": os.path.getmtime(fp), "kb": os.path.getsize(fp) // 1024,
                    "asset": os.path.basename(os.path.dirname(fp)),
                    "fixture": True, **meta})
    return out

def _path_component_ok(val: str, field: str, max_len: int = 40):
    """用户输入拼进路径前校验（E7/P1 同类漏洞：HTTP → os.path.join）。"""
    if not val:
        return None                                # 空值由调用方语义决定（outfit 空=顶层）
    if any(c in val for c in ("/", "\\", "..", ":", "*", "?", "<", ">", "|", '"')):
        return f"{field} 不能含路径分隔符或特殊字符"
    if val.startswith(("_", ".")):
        return f"{field} 不能以下划线/点开头（保留前缀）"
    if len(val) > max_len:
        return f"{field} 过长（>{max_len}）"
    return None

def _asset_dir_ok(adir: str):
    """资产目录名单一校验源（147 A5：4 处逐字黑名单拷贝收敛到 _path_component_ok 白名单）。"""
    if not adir:
        return "资产目录名缺失"
    return _path_component_ok(adir, "资产目录名")


def _is_inside(path, parent):
    """`path` 是否在 `parent` 之内（解析后绝对路径比，Windows 走 normcase）。"""
    p = os.path.normcase(os.path.abspath(path))
    q = os.path.normcase(os.path.abspath(parent))
    return p == q or p.startswith(q + os.sep)


def _repo_path_ok(rel, what="路径"):
    """`rel` 必须是**仓库内相对路径**，返回 `(绝对路径, None)`；越界返回 `(None, 理由)`。"""
    if not isinstance(rel, str) or not rel.strip():
        return None, f"{what}缺失"
    if os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel):
        return None, f"{what}必须是仓库内相对路径（不接受绝对路径）"
    full = os.path.abspath(os.path.join(ROOT, rel))
    root = os.path.abspath(ROOT)
    nf, nr = os.path.normcase(full), os.path.normcase(root)
    if nf != nr and not nf.startswith(nr + os.sep):
        return None, f"{what}越出仓库根（{rel}）"
    return full, None


def _ref_art_src(adir, path, rel_in):
    """`POST /api/ref-art` 的源图解析，返回 `(src, err)`。"""
    if path:
        if os.path.isfile(path):
            return path, None
        return "", f"源图片不存在: {path}"
    if not rel_in:
        return "", "源图片不存在: (未给 path / rel)"
    rel_n = str(rel_in).replace("\\", "/").strip().lstrip("/")
    if os.path.isabs(rel_in) or re.match(r"^[A-Za-z]:", rel_n):
        return "", "rel 必须是资产内相对路径（不接受绝对路径）"
    root = _asset_root(adir)
    if root is None:
        return "", f"资产目录不存在: {adir}"
    for cand in (os.path.join(root, rel_n),                     # 资产内相对（refs 口径）
                 os.path.join(os.path.dirname(root), rel_n)):   # 带资产名前缀（refimgs 口径）
        full = os.path.abspath(os.path.normpath(cand))
        if not _is_inside(full, root):
            continue
        if os.path.isfile(full):
            return full, None
    return "", f"rel 必须在该资产目录内且存在（{adir}/…），收到 {rel_in}"

REF_SLOT_DIRS = {"art": "权威源立绘", "figma": "手办图"}
_FLAT_VIEW_ROLES = ("front", "left", "right", "back", "tpose", "lineart")


def ref_art_dest(asset_root, outfit, role, src_name):
    """`POST /api/ref-art` 的落点计算 —— 纯函数，给 handler 与回归共用。"""
    bname = os.path.basename(str(src_name))
    if outfit:
        if role == "art":
            sub = f"{outfit}/参考图/{REF_SLOT_DIRS['art']}"
            return os.path.join(asset_root, sub), sub, bname, None, "character_art"
        if role in _FLAT_VIEW_ROLES:
            sub = f"{outfit}/参考图/三视图输入源"
            return os.path.join(asset_root, sub), sub, f"{role}.png", None, role
        if role == "figma":
            sub = f"{outfit}/参考图/{REF_SLOT_DIRS['figma']}"
            return os.path.join(asset_root, sub), sub, bname, None, "figma"
        return (None,) * 5
    if role == "art":
        return os.path.join(asset_root, "基准立绘"), "基准立绘", bname, "character_art", None
    if role not in ("front", "left", "right", "back", "figma", "lineart", "tpose"):
        return (None,) * 5
    return os.path.join(asset_root, "参考图"), "参考图", bname, "views", None


def _asset_aux_json(adir, fname):
    """资产根可选登记 JSON 的统一出口（局部重绘候选/贴图观感表）。"""
    rec = _status_asset(str(adir or "").replace("\\", "/").rstrip("/"))
    if rec is None:
        return {"error": "status.json 无此资产（先跑 run.py status）"}
    if fname not in ("局部重绘候选.json", TEXTURE_VERDICT_FILE, *TEXTURE_VERDICT_LEGACY):
        return {"error": "文件名不在白名单"}
    fp = _asset_file(rec["dir"], fname)
    if fp is None and fname == TEXTURE_VERDICT_FILE:
        for legacy in TEXTURE_VERDICT_LEGACY:
            fp = _asset_file(rec["dir"], legacy)
            if fp is not None:
                break
    if fp is None:
        return {"exists": False, "file": fname}
    try:
        return {"exists": True, **_load_json_checked(fp)}
    except Exception as e:
        return {"exists": True, "error": f"JSON 解析失败: {e}"}


_G2_VERDICT_STATES = {
    "complete": ("pass", "没问题"),
    "suspect": ("partial", "有嫌疑"),
    "uncertain": ("partial", "不确定"),
}
_G2_DECISIONS = {
    "delight": {
        "on": ("pass", "去光照：开"),
        "off": ("pass", "去光照：关"),
        "both": ("pass", "去光照：两版"),
    },
    "texture_res": {
        "2k": ("pass", "分辨率：2K"),
        "4k": ("pass", "分辨率：4K"),
        "8k": ("pass", "分辨率：8K"),
    },
}


def _g2_apply_verdict(adir, outfit, item_id, state, note=""):
    """把一条 fv_* 目视三态或贴图前决策写回资产根 G2贴图观感.json。"""
    err = _asset_dir_ok(str(adir or ""))
    if err:
        return {"error": f"非法资产目录名（{err}）"}, 400
    outfit = str(outfit or "").strip()
    if outfit:
        err = _path_component_ok(outfit, "outfit")
        if err:
            return {"error": err}, 400
    item_id = str(item_id or "").strip()
    is_fv = bool(re.fullmatch(r"fv_[a-z0-9_]+", item_id))
    decision_states = _G2_DECISIONS.get(item_id)
    if not is_fv and not decision_states:
        return {"error": "id 只接受 fv_* 观感项或 delight / texture_res（贴图前决策）"}, 400
    states = _G2_VERDICT_STATES if is_fv else decision_states
    if state not in states:
        return {"error": "state 只支持 " + "/".join(states)}, 400
    rec = _status_asset(adir)
    if rec is None:
        return {"error": "status.json 无此资产（先跑 run.py status）"}, 404
    with _VERDICT_LOCK:
        fp = _asset_file(rec["dir"], TEXTURE_VERDICT_FILE)
        if fp is None:
            for legacy in TEXTURE_VERDICT_LEGACY:
                fp = _asset_file(rec["dir"], legacy)
                if fp is not None:
                    break
        if fp is None:
            return {"error": f"资产根无 {TEXTURE_VERDICT_FILE}",
                    "hint": "按 g2-bridge-check/v1 建表（docs/204、g2-texture-first）后再逐项判定"}, 404
        try:
            cj = _load_json_checked(fp)
        except Exception as e:
            return {"error": f"{fp.name} 解析失败: {e}"}, 500
        if not isinstance(cj.get("checks"), list):
            return {"error": f"{fp.name} 缺 checks 数组"}, 400
        if cj.get("outfit") and outfit and cj["outfit"] != outfit:
            return {"error": f"表登记的是 {cj['outfit']}，与当前服装 {outfit} 不一致"}, 409
        chk = next((c for c in cj["checks"]
                    if isinstance(c, dict) and c.get("id") == item_id), None)
        if chk is None:
            return {"error": f"{item_id} 不在本表 checks 里（旧版 fourview 汇总项请先拆五项）"}, 404
        status, label = states[state]
        now = datetime.now().astimezone()
        chk["status"] = status
        if is_fv:
            chk["verdict"] = state
            chk["verdict_label"] = label
            chk["verdict_at"] = now.isoformat(timespec="seconds")
            chk["verdict_by"] = os.environ.get("USERNAME") or os.environ.get("USER") or "local"
            if note and str(note).strip():
                chk["verdict_note"] = str(note).strip()[:500]
            else:
                chk.pop("verdict_note", None)
        else:
            chk["decision"] = state
            chk["decision_label"] = label
            chk["decision_at"] = now.isoformat(timespec="seconds")
            chk["decision_by"] = os.environ.get("USERNAME") or os.environ.get("USER") or "local"
        cj["updated"] = date.today().isoformat()
        log = cj.setdefault("verdict_log", [])
        if isinstance(log, list):
            rec_log = {"id": item_id, "state": state, "at": now.isoformat(timespec="seconds"),
                       "by": chk.get("decision_by") if not is_fv else chk.get("verdict_by"),
                       "kind": "verdict" if is_fv else "decision"}
            if is_fv:
                rec_log["note"] = chk.get("verdict_note") or ""
            log.append(rec_log)
            del log[:-100]                       # 只留最近 100 条，防表无限长
        try:
            write_json(fp, cj, indent=2, newline=True)
        except OSError as e:
            return {"error": f"写回失败: {e}"}, 500
        rows = [c for c in cj["checks"] if isinstance(c, dict)]
        passed = sum(1 for c in rows if c.get("status") == "pass")
        out = {"ok": True, "id": item_id, "status": status,
               "kind": "verdict" if is_fv else "decision",
               "passed": passed, "total": len(rows), "file": repo_rel(fp)}
        if is_fv:
            out.update({"verdict": state, "verdict_label": label,
                        "verdict_note": chk.get("verdict_note") or ""})
        else:
            out.update({"decision": state, "decision_label": label})
        return out, 200


def _kind(name):
    """数据源类型：defect/animdefect=缺陷导出（可渲染），其余是 B 层体检读数（仅列表展示）"""
    if name.startswith(("defect_", "animdefect_")):
        return "defect"
    if name.startswith("ref_overlay_"):
        return "overlay"
    if "_peek" in name or "rigfit" in name or name.startswith("e1_"):
        return "intake"
    return "misc"

def _meta_sig(fp):
    """读数指纹（L3 双通道）：小文件内容 sha256、大文件 (mtime_ns, size, st_ino)。"""
    st = os.stat(fp)
    if st.st_size <= _META_SIG_SMALL:
        return sha256_file(fp)
    return (st.st_mtime_ns, st.st_size, getattr(st, "st_ino", 0))


def _meta_evict():
    """size-aware LRU 淘汰（只在请求路径触发；预热线程只 get/put 不淘汰，GIL 下单键赋值"""
    while True:
        total = sum(os.path.getsize(fp) for fp in _META_CACHE if os.path.isfile(fp)) \
            if len(_META_CACHE) > _META_MAX_ENTRIES else 0
        if len(_META_CACHE) <= _META_MAX_ENTRIES and total <= _META_MAX_BYTES:
            break
        _META_CACHE.popitem(last=False)   # 淘汰最久未命中的


def defect_meta(fp):
    """读 defect json 头部摘要；双通道指纹 + LRU 进程内缓存（10MB 级文件多时线性收益明显）"""
    sig = _meta_sig(fp)
    c = _META_CACHE.get(fp)
    if c and c[0] == sig:
        _META_CACHE.move_to_end(fp)
        return c[1]
    try:
        d = read_json(fp)
    except Exception as e:
        meta = {"error": str(e)}
    else:
        if isinstance(d, list) and d and isinstance(d[0], dict):
            d = d[0]
        if not isinstance(d, dict):
            meta = {"poses": 0, "verts": 0, "uv": 0, "textures": 0,
                    "tex_dims": None, "sev_max": None, "components": None}
        else:
            poses = d.get("poses") or []
            worst = max((p.get("max_mm", 0) for p in poses), default=0)
            texs = d.get("textures") or []
            dims = next(({"w": x["w"], "h": x["h"],
                          "pow2": all(v & (v - 1) == 0 for v in (x["w"], x["h"]))}
                         for x in texs if x.get("w") and x.get("h")), None)
            comps = d.get("components", [])
            n_comps = comps if isinstance(comps, int) else (len(comps) or None)
            meta = {
                "poses": len(poses), "verts": d.get("verts", len(d.get("positions", [])) // 3) or 0,
                "uv": d.get("uv", len(d.get("uvs", [])) // 2) or 0, "textures": len(texs),
                "tex_dims": dims,
                "sev_max": round(worst, 2), "components": n_comps,
                "gate_mm": d.get("gate_mm"),
                "mode": d.get("mode") or ("deform" if poses else "structure"), "skips": d.get("skips"),
                "poses_selected": d.get("poses_selected"),
                "src": d.get("glb") or d.get("source") or d.get("blend") or "",
                "probe_ref": d.get("probe_ref") or "",
                "seam_worst_mm": d.get("seam_worst_mm"),
                "generated": d.get("generated"),
            }
    _META_CACHE[fp] = (sig, meta)
    _META_CACHE.move_to_end(fp)
    _meta_evict()
    return meta


def _warm_meta_cache():
    """启动后台把数据源读数的摘要先解析完（2026-12-01 实测冷读 749ms / 20 份）。"""
    try:
        for pat in _DS_PATTERNS:
            for fp in glob.glob(os.path.join(REPORTS, pat)):
                defect_meta(fp)
    except Exception as e:                       # 预热失败不影响服务，首屏退回原路径
        _oplog("meta 预热失败: %r", e)


IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")

def _asset_thumb(asset_dir, asset_id, shots_dirs, reports=None):
    """缩略图 URL——口径在 `pathwarn.resolve_thumb`（只认真存在的文件，多个候选要报歧义）。"""
    return pathwarn.resolve_thumb(asset_dir, asset_id, shots_dirs, reports or REPORTS)["url"]


def _art_for(asset_dir, aj):
    """基准立绘解析（设计意图优先于产出——用户权威口径：卡片该显示原始立绘/喂 Tripo 的三视图）："""
    refs = (aj.get("refs") or {}) if isinstance(aj, dict) else {}
    root = _asset_root(asset_dir)
    if root is None:
        return None, False
    rel = refs.get("character_art")
    outfits = refs.get("outfits") or {}
    if not rel and outfits:
        rel = next(( (od or {}).get("character_art") for od in outfits.values() if (od or {}).get("character_art") ), None)
    if rel:
        if os.path.isfile(os.path.join(root, rel.replace("\\", "/"))):
            return _asset_rel_url(asset_dir, rel), True
    cands = []
    for dirpath, dirnames, filenames in os.walk(root):
        rd = os.path.relpath(dirpath, root).replace(os.sep, "/")
        depth = 0 if rd == "." else rd.count("/") + 1
        if depth >= 4:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and
                       (depth < 2 or any(k in d for k in ("参考图", "三视图", "立绘", "手办图")))]
        if not any(k in rd for k in ("参考图", "三视图", "立绘")):
            continue
        for f in filenames:
            if f.lower().endswith(IMG_EXT):
                cands.append(os.path.join(dirpath, f))
    def _score(f):
        n = os.path.basename(f)
        d = os.path.basename(os.path.dirname(f))
        if "原始立绘" in n: return 0
        if "权威源立绘" in d: return 1
        if "原图" in d or "原图" in n: return 2
        if "三视图" in n or "整件三视图" in d: return 3
        return 5
    cands.sort(key=_score)
    if cands:
        rel = os.path.relpath(cands[0], root).replace("\\", "/")
        return _asset_rel_url(asset_dir, rel), False
    return None, False

SLOT_ROLES = ("art", "front", "left", "right", "back", "sheet", "figma", "lineart", "tpose")
_OUTFIT_VIEW_KEYS = ("front", "left", "right", "back", "tpose", "sheet", "figma", "lineart")


def _ledger_file(adir):
    """账本 asset.json 的真实落点（2026-12-03 分层定稿"""
    from infrastructure.registry import status_scan
    from pathlib import Path as _P
    _r = _asset_root(adir)
    d = _P(_r) if _r else _P(ROOT) / adir
    return str(status_scan.ledger_path(d, status_scan.auto_bind_root(d.parent)))


def _refimgs(adir):
    """一个角色的全套参考图，存储 v2 三层权威度："""
    base = _asset_root(adir)
    if _asset_dir_ok(adir) or _repo_path_ok(adir, "资产目录名")[1] or base is None:
        return None
    aj = {}
    try:
        aj = _load_json_checked(_ledger_file(adir))
    except Exception:
        pass
    refs = aj.get("refs") or {}
    declared_outfit = (aj.get("files") or {}).get("primary_outfit")

    def _to_root(rel):
        return f"{adir}/{rel}".replace("\\", "/")

    def _entry(rel):
        return {"rel": rel, "url": "/" + quote(rel), "name": rel.split("/")[-1]}

    outfits = {}
    def _blank_outfit():
        return {r: [] for r in SLOT_ROLES}
    out_doc = refs.get("outfits") or {}
    for name, od in out_doc.items():
        slot = _blank_outfit()
        od = od or {}
        if od.get("character_art"):
            slot["art"].append(_entry(_to_root(od["character_art"])))
        for role, rel in (od.get("views") or {}).items():
            if role in _OUTFIT_VIEW_KEYS and rel:
                slot[role].append(_entry(_to_root(rel)))
        outfits[str(name)] = slot
    top = _blank_outfit()
    if refs.get("character_art"):
        top["art"].append(_entry(_to_root(refs["character_art"])))
    for role, rel in (refs.get("views") or {}).items():
        if role in _OUTFIT_VIEW_KEYS and rel:
            top[role].append(_entry(_to_root(rel)))
    has_top = any(top[r] for r in SLOT_ROLES)
    if out_doc:
        main_name = declared_outfit or implicit_main_outfit(refs, base)
        if main_name and main_name not in outfits and has_top:
            outfits = {main_name: top, **outfits}
        elif main_name in outfits:
            outfits = {main_name: outfits[main_name],
                       **{k: v for k, v in outfits.items() if k != main_name}}
        primary = main_name if main_name in outfits else next(
            (str(n) for n, s in out_doc.items() if (s or {}).get("character_art")), None)
    else:
        name = declared_outfit or "默认"
        if has_top:
            outfits = {name: top}
        primary = name if has_top else None

    guess = _blank_outfit()
    auth_pool = dict(outfits)
    if has_top:
        auth_pool["_top"] = top
    seen = set(e["rel"] for o in auth_pool.values() for r in SLOT_ROLES for e in o[r])

    def _dir_role(rel: str):
        """按槽位目录名定位角色（迁移后权威信号）。返回角色或 None。"""
        parts = rel.replace("\\", "/").split("/")
        for i, p in enumerate(parts):
            if p == "参考图":
                nxt = parts[i + 1] if i + 1 < len(parts) else ""
                if nxt in ("权威源立绘", "原始立绘"):
                    return "art"
                if nxt == "手办图":
                    return "figma"
                if nxt in ("整件三视图",):
                    return "sheet"
                if nxt in ("三视图输入源", "views", "views2"):
                    return "_views"  # views 内文件名再细分 front/back…
        return None

    def _filename_role(n: str):
        """文件名关键词兜底（旧散图）。"""
        nlo = n.lower()
        if "手办图" in n or "figma" in nlo: return "figma"
        if "lineart" in nlo or "线稿" in n: return "lineart"
        if "原始立绘" in n or "原立绘" in n or "立绘原图" in n or "原图" == os.path.splitext(n)[0]: return "art"
        if "t姿" in nlo or "t-pose" in nlo or "tpose" in nlo: return "tpose"
        if "三视图" in n or "三视" in n or "组合图" in n: return "sheet"
        if "正面" in nlo or "正视图" in nlo or "front" in nlo: return "front"
        if "右侧" in nlo or "右视图" in nlo or "right" in nlo: return "right"
        if "左侧" in nlo or "左视图" in nlo or "侧" in nlo or "side" in nlo: return "left"
        if "背面" in nlo or "后视图" in nlo or "back" in nlo: return "back"
        return "other"

    def add(fp, role_hint=None):
        n = os.path.basename(fp)
        nlo = n.lower()
        rel = os.path.relpath(fp, os.path.dirname(base)).replace("\\", "/")
        if rel in seen:
            return
        if role_hint:
            role = role_hint
        else:
            drole = _dir_role(rel)
            if drole == "_views":
                role = _filename_role(n)
                if role in ("art", "figma"): role = "other"  # views 内不会有立绘/手办整图
            elif drole:
                role = drole
            else:
                role = _filename_role(n)
        if role not in guess:
            return
        seen.add(rel)
        g_outfit = None
        if rel.startswith(adir + "/"):
            _tail = rel[len(adir) + 1:].split("/")
            if _tail:
                _seg = _tail[0]
                if _seg in outfits or os.path.isdir(os.path.join(base, _seg, "参考图")):
                    g_outfit = _seg
        guess[role].append({"rel": rel, "url": "/" + quote(rel), "name": n, "outfit": g_outfit})

    for root_d, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if not x.startswith(".")
                    and x not in slots.DELIVER and x != "参考AI建模"]
        _rel_root = os.path.relpath(root_d, base).replace(os.sep, "/")
        if not any(k in _rel_root for k in ("参考图", "立绘", "三视图")):
            continue
        for f in files:
            if f.lower().endswith(IMG_EXT):
                add(os.path.join(root_d, f))

    stale = []
    _stale_seen = set()
    for _o, _slots in list(outfits.items()) + ([("_top", top)] if has_top else []):
        for _r, _entries in _slots.items():
            for _e in _entries:
                if _e["rel"] in _stale_seen:
                    continue          # 主服装进 auth 后 top 与 auth[主服装] 同源，别报两遍
                if not os.path.exists(os.path.join(os.path.dirname(base), _e["rel"])):
                    _stale_seen.add(_e["rel"])
                    stale.append({"outfit": _o, "role": _r, "rel": _e["rel"]})

    return {"auth": outfits, "guess": guess, "slots": SLOT_ROLES,
            "primary": primary, "top": top if has_top else {},
            "has_asset_json": bool(aj), "has_outfits": bool(out_doc), "stale": stale}


def _load_json_checked(fp):
    """读 json；坏文件（半截输出）与非 dict 顶层（list/null 会炸调用方 .get）都抛异常"""
    d = read_json(fp)
    if not isinstance(d, dict):
        raise ValueError(f"{fp}: 顶层不是 object（{type(d).__name__}），按坏文件处理")
    return d


def _probe_armature(fp):
    """探针读数的顶层 "armature" 字段（R14）：实测该键都在文件头 163 字节内、先于 positions"""
    try:
        mt = os.path.getmtime(fp)
    except OSError:
        return ""
    c = _PROBE_ARM_CACHE.get(fp)
    if c and c[0] == mt:
        return c[1]
    arm = ""
    try:
        with open(fp, encoding="utf-8", errors="strict") as f:
            head = f.read(65536)
        m = re.search(r'"armature"\s*:\s*"((?:[^"\\]|\\.)*)"', head)
        if m:
            raw = m.group(1)
            arm = json.loads('"' + raw + '"') if "\\" in raw else raw
    except Exception:
        arm = ""
    _PROBE_ARM_CACHE[fp] = (mt, arm)
    return arm


def _raw_json_bytes(fp):
    """fp → 已按 _load_json_checked 校验过的 JSON 字节串，按 mtime 缓存（R14）。"""
    mt = os.path.getmtime(fp)
    c = _RAW_JSON_CACHE.get(fp)
    if c and c[0] == mt:
        return c[1]
    body = json.dumps(_load_json_checked(fp), ensure_ascii=False).encode("utf-8")
    _RAW_JSON_CACHE[fp] = (mt, body)
    return body


def _status_asset(adir):
    try:
        p = os.path.join(REPORTS, "status.json")
        sig = (os.path.getmtime(p), os.path.getsize(p))
        if not _STATUS_CACHE or _STATUS_CACHE[0] != sig:
            _STATUS_CACHE[:] = [sig, _load_json_checked(p).get("assets", [])]
        return next((dict(a) for a in _STATUS_CACHE[1] if a.get("dir") == adir), None)
    except Exception:
        return None


def _intake_rows(idir):
    """进门报告行（原 /api/intake 内联，拆出来好单测）。"""
    out = []
    for fp in sorted(glob.glob(os.path.join(idir, "*.txt")),
                     key=os.path.getmtime, reverse=True)[:80]:
        mt, sz = os.path.getmtime(fp), os.path.getsize(fp)
        c = _INTAKE_CACHE.get(fp)
        if c and c[0] == mt and c[1] == sz:
            out.append(copy.deepcopy(c[2]))
            continue
        try:
            with open(fp, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as e:
            out.append({"name": os.path.basename(fp), "mtime": mt, "kb": sz // 1024,
                        "flags": [], "neutral": [], "asset": None, "text": "",
                        "broken": f"{type(e).__name__}: {e}"})
            continue
        flags, neutral = [], []
        try:
            from tools.asset.intake_watch import risk_lines
            flags, neutral = risk_lines(text)
            src_kind = "intake_watch"
        except Exception as e:  # noqa: BLE001
            flags = [l.strip() for l in text.splitlines() if l.strip().startswith("⚠")]
            src_kind = "fallback"
            print(f"[intake] {os.path.basename(fp)}：risk_lines 不可用（{type(e).__name__}: {e}）"
                  "——按 ⚠ 前缀近似，可能少报", file=sys.stderr)
        first = text.split("\n", 1)[0]
        src = first.split("intake 进门分析:", 1)[-1].strip() if "intake 进门分析" in first else ""
        asset = next((a for a in _asset_dir_names() if a and a in src.replace("\\", "/")), None)
        row = {"name": os.path.basename(fp), "mtime": mt, "kb": sz // 1024,
               "flags": sorted(set(flags)), "neutral": sorted(set(neutral)),
               "asset": asset, "text": text, "risk_source": src_kind}
        if src_kind == "intake_watch":      # 兜底结果不进缓存：导入修好后同份报告要能立刻重算
            _INTAKE_CACHE[fp] = (mt, sz, copy.deepcopy(row))
        out.append(row)
    return out


def _asset_dir_names():
    """全资产目录名（status.json 为准，读侧容错：坏文件=空表，intake 的 asset 字段退 None）"""
    now = time.time()
    if _DIRS_CACHE and now - _DIRS_CACHE[0] < 60:
        return _DIRS_CACHE[1]
    global _DIRS_ERR
    try:
        names = [a.get("dir", "") for a in _load_json_checked(
            os.path.join(REPORTS, "status.json")).get("assets", [])]
    except Exception as e:  # noqa: BLE001
        _DIRS_ERR = f"{type(e).__name__}: {e}"
        print(f"[status] 资产目录表读不出（{_DIRS_ERR}）——沿用上次缓存（若无可空表）",
              file=sys.stderr)
        return _DIRS_CACHE[1] if _DIRS_CACHE else []
    _DIRS_ERR = ""
    _DIRS_CACHE[:] = [now, names]
    return names


_DIRS_CACHE = []
def tools_index_data(root=None):
    """把「工具索引」生成块解析成清单 JSON；只读不落盘，块缺失回 {"rows": [], "error": ...}。"""
    import glob as _glob
    import re as _re
    root = root or ROOT
    cands = sorted(_glob.glob(os.path.join(root, "docs", "016-*.md")))
    if not cands:
        return {"schema": "tools_index/1", "rows": [], "error": "docs/016 不存在"}
    text = Path(cands[0]).read_text(encoding="utf-8", errors="ignore")
    m = _re.search(r"<!--\s*auto:tool-index\s*-->(.*?)<!--\s*/auto\s*-->", text, _re.S)
    if not m:
        return {"schema": "tools_index/1", "rows": [], "error": "016 里没有 auto:tool-index 块"}
    # 12-12：文档不再维护「共 N 个」这类计数（工具数与 TOOLS 台账重复，且每次加脚本都要
    # 同时重生成文档，否则 CI 判过期）。这里兼容两种：还写着就取，没写就用表行数兜底。
    hm = _re.search(r"<!--\s*auto:tool-count\s*-->(.*?)<!--\s*/auto\s*-->", text, _re.S)
    header_total = None
    if hm:
        hn = _re.search(r"\d+", hm.group(1))
        if hn:
            header_total = int(hn.group(0))
    rows = []
    # 编排台账（rigcheck_tools.TOOLS）是「谁有 run.py 入口」的机读来源；docs/016 只说明热度。
    # 两源并排显示，避免把「文档里被提得多」误当成「工具当前在用」。
    try:
        import rigcheck_tools as _rt
        reg = {v.get("file"): v for v in _rt.TOOLS.values()
               if isinstance(v, dict) and v.get("file")}
    except Exception:
        reg = {}
    for ln in m.group(1).splitlines():
        r = _re.match(r"^\| `([^`]+\.py)` \| (\w+) \| (\S+) \| ([^|]+?) \| (.+?) \|$", ln.strip())
        if not r:
            continue
        use_raw = r.group(4).strip()
        use = use_raw.split("(")[0]
        refs = 0
        mm = _re.search(r"\((\d+)\)", use_raw)
        if mm:
            refs = int(mm.group(1))
        ent = reg.get(r.group(1)) or {}
        rows.append({"file": r.group(1), "kind": r.group(2), "cap": r.group(3),
                     "use": use, "refs": refs, "purpose": r.group(5),
                     "registered": bool(ent), "entry": ent.get("entry") or ""})
    caps, uses = {}, {}
    for x in rows:
        caps[x["cap"]] = caps.get(x["cap"], 0) + 1
        uses[x["use"]] = uses.get(x["use"], 0) + 1
    try:
        st = os.stat(cands[0])
        mtime_text = time.strftime("%m-%d %H:%M", time.localtime(st.st_mtime))
        mtime = st.st_mtime
    except OSError:
        mtime, mtime_text = None, ""
    if header_total is None:          # 文档不再写计数 → 用表行数兜底，前端不必改判空
        header_total = len(rows)
    return {"schema": "tools_index/1", "source": os.path.basename(cands[0]),
            "source_mtime": mtime, "source_mtime_text": mtime_text,
            "header_total": header_total,
            "registry_total": len(reg),
            "registered_rows": sum(1 for x in rows if x["registered"]),
            "rows": rows, "caps": caps, "uses": uses, "total": len(rows), "error": ""}


_DIRS_ERR = ""   # 最近一次「资产目录表读不出」的原因（读成功即清空）；仅供 /api/status 诊断与测试



def _invalidate_status_derived():
    """status.json 被重写后，所有「由它派生」的缓存必须一起失效（2026-12-01 刷新审计）。"""
    _DIRS_CACHE[:] = []
    _INTAKE_CACHE.clear()


def _status_sig(sp):
    """status.json 的写后签名：只有文件真的换了才值得清派生缓存。"""
    try:
        st = os.stat(sp)
        return (st.st_mtime_ns, st.st_size, getattr(st, "st_ino", 0))
    except OSError:
        return None


def _status_is_fresh(sp, ttl=60):
    """status.json 存在且在 ttl 内；读不到一律当过期。"""
    try:
        return os.path.isfile(sp) and (time.time() - os.path.getmtime(sp) < ttl)
    except OSError:
        return False


def _status_refresh_state():
    """返回 (background_running, recent_failure_message)；失败冷却后 message 为空。"""
    now = time.time()
    with _STATUS_BG_LOCK:
        msg = ""
        if _STATUS_BG_FAIL_MSG and now - _STATUS_BG_FAIL_AT < _STATUS_BG_FAIL_COOLDOWN:
            msg = _STATUS_BG_FAIL_MSG
        return bool(_STATUS_BG_RUNNING), msg


def _clear_status_refresh_failure():
    """同步 force 刷新成功后，清掉后台失败冷却，避免下一次过期请求被旧失败挡住。"""
    global _STATUS_BG_FAIL_AT, _STATUS_BG_FAIL_MSG
    with _STATUS_BG_LOCK:
        _STATUS_BG_FAIL_AT = 0.0
        _STATUS_BG_FAIL_MSG = ""


def _status_refresh_locked(sp):
    """同步跑一次 run.py status；调用方必须已持有 _STATUS_LOCK。"""
    d_stale = False
    before = _status_sig(sp)
    try:
        st_run = _run([PY, os.path.join(HERE, "run.py"), "status"], 120)
        d_stale = _refresh_failed(st_run.returncode)
        if st_run.returncode == 1:
            _oplog("status rc=1（有红资产）— 读数已刷新，非失败")
        if d_stale:
            _oplog("status refresh rc=%d — 回旧读数(stale)", st_run.returncode)
    except subprocess.TimeoutExpired:
        d_stale = True
        _oplog("status refresh TIMEOUT >120s — 回旧读数(stale)")
    if not d_stale:
        _clear_status_refresh_failure()
    if _status_sig(sp) != before:   # 失败且文件没动：不要白清 dirs/intake 缓存
        _invalidate_status_derived()
    return d_stale


def _status_refresh_worker(force=False):
    """后台跑一次 run.py status；失败要留原因，成功后清失败态。"""
    global _STATUS_BG_RUNNING, _STATUS_BG_FAIL_AT, _STATUS_BG_FAIL_MSG
    sp = os.path.join(REPORTS, "status.json")
    failure = ""
    try:
        with _STATUS_LOCK:
            if not force and _status_is_fresh(sp):   # 等锁期间别的刷新已经完成，别重复跑
                return
            before = _status_sig(sp)
            try:
                st_run = _run([PY, os.path.join(HERE, "run.py"), "status"], 120)
                if _refresh_failed(st_run.returncode):
                    failure = f"run.py status rc={st_run.returncode}"
                    _oplog("status bg refresh rc=%d — 回旧读数(stale)", st_run.returncode)
                elif st_run.returncode == 1:
                    _oplog("status bg refresh rc=1（有红资产）— 读数已刷新，非失败")
                if not failure and not _status_is_fresh(sp):
                    failure = "run.py status 返回成功但 status.json 未更新"
                    _oplog("status bg refresh rc=%d 但 status.json 未更新 — 回旧读数(stale)",
                           st_run.returncode)
            except subprocess.TimeoutExpired:
                failure = "run.py status 超时(>120s)"
                _oplog("status bg refresh TIMEOUT >120s — 回旧读数(stale)")
            except Exception as e:       # noqa: BLE001 - 后台线程异常不能静默
                failure = f"{type(e).__name__}: {e}"
                _oplog("status bg refresh ERROR %s", failure)
            if _status_sig(sp) != before:   # 失败且文件没动：不要白清 dirs/intake 缓存
                _invalidate_status_derived()
    finally:
        with _STATUS_BG_LOCK:
            _STATUS_BG_RUNNING = False
            if failure:
                _STATUS_BG_FAIL_AT = time.time()
                _STATUS_BG_FAIL_MSG = failure[:300]
            else:
                _STATUS_BG_FAIL_AT = 0.0
                _STATUS_BG_FAIL_MSG = ""


def _start_status_refresh(force=False):
    """启动唯一后台刷新；force 跳过新鲜度与失败冷却，普通过期刷新仍受冷却。"""
    global _STATUS_BG_RUNNING, _STATUS_BG_FAIL_AT, _STATUS_BG_FAIL_MSG
    now = time.time()
    with _STATUS_BG_LOCK:
        if _STATUS_BG_RUNNING:
            return False
        if not force and _STATUS_BG_FAIL_MSG and now - _STATUS_BG_FAIL_AT < _STATUS_BG_FAIL_COOLDOWN:
            return False
        _STATUS_BG_RUNNING = True
    try:
        threading.Thread(target=_status_refresh_worker, args=(force,),
                         daemon=True, name="status-refresh").start()
    except Exception as e:             # noqa: BLE001 - 线程起不来也要把状态清掉
        with _STATUS_BG_LOCK:
            _STATUS_BG_RUNNING = False
            _STATUS_BG_FAIL_AT = time.time()
            _STATUS_BG_FAIL_MSG = f"后台刷新线程启动失败: {e}"[:300]
        return False
    return True


def _asset_of(fp):
    """读数 → 资产目录：按路径**段**命中资产目录名（不是子串，防「千恋万花」串到别的资产）。"""
    if not fp:
        return None
    dirs = set(_asset_dir_names())
    for seg in re.split(r"[\\/]+", str(fp)):
        if seg in dirs:
            return seg
    return None


def defect_out_path(src, prefix, stem):
    """defect/animdefect 读数落盘位置"""
    adir = _asset_of(src) or "_unsorted"
    d = os.path.join(REPORTS, "defect", adir)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{prefix}_{stem}.json")


def reports_url(fp):
    """读数文件 → 前端 URL（保留子目录；平铺时代写死 `reports/` + basename 的写法在这会断链）。"""
    return _reports_url(os.path.relpath(fp, REPORTS).replace(os.sep, "/"))


def _glb_skins(fp):
    """GLB 的 skin 节点名（= 骨架名）：只读 JSON chunk，纯 stdlib，不开 Blender。"""
    try:
        with open(fp, "rb") as f:
            doc = glbchunk.read_stream_json(
                f, max_json_bytes=200_000_000, decode_errors="replace")[0]
        return {s.get("name") for s in doc.get("skins", []) if s.get("name")}
    except Exception:
        return set()


def _probe_match(path, stem):
    """给 defect 导出挑一份同骨架探针：armature 名相等 > 互相包含"""
    skins = {s.lower() for s in _glb_skins(path)}
    cands = []
    for fp in glob.glob(os.path.join(REPORTS, "*deform*.json")):
        arm = _probe_armature(fp).lower()
        if not arm:
            continue
        if arm in skins:
            cands.append((3, fp))
        elif any(s and (s in arm or arm in s) for s in skins):
            cands.append((2, fp))
    if not cands:                                  # 读不到皮肤名（非蒙皮件）才退回前缀
        pre = [(len(os.path.commonprefix([os.path.basename(c).rsplit("_deform", 1)[0], stem])), c)
               for c in glob.glob(os.path.join(REPORTS, "*deform*.json"))]
        best = max(pre, default=(0, None))
        return (best[1], "按文件名前缀（骨架名未命中）") if best[0] >= 4 else (None, "无匹配探针")
    cands.sort(key=lambda x: (-x[0], -os.path.getmtime(x[1])))
    return cands[0][1], ("按骨架名精确" if cands[0][0] == 3 else "按骨架名近似")


def _model_ref_prefix(adir, mdir):
    md_rel = str(mdir).replace(chr(92), "/")
    if md_rel == adir:
        return ""
    return md_rel[len(adir) + 1:] if adir and md_rel.startswith(adir + "/") else md_rel


def _registered_model_rows(rec):
    adir = rec.get("dir") or ""
    for md in rec.get("model_dirs") or []:
        mdir = md.get("dir")
        if not mdir:
            continue
        prefix = _model_ref_prefix(adir, mdir)
        for name in (md.get("objs") or []) + (md.get("glbs") or []):
            yield md, name, f"{prefix}/{name}" if prefix else name


def _registered_model(rec, rel, *, strict=False):
    """Resolve a registered model."""
    rel_norm = str(rel).replace(chr(92), "/")
    adir = rec.get("dir") or ""
    matches = []
    for md, name, canonical in _registered_model_rows(rec):
        mdir = md["dir"]
        legacy_root = str(mdir).replace(chr(92), "/") == adir and f"{adir}/{name}" == rel_norm
        if canonical == rel_norm or (not strict and (name == rel_norm or legacy_root)):
            cand = _asset_file("", os.path.join(mdir, name))
            match = (cand, md, name, canonical) if cand and os.path.isfile(cand) else None
            if not strict:
                return match
            matches.append(match)
    return matches[0] if len(matches) == 1 else None


def _whitelist_obj(rec, rel, *, strict=False):
    match = _registered_model(rec, rel, strict=strict)
    return match[0] if match else None


def _parts_json_for(rec, md, n, *, reports=None, scope=None):
    """Part report of the selected model."""
    adir = rec.get("dir") or ""
    mdir = md["dir"]
    n_norm = str(n).replace(chr(92), "/")
    dups, inner = duplicate_variant_scope(rec) if scope is None else scope
    base = os.path.splitext(os.path.basename(n_norm))[0]
    stem = variant_readout_stem(mdir, n_norm, base in dups, base in inner.get(mdir, set()))
    names = [str(x).replace(chr(92), "/") for x in (md.get("objs") or []) + (md.get("glbs") or [])]
    exts = {os.path.splitext(x)[1].lower() for x in names if os.path.splitext(os.path.basename(x))[0] == base}
    if len(exts) > 1:
        stem += os.path.splitext(n_norm)[1].lower()
    return os.path.join(reports if reports is not None else REPORTS, "part", adir, stem + "_parts.json")


def _viewer_three_cache_dir(adir, *, reports=None):
    return Path(reports if reports is not None else REPORTS) / "part" / adir / ".viewer-three-v2"


def _viewer_three_cache(adir, canonical, *, reports=None):
    """Viewer-only cache."""
    return str(_viewer_three_cache_dir(adir, reports=reports) / (text_digest(canonical) + "_three.json"))


def _obj_preview_png(adir, canonical, src):
    """低成本 OBJ 速写预览：按源件 mtime/size 落盘缓存，纯 Python 渲染 PNG。"""
    st = os.stat(src)
    sig = f"{st.st_mtime_ns}_{st.st_size}"
    d = os.path.join(REPORTS, "part", adir, ".obj-preview")
    fp = os.path.join(d, text_digest(canonical) + "_" + text_digest(sig) + ".png")
    try:
        if os.path.isfile(fp):
            with open(fp, "rb") as fh:
                return fh.read()
    except OSError:
        pass
    from tools.viewer.obj_preview import render_obj_preview
    body = render_obj_preview(src)
    try:
        os.makedirs(d, exist_ok=True)
        tmp = fp + f".{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "wb") as fh:
            fh.write(body)
        os.replace(tmp, fp)
    except OSError as e:
        _oplog("obj-preview cache write failed: %s", e)
    return body


def _stage_parts_snapshot(pj):
    try:
        body = Path(pj).read_bytes()
    except FileNotFoundError:
        return None, None
    return body, bytes_digest(body)


def _read_stage_hit(out, src, parts_digest, version):
    try:
        body = Path(out).read_bytes()
        cached = json.loads(body)
        if (_stage_parts_issue(cached, parts_digest) or cached.get("stage_source_snapshot") != version
                or not all(k in cached for k in ("facing", "uv_density", "defect_edges"))):
            return None
        source_sha256 = _source_sha256(src)
        return body if source_sha256 and cached.get("stage_source_sha256") == source_sha256 else None
    except (OSError, ValueError):
        return None


def _stage_parts_issue(cached, parts_digest):
    if not isinstance(cached, dict):
        return "缓存不是 JSON 对象"
    if "stage_parts_sha256" not in cached:
        return "缓存缺少部件报告指纹"
    if cached["stage_parts_sha256"] != parts_digest:
        return "部件报告已移除" if parts_digest is None else "部件报告内容与缓存不一致"
    return None


def _stage_inflight_call(key, builder):
    """同身份舞台的冷启动只构建一次；等待者复用 leader 的结果或异常。"""
    with _STAGE_INFLIGHT_LOCK:
        fut = _STAGE_INFLIGHT.get(key)
        owner = fut is None
        if owner:
            fut = Future()
            _STAGE_INFLIGHT[key] = fut
    if not owner:
        return fut.result(timeout=_STAGE_WAIT_TIMEOUT)
    try:
        result = builder()
    except BaseException as e:
        if not fut.done():
            fut.set_exception(e)
        raise
    else:
        fut.set_result(result)
        return result
    finally:
        with _STAGE_INFLIGHT_LOCK:
            if _STAGE_INFLIGHT.get(key) is fut:
                del _STAGE_INFLIGHT[key]


def _asset_bases():
    """资产可能落盘的三个物理根（顺序 = 主仓根 → rigcheck-assets → rigcheck-dist）。"""
    return _asset_bases_core(ROOT)


def _asset_root(adir):
    """资产目录的**物理**绝对路径（按 `_asset_bases()` 顺序取第一个存在的），没有则 None。"""
    if not adir:
        return None
    for b in _asset_bases():
        d = os.path.normpath(os.path.join(b, adir))
        if os.path.isdir(d):
            return os.path.abspath(d)
    return None


def _asset_rel_url(adir, rel):
    """资产内相对路径 → 可直接给 <img src> 的 URL（口径见 `_asset_root`）。"""
    return "/" + quote(f"{adir}/{str(rel).replace(os.sep, '/').lstrip('/')}")


_VIEW_SLOTS = ("三视图输入源", "views", "整件三视图")

_VIEW_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _compare_views(aroot, adir, outfit_req, rel):
    """对照闸要并排的参考图 views：返回 [{role, url}]。"""
    views = []
    segs = str(rel).replace("\\", "/").split("/")
    outfit_dir = (outfit_req if outfit_req and os.path.isdir(os.path.join(aroot, outfit_req))
                  else (segs[0] if len(segs) > 1 and os.path.isdir(os.path.join(aroot, segs[0])) else ""))
    search_bases = ([outfit_dir] if outfit_dir else []) + [""]
    for rel_base in search_bases:
        for role in ("front", "left", "right", "back", "sheet"):
            vp = None
            for slot in _VIEW_SLOTS:
                for ext in _VIEW_EXTS:
                    cand = os.path.join(aroot, rel_base, "参考图", slot, f"{role}{ext}")
                    if os.path.isfile(cand):
                        vp = cand
                        break
                if vp:
                    break
            if vp:
                views.append({"role": role,
                              "url": _asset_rel_url(adir, os.path.relpath(vp, aroot))})
        if views:                    # 服装层命中就用它（同服装对照，不混主立绘）
            break
    return views


def _asset_file(adir, rel):
    """登记件 → 绝对路径，跨资产物理根解析（账本搬家 0c4ef6d 收口漏网：_whitelist_obj"""
    return locate_asset_file(adir, rel, _asset_bases())


def _source_sha256(fp):
    """Full source fingerprint for linking evidence to the decoded stage."""
    def stamp():
        st = os.stat(fp)
        return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size

    try:
        before = stamp()
        hit = _SRC_SHA_CACHE.get(fp)
        if hit and hit[0] == before:
            return hit[1]
        sha = sha256_file(fp)
        if before != stamp():
            return None
        _SRC_SHA_CACHE[fp] = (before, sha)
        return sha
    except OSError:
        return None


def _src_sha(fp):
    sha = _source_sha256(fp)
    return sha[:16] if sha else None


def _multipart_for(pdir, name):
    """变体 → multipart 读数摘要。"""
    stem = os.path.splitext(os.path.basename(str(name)))[0]
    ext = os.path.splitext(str(name))[1].lower()
    cands = (("_obj_multipart.json", "_multipart.json") if ext == ".obj"
             else ("_multipart.json", "_obj_multipart.json"))
    for suffix in cands:
        fp = os.path.join(pdir, stem + suffix)
        if not os.path.isfile(fp):
            continue
        try:
            d = _load_json_checked(fp)
        except Exception:
            return {"broken": True, "json": _reports_url("part", os.path.basename(pdir),
                                                          stem + suffix)}
        if ext == ".obj":
            d.setdefault("format", "obj")
        return {"file": d.get("file"), "rev": d.get("rev"), "verdict": d.get("verdict_code"),
                "codes": d.get("codes"), "format": d.get("format"),
                "l0": d.get("l0"), "summary": d.get("summary"), "parts": d.get("parts") or [],
                "json": _reports_url("part", os.path.basename(pdir), stem + suffix)}
    return None


def _partmap(adir):
    out = {"asset": adir, "variants": [], "diffs": [], "pngs": [], "selection": None, "error": None}
    err = _asset_dir_ok(adir)
    if err:
        return {**out, "error": f"非法资产目录名（{err}）"}
    rec = _status_asset(adir)
    if rec is None:
        return {**out, "error": "status.json 无此资产（跑 python _rigcheck/run.py status 后刷新）"}
    pdir = os.path.join(REPORTS, "part", adir)
    stems = {}
    dups, inner = duplicate_variant_scope(rec)
    for md in rec.get("model_dirs") or []:
        _stem_exts: dict[str, set[str]] = {}
        for _n in (md.get("objs") or []) + (md.get("glbs") or []):
            _s = os.path.splitext(os.path.basename(str(_n).replace("\\", "/")))[0]
            _stem_exts.setdefault(_s, set()).add(os.path.splitext(str(_n).replace("\\", "/"))[1].lower())
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            base_stem = os.path.splitext(os.path.basename(n))[0]
            inner_dup = base_stem in inner.get(md["dir"], set())
            read_stem = variant_readout_stem(md["dir"], n, base_stem in dups, inner_dup)
            if len(_stem_exts.get(base_stem, set())) > 1:
                read_stem = f"{read_stem}{os.path.splitext(str(n).replace(chr(92), '/'))[1].lower()}"
            md_rel = str(md["dir"]).replace("\\", "/")
            prefix = md_rel[len(adir) + 1:] if md_rel.startswith(adir + "/") else md_rel
            name = f"{prefix}/{n}" if (base_stem in dups or inner_dup) else n
            model_prefix = _model_ref_prefix(adir, md["dir"])
            e = {"name": name, "dir": md["dir"], "model_ref": f"{model_prefix}/{n}" if model_prefix else n,
                 "registered": False,
                 "format": os.path.splitext(n)[1].lower().lstrip("."),
                 "url_md": "/" + quote(md["dir"] + "/" + n),
                 "src_sha": _src_sha(_asset_file("", os.path.join(md["dir"], n)) or "")}
            if e["format"] == "obj" and e.get("model_ref"):
                e["preview_url"] = ("/api/obj-preview?dir=" + quote(adir)
                                    + "&obj=" + quote(e["model_ref"]) + "&exact=1")
            jp = os.path.join(pdir, read_stem + "_parts.json")
            if os.path.isfile(jp):
                try:
                    r = _load_json_checked(jp)
                    parts = r.get("parts") or []
                    e.update(registered=True, raw_components=r.get("raw_components"),
                             verts=r.get("verts"), faces=r.get("faces"),
                             n_parts=len(parts),
                             n_suspect=sum(1 for p in parts if p.get("suspect")),
                             json=_reports_url("part", adir, os.path.basename(jp)))
                except Exception:
                    e["broken"] = True
            stems[read_stem] = e
    out["variants"] = sorted(stems.values(), key=lambda x: x["name"])
    for e in out["variants"]:
        mp = _multipart_for(pdir, e["name"])
        if mp:
            e["multipart"] = mp
    sp = os.path.join(pdir, "_selection.json")
    if os.path.isfile(sp):
        try:
            out["selection"] = _load_json_checked(sp)
        except Exception as e:  # noqa: BLE001
            out["selection_error"] = f"_selection.json 解析失败（{type(e).__name__}: {e}）"
    for fp in sorted(glob.glob(os.path.join(pdir, "_diff_*.json"))):
        try:
            d = _load_json_checked(fp)
            out["diffs"].append({
                "file": _reports_url("part", adir, os.path.basename(fp)),
                "a": d.get("a"), "b": d.get("b"), "axes_swapped": d.get("axes_swapped"),
                "same_topology": d.get("same_topology"),
                # 好坏判词已从 Δ 表撤掉（docs/1047）：真实对照不带方向。这里只如实给
                # 「哪些键变了、往哪边变」，好坏交给 rigfit。worse_keys 保留为空以兼容旧前端。
                "worse_keys": [m["key"] for m in d.get("metrics", []) if m.get("worse") is True],
                "changed_keys": [{"key": m["key"], "dir": m.get("dir", ""),
                                  "delta": m.get("delta")} for m in d.get("metrics", [])
                                 if m.get("delta")]})
        except Exception as e:  # noqa: BLE001
            out["diffs"].append({
                "file": _reports_url("part", adir, os.path.basename(fp)),
                "broken": True, "why": f"{type(e).__name__}: {e}"})
    for mp in glob.glob(os.path.join(REPORTS, "*_parts", "*_meta.json")):
        try:
            if os.path.basename(os.path.dirname(mp)) != adir + "_parts":
                continue
            m = _load_json_checked(mp)
            stem = os.path.splitext(os.path.basename(m.get("in") or ""))[0]
            if stem in dups:
                continue   # 跨源同名件：meta.in 只有裸文件名，归不到具体源，宁缺勿错
            if stem in stems:
                rel = os.path.relpath(os.path.dirname(mp), HERE).replace("\\", "/")
                pngs = m.get("pngs") or []
                preview = None
                pbytes = 0
                pw = ph = None
                if pngs and os.path.isfile(os.path.join(os.path.dirname(mp), pngs[0])):
                    fp = os.path.join(os.path.dirname(mp), pngs[0])
                    rdir = os.path.relpath(os.path.dirname(mp), REPORTS).replace(os.sep, "/")
                    preview = _reports_url(rdir, pngs[0])
                    pbytes = os.path.getsize(fp)
                    try:
                        with open(fp, "rb") as fh:
                            if fh.read(8) == b"\x89PNG\r\n\x1a\n":
                                fh.seek(16)
                                pw = int.from_bytes(fh.read(4), "big")
                                ph = int.from_bytes(fh.read(4), "big")
                    except OSError:
                        pw = ph = None
                out["pngs"].append({"in": m["in"], "tag": m.get("tag"),
                                    "total_parts": m.get("total_parts"),
                                    "dir": _tool_url(rel) + "/",
                                    "pngs": pngs, "preview": preview,
                                    "preview_bytes": pbytes,
                                    "preview_w": pw, "preview_h": ph})
        except Exception:
            pass
    return out


def _glb_bbox(fp):
    """GLB 全部 POSITION accessor 的联合包围盒（min/max 三元组）"""
    try:
        with open(fp, "rb") as f:
            doc = glbchunk.read_stream_json(
                f, max_json_bytes=200_000_000, decode_errors="replace")[0]
        accs = doc.get("accessors") or []
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        hit = 0
        for m in doc.get("meshes") or []:
            for pr in m.get("primitives") or []:
                ai = (pr.get("attributes") or {}).get("POSITION")
                if ai is None or ai >= len(accs):
                    continue
                a = accs[ai]
                mn, mx = a.get("min"), a.get("max")
                if not mn or not mx or len(mn) < 3 or len(mx) < 3:
                    continue
                hit += 1
                for k in range(3):
                    lo[k] = min(lo[k], float(mn[k]))
                    hi[k] = max(hi[k], float(mx[k]))
        return (lo, hi) if hit else None
    except Exception:
        return None


def _find_asset_glb(adir, stem):
    """按 stem 找交付 GLB（实现单源 core.asset_locate）。"""
    return find_asset_glb(adir, stem, _asset_bases())


def _find_asset_glb_norm(adir, stem):
    """资产根 glob 兜底（实现单源 core.asset_locate）。"""
    return find_asset_glb_norm(adir, stem, _asset_bases())


def _uv_hot_view(adir, stem, hot):
    """热区投影到标准正视图：给出底图 URL + 每个点的屏幕百分比坐标与身高带。"""
    front = os.path.join(REPORTS, "shots_" + stem, stem + "_front.png")
    if not os.path.isfile(front):
        return None
    sidecar = os.path.join(REPORTS, "shots_" + stem, stem + "_facing.json")
    try:
        face = read_json(sidecar)
    except Exception:
        return None
    fd = face.get("front_dir") or [0, 0]
    fx, fy = float(fd[0]), float(fd[1])
    proj = {(0, 1): (0, -1), (0, -1): (0, 1), (1, 0): (2, -1), (-1, 0): (2, 1)}.get((int(fx), int(fy)))
    if not proj:
        return None
    ui, mirror = proj
    glb = _find_asset_glb(adir, stem)
    if not glb:
        glb, _ = _find_asset_glb_norm(adir, stem)
    if not glb:
        return None
    box = _glb_bbox(glb)
    if not box:
        return None
    lo, hi = box
    ctr = [(lo[k] + hi[k]) / 2 for k in range(3)]
    half = max(hi[0] - lo[0], hi[1] - lo[1], 1e-6) / 2 * 1.15
    pts = []
    for h in hot or []:
        xyz = h.get("center_xyz_m") or [0, 0, 0]
        if len(xyz) < 2:
            continue
        u = float(xyz[ui]) - ctr[ui]
        px = 50 + mirror * u / half * 50
        py = 50 - (float(xyz[1]) - ctr[1]) / half * 50
        pts.append({"px": round(px, 1), "py": round(py, 1),
                    "xyz": xyz, "px_per_m": h.get("px_per_m"), "area_pct": h.get("area_pct")})
    src = face.get("source") or ""
    return {"front": _reports_url(f"shots_{stem}", f"{stem}_front.png"),
            "points": pts, "half_m": round(half, 4), "center": [round(v, 4) for v in ctr],
            "facing_axis": face.get("blender_axis") or "",
            "facing_source": src,
            "proj_axis": ["x", "y", "z"][ui],
            "mirror": mirror,
            "scale_note": ("示意投影：按交付 GLB 顶点 bbox + 标准正交取景（×1.15 留白）算；"
                           f"正面轴由 shot_turnaround 逐件判（{face.get('blender_axis') or '?'}，{src}）、"
                           f"投影取 {['x', 'y', 'z'][ui]} 轴{'（镜像）' if mirror < 0 else ''}。"
                           "未逐节点变换，底图仅用于「糊岛在身体哪里」的目视定位，不作像素尺。")}


_PBR_SLOT_RE = re.compile(
    r"^(?P<stem>.+?)[_-](?P<slot>basecolor|base_color|albedo|diffuse|normal|metallic|roughness)"
    r"\.(?P<ext>jpe?g|png|webp)$", re.I)


def _pbr_base_key(name):
    """把 `...-v4_2K` / `...-v4-uv` / `...-v4-4k` 归一成同一版本键"""
    s = os.path.splitext(os.path.basename(str(name or "")))[0].lower()
    s = re.sub(r"[_-](basecolor|base_color|albedo|diffuse|normal|metallic|roughness)$", "", s)
    s = re.sub(r"[_-](uv|pbr)$", "", s)
    s = re.sub(r"[_-](2k|4k|8k)$", "", s)
    return s


def _uv_pbr_maps(adir, stem):
    """同源 PBR 散图定位（2026-12-06）：只返回与当前件同版本键的四张图 URL，不改盘。"""
    root = _asset_root(adir)
    if not root:
        return None
    want = _pbr_base_key(stem)
    want_res = re.search(r"(2k|4k|8k)", str(stem or "").lower())
    groups = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            m = _PBR_SLOT_RE.match(name)
            if not m:
                continue
            slot = m.group("slot").lower()
            slot = "basecolor" if slot in ("base_color", "albedo", "diffuse") else slot
            key = (dirpath, m.group("stem"))
            groups.setdefault(key, {})[slot] = os.path.join(dirpath, name)
    best = None
    for (dirpath, cand_stem), slots in groups.items():
        if _pbr_base_key(cand_stem) != want:
            continue
        # 盘侧新铺的 Tripo3D p2 散图把分辨率写在**目录名**（贴图生成（2Kpbr））而不是文件名里，
        # 只看 stem 会得到 res=""；目录名兜底，stem 命中仍优先。
        cand_res = (re.search(r"(2k|4k|8k)", cand_stem.lower())
                    or re.search(r"(2k|4k|8k)", dirpath.lower()))
        if want_res and (not cand_res or cand_res.group(1) != want_res.group(1)):
            continue
        score = len(slots) * 10 + (25 if "pbr" in dirpath.lower() else 0)
        if not want_res and cand_res and cand_res.group(1) == "2k":
            score += 5
        if best is None or score > best[0]:
            best = (score, dirpath, cand_stem, slots)
    if not best:
        return None
    _, dirpath, cand_stem, slots = best
    # 注意：不能复用循环里最后那次 cand_res——它属于最后一个候选，不一定是 best。
    cand_res = (re.search(r"(2k|4k|8k)", cand_stem.lower())
                or re.search(r"(2k|4k|8k)", dirpath.lower()))
    missing = [s for s in ("basecolor", "normal", "roughness", "metallic") if s not in slots]
    return {
        "stem": cand_stem,
        "folder": repo_rel(dirpath),
        "res": (cand_res.group(1).upper() if cand_res else ""),
        "slots": {k: _asset_rel_url(adir, os.path.relpath(v, root)) for k, v in slots.items()},
        "complete": not missing,
        "missing": missing,
    }


def _uv_glb_for(adir, stem):
    """(adir, stem) → (glb, matched)，带进程内解析缓存。"""
    key = (adir, stem)
    now = time.time()
    with _UV_CACHE_LOCK:
        hit = _UV_GLB_CACHE.get(key)
    if hit:
        glb, matched, at = hit
        if glb and os.path.isfile(glb):
            return glb, matched
        if not glb and now - at < _UV_GLB_NONE_TTL:
            return None, None
    glb = _find_asset_glb(adir, stem)
    matched = "exact" if glb else None
    if not glb:
        glb, matched = _find_asset_glb_norm(adir, stem)
    with _UV_CACHE_LOCK:
        _UV_GLB_CACHE[key] = (glb, matched, now)
    return glb, matched


def _uv_mesh(adir, stem):
    """判读件的精简几何（three 直吃）：POSITION + TEXCOORD_0 + indices + bbox。"""
    MAX_VERTS = 120_000
    glb, matched = _uv_glb_for(adir, stem)
    if not glb:
        return {"error": f"找不到 {stem}.glb（资产根 / asset.json 指针 / 归一化改名都没有）；"
                         "读数仍有效，几何视图跳过"}
    try:
        from core import glbchunk
        before = os.stat(glb)
        doc, binb = glbchunk.load(glb)
        accs = doc.get("accessors") or []
        positions, uvs, indices = [], [], []
        vbase = 0
        complete = True
        for m in doc.get("meshes") or []:
            for pr in m.get("primitives") or []:
                if pr.get("mode", 4) != 4:
                    complete = False
                attrs = pr.get("attributes") or {}
                pi, ti = attrs.get("POSITION"), attrs.get("TEXCOORD_0")
                if pi is None or ti is None or pi >= len(accs) or ti >= len(accs):
                    complete = False
                    continue
                if vbase >= MAX_VERTS:
                    break
                prows = glbchunk.read_accessor(doc, binb, pi)
                urows = glbchunk.read_accessor(doc, binb, ti)
                if not prows or not urows:
                    complete = False
                    continue
                n = min(len(prows), len(urows), MAX_VERTS - vbase)
                ii = pr.get("indices")
                irows = (glbchunk.read_accessor(doc, binb, ii)
                         if ii is not None and ii < len(accs) else None)
                if n != len(prows) or n != len(urows) or (ii is not None and not irows):
                    complete = False
                if not irows:
                    irows = [[k] for k in range(n)]
                for row in prows[:n]:
                    positions.extend(float(v) for v in row[:3])
                for row in urows[:n]:
                    uvs.extend(float(v) for v in row[:2])
                if len(irows) % 3:
                    complete = False
                for row in irows:
                    if row and 0 <= int(row[0]) < n:
                        indices.append(int(row[0]) + vbase)
                    else:
                        complete = False
                vbase += n
        if not positions:
            return {"error": "GLB 没有可读的 POSITION/TEXCOORD_0（可能是无 UV 白模）"}
        lo = [min(positions[k::3]) for k in range(3)]
        hi = [max(positions[k::3]) for k in range(3)]
        out = {"stem": stem, "source": repo_rel(glb), "match": matched,
               "positions": positions, "uvs": uvs, "indices": indices, "bbox": [lo, hi],
               "vertices": vbase, "triangles": len(indices) // 3,
               "truncated": vbase >= MAX_VERTS}
        # Bind the compact mesh to the same source identity used by G1.
        sha = _src_sha(glb) if complete and not out["truncated"] else None
        after = os.stat(glb)
        if sha and (before.st_mtime_ns, before.st_size, before.st_ino) == (
                after.st_mtime_ns, after.st_size, after.st_ino):
            out["src_sha"] = sha
        pbr = _uv_pbr_maps(adir, stem)
        if pbr:
            out["pbr"] = pbr
        return out
    except Exception as e:
        return {"error": f"GLB 几何读取失败: {e}"}


def _b64_f32(vals):
    """float 列表 → 小端 Float32 base64（浏览器 DataView/Float32Array 直读）。"""
    a = array.array("f", vals)
    if sys.byteorder != "little":
        a.byteswap()
    return base64.b64encode(a.tobytes()).decode("ascii")


def _b64_u32(vals):
    a = array.array("I", vals)
    if sys.byteorder != "little":
        a.byteswap()
    return base64.b64encode(a.tobytes()).decode("ascii")


def _compact_uv_mesh(out):
    """把 4MB 级 float/int JSON 压成 1.7MB 级 base64"""
    d = dict(out)
    d["encoding"] = "f32b64"
    d["positions_b64"] = _b64_f32(d.pop("positions", []))
    d["uvs_b64"] = _b64_f32(d.pop("uvs", []))
    d["indices_b64"] = _b64_u32(d.pop("indices", []))
    return d


def _uv_mesh_cached_body(key, glb, sig):
    """命中时返回缓存 body；PBR 目录指纹过期也算未命中。调用方不持锁。"""
    now = time.time()
    with _UV_CACHE_LOCK:
        hit = _UV_MESH_CACHE.get(key)
        if not hit or hit[0] != glb or hit[1] != sig:
            return None
        pbr_dir, pbr_sig, built_at, body = hit[2], hit[3], hit[4], hit[5]
        fresh = False
        if pbr_dir:
            try:
                fresh = os.stat(pbr_dir).st_mtime_ns == pbr_sig
            except OSError:
                fresh = False
        elif now - built_at < 30:       # 无 PBR 的件：30s 内也不重扫贴图目录
            fresh = True
        if not fresh:
            return None
        _UV_MESH_CACHE.move_to_end(key)
        return body


def _uv_mesh_body(adir, stem, compact=False):
    """/api/uvmesh 的字节出口：同源 GLB 只解析/序列化一次，直通 Content-Length。"""
    glb, _ = _uv_glb_for(adir, stem)
    if not glb:
        return json.dumps(_uv_mesh(adir, stem), ensure_ascii=False).encode("utf-8")
    try:
        st = os.stat(glb)
        sig = (st.st_mtime_ns, st.st_size, getattr(st, "st_ino", 0))
    except OSError:
        return json.dumps(_uv_mesh(adir, stem), ensure_ascii=False).encode("utf-8")

    key = (adir, stem, bool(compact))
    body = _uv_mesh_cached_body(key, glb, sig)
    if body is not None:
        return body

    # 2026-12-06 请求层：冷缓存并发不是“重复写缓存”，是 8 个线程各解析一遍。
    # owner 在锁外解析，waiter 等同一个 Future；键带 glb+sig，换件/重导不会 join 旧任务。
    flight_key = (key, glb, sig)
    with _UV_CACHE_LOCK:
        fut = _UV_MESH_INFLIGHT.get(flight_key)
        owner = fut is None
        if owner:
            fut = Future()
            _UV_MESH_INFLIGHT[flight_key] = fut
    if not owner:
        try:
            return fut.result(timeout=_UV_MESH_WAIT_TIMEOUT)
        except FutureTimeout:
            return json.dumps({"error": "同源几何生成超时（等待超过 %ds）" % _UV_MESH_WAIT_TIMEOUT},
                              ensure_ascii=False).encode("utf-8")
        except Exception as e:          # noqa: BLE001 - 同件解析失败要回人话，不让等待线程悬着
            return json.dumps({"error": f"同源几何生成失败：{e}"},
                              ensure_ascii=False).encode("utf-8")

    try:
        # 成为 owner 前可能刚好有别的请求写完缓存；再查一次，避免白解析。
        body = _uv_mesh_cached_body(key, glb, sig)
        if body is not None:
            fut.set_result(body)
            return body

        out = _uv_mesh(adir, stem)
        if compact and "error" not in out:
            out = _compact_uv_mesh(out)
        body = json.dumps(out, ensure_ascii=False).encode("utf-8")
        if "error" in out:                 # 坏件不缓存：修好 GLB 后下一请求要能重试
            fut.set_result(body)
            return body
        pbr = out.get("pbr") or {}
        pbr_dir = os.path.join(ROOT, pbr.get("folder") or "") if pbr.get("folder") else ""
        pbr_sig = None
        if pbr_dir and os.path.isdir(pbr_dir):
            try:
                pbr_sig = os.stat(pbr_dir).st_mtime_ns
            except OSError:
                pbr_dir = ""
        else:
            pbr_dir = ""
        with _UV_CACHE_LOCK:
            _UV_MESH_CACHE[key] = (glb, sig, pbr_dir, pbr_sig, time.time(), body)
            _UV_MESH_CACHE.move_to_end(key)
            while len(_UV_MESH_CACHE) > _UV_MESH_MAX_ENTRIES:
                _UV_MESH_CACHE.popitem(last=False)
        fut.set_result(body)
        return body
    except BaseException as e:
        if not fut.done():
            fut.set_exception(e)
        raise
    finally:
        with _UV_CACHE_LOCK:
            if _UV_MESH_INFLIGHT.get(flight_key) is fut:
                del _UV_MESH_INFLIGHT[flight_key]


def _thumb_bytes(fp, width=480):
    """参考图 → WebP 缩略图字节；按 (源路径, 宽, mtime_ns, size) 做 LRU。"""
    try:
        st = os.stat(fp)
    except OSError:
        return None
    key = (fp, int(width), st.st_mtime_ns, st.st_size)
    with _THUMB_LOCK:
        hit = _THUMB_CACHE.get(key)
        if hit is not None:
            _THUMB_CACHE.move_to_end(key)
            return hit
    try:
        from PIL import Image, ImageOps
        with Image.open(fp) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((int(width), int(width)), Image.LANCZOS)
            if im.mode in ("RGBA", "LA") or "A" in im.getbands():
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=82, method=4)
            body = buf.getvalue()
    except Exception:
        return None
    with _THUMB_LOCK:
        _THUMB_CACHE[key] = body
        _THUMB_CACHE.move_to_end(key)
        while len(_THUMB_CACHE) > _THUMB_MAX_ENTRIES:
            _THUMB_CACHE.popitem(last=False)
    return body


def _uv_map_fallback(adir, base, c):
    """读数 uvmap 空但同 stem 的 PNG 在盘 → 补登记路径（reports 是生成物不进库，只能在"""
    if c.get("uvmap"):
        return c
    stem = base[:-5] if base.lower().endswith(".json") else base
    if stem.lower().endswith("_uv"):            # 读数名 <件>_uv.json → 图名 <件>_uvmap.png
        stem = stem[:-3]
    png = stem + "_uvmap.png"
    if not os.path.isfile(os.path.join(REPORTS, "uv", adir, png)):
        return c
    return {**c, "uvmap": _reports_url("uv", adir, png).lstrip("/"),
            "uvmap_note": (str(c.get("uvmap_note") or "") + " 此图为同 stem 在盘读数补登记（JSON 字段曾漏写）。").strip()}


def _fixture_uv(adir):
    """夹具侧的三问读数（同 _fixture_entries 的口径）：只从 env 注入的目录追加，不改真实条目。"""
    root = os.environ.get(_FIXTURE_ENV) or ""
    if not root:
        return []
    got = []
    for fp in sorted(glob.glob(os.path.join(root, "uv", adir, "*.json"))):
        try:
            got.append(_load_json_checked(fp))
        except Exception as e:                 # 夹具坏了要能看见
            print(f"[fixture] uv 读数解析失败 {fp}: {e}", file=sys.stderr)
    return got


def _uvreports(adir):
    out = {"asset": adir, "reports": [], "area_budgets": [], "error": None}
    err = _asset_dir_ok(adir)
    if err:
        return {**out, "error": f"非法资产目录名（{err}）"}
    idx = _outfit_index(_status_asset(adir) or {})
    udir = os.path.join(REPORTS, "uv", adir)
    skipped = []
    for fp in sorted(glob.glob(os.path.join(udir, "*.json")), key=os.path.getmtime, reverse=True):
        try:
            c = _load_json_checked(fp)
            base = os.path.basename(fp)
            if c.get("tool") == "uv_area_budget.py":
                out["area_budgets"].append(_stamp_outfit(idx, {
                    **c,
                    "jsonpath": _reports_url("uv", adir, base).lstrip("/"),
                    "mtime": os.path.getmtime(fp)}, "file", base))
            else:
                c = _uv_map_fallback(adir, base, c)
                if str(c.get("file", "")).lower().endswith(".glb") and c.get("worst_islands_world"):
                    hv = _uv_hot_view(adir, os.path.splitext(str(c["file"]).split("/")[-1])[0],
                                      c["worst_islands_world"])
                    if hv:
                        c = {**c, "hot_view": hv}
                out["reports"].append(_stamp_outfit(idx, {
                    "file": _reports_url("uv", adir, base),
                    "mtime": os.path.getmtime(fp), **c}, "file", base))
        except Exception as e:                 # 单份坏读数不该带走整页，但要留痕（别静默）
            print(f"[uv] 读数跳过 {fp}: {e}", file=sys.stderr)
            skipped.append(os.path.basename(fp))
    if skipped and not out["reports"]:
        out["error"] = (f"{len(skipped)} 份 UV 读数全部解析失败（如 {skipped[0]}）"
                        "——不是「本资产没有 UV 读数」，修好或删掉重导")
    for c in _fixture_uv(adir):
        out["reports"].append(_stamp_outfit(idx, {
            "file": c.get("file") or adir, "mtime": 2 ** 31 - 1, "fixture": True, **c},
            "file", str(c.get("file") or adir)))
    return out


def _texreports(adir):
    """贴图/材质结构读数，与 _uvreports 同构。"""
    out = {"asset": adir, "reports": [], "error": None}
    err = _asset_dir_ok(adir)
    if err:
        return {**out, "error": f"非法资产目录名（{err}）"}
    idx = _outfit_index(_status_asset(adir) or {})
    tdir = os.path.join(REPORTS, "texture", adir)
    skipped = []
    for fp in sorted(glob.glob(os.path.join(tdir, "*.json")), key=os.path.getmtime, reverse=True):
        try:
            base = os.path.basename(fp)
            out["reports"].append(_stamp_outfit(idx, {
                "file": _reports_url("texture", adir, base),
                "mtime": os.path.getmtime(fp), **_load_json_checked(fp)}, "file", base))
        except Exception as e:  # noqa: BLE001
            print(f"[texture] 读数跳过 {fp}: {e}", file=sys.stderr)
            skipped.append(os.path.basename(fp))
    if skipped and not out["reports"]:
        out["error"] = (f"{len(skipped)} 份贴图读数全部解析失败（如 {skipped[0]}）"
                        "——不是「本资产没有贴图读数」，修好或删掉重导")
    return out



def _post_ref_art(h, req):
    """/api/ref-art 的处理体"""
    adir, path = req.get("dir", ""), req.get("path", "")
    rel_in = req.get("rel", "")     # 仓库内相对路径（推测图晋升），优先于外部 path
    role = req.get("role", "art")
    outfit = (req.get("outfit") or "").strip()
    _bad = _path_component_ok(adir, "dir", 80)   # E7/P1 同类：isdir 挡不住 ../existing
    if not _bad:
        _bad = _path_component_ok(outfit, "outfit")
    if _bad:
        return h._json({"error": _bad}, 400)
    root = _asset_root(adir)
    if root is None or adir.startswith(("_", "docs", "reports")):
        return h._json({"error": f"资产目录不存在: {adir}"}, 400)
    src, _src_err = _ref_art_src(adir, path, rel_in)
    if _src_err:
        return h._json({"error": _src_err}, 400)
    if not src.lower().endswith(IMG_EXT):
        return h._json({"error": f"源图片格式不支持（只收 {'/'.join(IMG_EXT)}）: {src}"}, 400)
    dest_dir, sub, bname, key, slot_key = ref_art_dest(root, outfit, role, src)
    if dest_dir is None:
        return h._json({"error": f"未知 role: {role}"}, 400)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, bname)
    if os.path.abspath(src) != os.path.abspath(dest):
        shutil.copy(src, dest)
    rel = f"{sub}/{bname}"
    ap = _ledger_file(adir)   # 权威账本在 dist 时写回 dist（refs 仍记资产相对路径）
    if os.path.isfile(ap):
        try:
            aj = _load_json_checked(ap)
            refs = aj.setdefault("refs", {})
            if outfit:
                node = refs.setdefault("outfits", {}).setdefault(outfit, {})
                if slot_key == "character_art":
                    node["character_art"] = rel
                    keypath = f"outfits.{outfit}.character_art"
                else:
                    node.setdefault("views", {})[slot_key] = rel
                    keypath = f"outfits.{outfit}.views.{slot_key}"
            else:
                if key == "character_art":
                    refs["character_art"] = rel
                    keypath = "character_art"
                else:
                    refs.setdefault("views", {})[role] = rel
                    keypath = "views." + role
            write_json(ap, aj, indent=2)
            return h._json({"ok": True, "rel": rel, "role": role, "outfit": outfit,
                               "registered": True,
                               "note": f"asset.json refs.{keypath} 已更新"})
        except Exception as e:
            _oplog("ref-art asset.json 更新失败 %s: %s", adir, e)
            refview = f"--ref-view {outfit}.{slot_key}={rel}" if outfit \
                     else f"--ref-art {rel}"
            return h._json({"ok": True, "rel": rel, "role": role, "outfit": outfit,
                               "registered": False,
                               "note": f"图片已拷入但 asset.json 更新失败（{e}）；"
                                       f"手工登记: python _rigcheck\\tools/asset/manifest.py --asset {adir} {refview} --out {adir}\\asset.json"})
    return h._json({"ok": True, "rel": rel, "role": role, "outfit": outfit, "registered": False,
                       "note": f"图片已拷入 {adir}/{sub.replace('/', '')}/（该资产暂无 asset.json，refs 未落盘）；"
                               f"建 asset.json 后补 refs.{'outfits.' + outfit + '.' if outfit else ''}{'character_art' if role == 'art' else 'views.' + role} = {rel}"})


def _post_verdict(h, req):
    """/api/verdict 的处理体"""
    out, code = _g2_apply_verdict(req.get("dir", ""), req.get("outfit", ""),
                                   req.get("id", ""), req.get("state", ""),
                                   req.get("note", ""))
    return h._json(out, code)


def _post_g2_utilization(h, req):
    """/api/g2-utilization"""
    adir = str(req.get("dir", "") or "").strip()
    outfit = str(req.get("outfit", "") or "").strip()
    err = _asset_dir_ok(adir)
    if err:
        return h._json({"error": f"非法资产目录名（{err}）"}, 400)
    if outfit:
        err = _path_component_ok(outfit, "outfit")
        if err:
            return h._json({"error": err}, 400)
    raw = str(req.get("value", "")).strip().replace("%", "")
    try:
        value = round(float(raw), 1)
    except (TypeError, ValueError):
        return h._json({"error": "value 需要 0–100 的百分数"}, 400)
    if not (0 <= value <= 100):
        return h._json({"error": "value 需要 0–100 的百分数"}, 400)
    rec = _status_asset(adir)
    if rec is None:
        return h._json({"error": "status.json 无此资产（先跑 run.py status）"}, 404)
    with _VERDICT_LOCK:
        fp = _asset_file(rec["dir"], TEXTURE_VERDICT_FILE)
        if fp is None:
            for legacy in TEXTURE_VERDICT_LEGACY:
                fp = _asset_file(rec["dir"], legacy)
                if fp is not None:
                    break
        if fp is None:
            return h._json({"error": f"资产根无 {TEXTURE_VERDICT_FILE}"}, 404)
        try:
            cj = _load_json_checked(fp)
        except Exception as e:
            return h._json({"error": f"{fp.name} 解析失败: {e}"}, 500)
        if not isinstance(cj.get("checks"), list):
            return h._json({"error": f"{fp.name} 缺 checks 数组"}, 400)
        if cj.get("outfit") and outfit and cj["outfit"] != outfit:
            return h._json({"error": f"表登记的是 {cj['outfit']}，与当前服装 {outfit} 不一致"}, 409)
        chk = next((c for c in cj["checks"]
                    if isinstance(c, dict) and c.get("id") == "utilization"), None)
        if chk is None:
            return h._json({"error": "本表没有 utilization 行"}, 404)
        now = datetime.now().astimezone()
        chk["status"] = "pass"
        chk["utilization"] = value
        chk["utilization_at"] = now.isoformat(timespec="seconds")
        chk["utilization_by"] = os.environ.get("USERNAME") or os.environ.get("USER") or "local"
        chk["detail"] = f"Utilization {value:g}% 已记录（Tripo 网页版读数，{now.isoformat(timespec='seconds')}）"
        cj["updated"] = date.today().isoformat()
        log = cj.setdefault("verdict_log", [])
        if isinstance(log, list):
            log.append({"id": "utilization", "state": value, "kind": "utilization",
                        "at": now.isoformat(timespec="seconds"),
                        "by": chk["utilization_by"]})
            del log[:-100]
        try:
            write_json(fp, cj, indent=2, newline=True)
        except OSError as e:
            return h._json({"error": f"写回失败: {e}"}, 500)
        rows = [c for c in cj["checks"] if isinstance(c, dict)]
        return h._json({"ok": True, "id": "utilization", "status": "pass",
                        "value": value, "passed": sum(1 for c in rows if c.get("status") == "pass"),
                        "total": len(rows), "file": repo_rel(fp)}), 200


def _post_g2_pbr_scan(h, req):
    """/api/g2-pbr-scan：扫当前服装目录下的 PBR 散图；只报文件存在性，不冒充 GLB 槽位。"""
    adir = str(req.get("dir", "") or "").strip()
    outfit = str(req.get("outfit", "") or "").strip()
    err = _asset_dir_ok(adir)
    if err:
        return h._json({"error": f"非法资产目录名（{err}）"}, 400)
    if outfit:
        err = _path_component_ok(outfit, "outfit")
        if err:
            return h._json({"error": err}, 400)
    root = _asset_root(adir)
    if root is None:
        return h._json({"error": f"资产目录不存在: {adir}"}, 400)
    scan_root = os.path.join(root, outfit) if outfit else root
    if not os.path.isdir(scan_root):
        return h._json({"error": f"服装目录不存在: {outfit}"}, 404)
    slots = {"baseColor": [], "normal": [], "metallic": [], "roughness": []}
    exts = (".png", ".jpg", ".jpeg", ".webp", ".tga", ".exr")
    for dirpath, dirnames, filenames in os.walk(scan_root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            low = name.lower()
            if not low.endswith(exts):
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            if any(k in low for k in ("basecolor", "base_color", "albedo", "diffuse")):
                slots["baseColor"].append(rel)
            if "normal" in low:
                slots["normal"].append(rel)
            if "metallic" in low:
                slots["metallic"].append(rel)
            if "roughness" in low:
                slots["roughness"].append(rel)
    counts = {k: len(v) for k, v in slots.items()}
    return h._json({"ok": True, "root": os.path.basename(root), "outfit": outfit or None,
                    "counts": counts, "missing": [k for k, n in counts.items() if n == 0],
                    "files": {k: v[:4] for k, v in slots.items()},
                    "note": "散图存在性；GLB 内部槽位仍以贴图页 glb_texture_peek 读数为准"}), 200


def _post_analyze(h, req):
    """/api/analyze 的处理体"""
    path = str(resolve(req.get("path", "")) or "")
    if not os.path.isfile(path):
        return h._json({"error": f"文件不存在: {path}"}, 400)
    if not path.lower().endswith((".glb", ".obj", ".zip", ".fbx")):
        return h._json({"error": "analyze 只收 .glb/.obj/.zip/.fbx"}, 400)
    try:
        r = _run([PY, os.path.join(HERE, "tools", "asset", "intake_watch.py"), "--file", path], 300)
    except subprocess.TimeoutExpired:
        return h._json({"error": "intake 分析超时(>300s)被终止"}, 504)
    if r.returncode != 0:
        text = "\n".join((r.stdout + r.stderr).strip().splitlines()[-80:])
        return h._json({"error": f"intake_watch 失败(rc={r.returncode})", "report": text}, 500)
    text = "\n".join((r.stdout + r.stderr).strip().splitlines()[-80:])   # 前端只看尾部
    return h._json({"report": text or "(无输出)",
                       "report_files": sorted(glob.glob(os.path.join(REPORTS, "intake", "*.txt")), key=os.path.getmtime)[-3:]})


def _post_new_asset(h, req):
    """/api/new-asset 的处理体"""
    name = (req.get("name") or "").strip()
    series = (req.get("series") or "").strip()
    outfit = (req.get("outfit") or "").strip()
    target = (req.get("target") or "").strip()     # E7：计划块（目标精度/拓扑）
    fmt = (req.get("format") or "").strip()        # E7：导出格式（登记用）
    multi = bool(req.get("multi"))                 # E7：多服饰声明
    plan = (req.get("plan") or "").strip()         # E7：自由备注
    argv = [PY, os.path.join(HERE, "tools", "asset", "new_asset.py"), name]
    if series:
        argv += ["--series", series]
    if outfit:
        argv += ["--outfit", outfit]
    if target:
        argv += ["--target", target]
    if fmt:
        argv += ["--format", fmt]
    if multi:
        argv += ["--multi"]
    if plan:
        argv += ["--plan", plan]
    try:
        with _NEW_ASSET_LOCK:                # E7/P3：并发建同名串行化
            r = _run(argv, 60)
            if r.returncode != 0:            # 非法名/已存在 → new_asset 自己拒（sys.exit），回 400
                msg = (r.stdout + r.stderr).strip().splitlines()
                return h._json({"error": msg[0] if msg else "建资产失败"}, 400)  # msg[0]：拒绝理由在首行
            status_refresh = False
            try:
                sr = _run([PY, os.path.join(HERE, "run.py"), "status", ROOT], 120)
                status_refresh = sr.returncode == 0
                if not status_refresh:
                    _oplog("new-asset status refresh FAILED rc=%d", sr.returncode)
            except Exception as e:
                _oplog("new-asset status refresh ERROR %s", e)
            _invalidate_status_derived()
    except subprocess.TimeoutExpired:
        return h._json({"error": "建资产超时(>60s)"}, 504)
    return h._json({"ok": True, "dir": name, "status_refresh": status_refresh,
                       "log": "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])})


def _post_render_variant(h, req):
    """/api/render-variant 的处理体"""
    adir, rel = req.get("dir", ""), req.get("obj", "")
    err = _asset_dir_ok(adir)
    if err:
        return h._json({"error": f"非法资产目录名（{err}）"}, 400)
    rec = _status_asset(adir)
    if rec is None:
        return h._json({"error": "status.json 无此资产（先跑 run.py status）"}, 404)
    src = _whitelist_obj(rec, rel)
    if src is None:
        return h._json({"error": f"该件不在 {adir} 的登记件清单里（先跑 variant_scan）"}, 400)
    if src.lower().endswith(".glb"):
        return h._json({"error": "GLB 变体不走 Blender 分色渲染：直接看变体页 3D 诊断",
                           "hint": "GLB 已在「变体 → 3D / 多模同框」可交互查看"}, 400)
    if not BLENDER:
        return h._json({"error": "找不到 blender.exe",
                           "hint": _BLENDER_HINT}, 500)
    stem = re.sub(r"[^\w\-]", "_", os.path.splitext(os.path.basename(rel))[0])
    outdir = os.path.join(REPORTS, adir + "_parts")
    for old in glob.glob(os.path.join(outdir, stem + "_p_*.png")):
        try:
            os.remove(old)
        except OSError:
            pass
    cmd = blender_argv(BLENDER, str(registry.script_file(TOOL_REPO_ROOT, "part_color.py")), "--in", src, "--outdir", outdir, "--tag", stem + "_p", "--meta", factory_startup=True, exit_code="2", python_flag='--python')
    with _RENDER_LOCK:
        try:
            r = _run(cmd, 300)
        except subprocess.TimeoutExpired:
            return h._json({"error": "blender 渲图超时(>300s)被终止"}, 504)
    if r.returncode != 0:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])
        return h._json({"error": f"blender 渲图失败(rc={r.returncode})", "log": tail}, 500)
    pngs = sorted(glob.glob(os.path.join(outdir, stem + "_p_*.png")))
    if not pngs:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])
        return h._json({"error": "渲图无产物", "log": tail}, 500)
    return h._json({"ok": True, "tag": stem + "_p", "total_parts": len(pngs),
                       "pngs": [os.path.basename(x) for x in pngs]})


def _post_compare_shots(h, req):
    """/api/compare-shots 的处理体"""
    adir, rel = req.get("dir", ""), req.get("obj", "")
    err = _asset_dir_ok(adir)
    if err:
        return h._json({"error": f"非法资产目录名（{err}）"}, 400)
    rec = _status_asset(adir)
    if rec is None:
        return h._json({"error": "status.json 无此资产（先跑 run.py status）"}, 404)
    src = _whitelist_obj(rec, rel)
    if src is None:
        return h._json({"error": f"该件不在 {adir} 的登记件清单里（先跑 variant_scan）"}, 400)
    if src.lower().endswith(".glb"):
        return h._json({"error": "对照视图只接白模 OBJ（GLB 交付件请走 overlay/defect）"}, 400)
    if not BLENDER:
        return h._json({"error": "找不到 blender.exe", "hint": _BLENDER_HINT}, 500)
    stem = re.sub(r"[^\w\-]", "_", os.path.splitext(os.path.basename(rel))[0])
    outdir = os.path.join(REPORTS, "compare", adir)
    os.makedirs(outdir, exist_ok=True)
    for old in glob.glob(os.path.join(outdir, stem + "_c_*.png")):
        try:
            os.remove(old)
        except OSError:
            pass
    cmd = blender_argv(BLENDER, str(registry.script_file(TOOL_REPO_ROOT, "mesh_render.py")), "--in", src, "--outdir", outdir, "--tag", stem + "_c", "--views", "front,back,left", factory_startup=True, exit_code="2", python_flag='--python')
    with _RENDER_LOCK:
        try:
            r = _run(cmd, 300)
        except subprocess.TimeoutExpired:
            return h._json({"error": "blender 渲对照图超时(>300s)被终止"}, 504)
    if r.returncode != 0:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])
        return h._json({"error": f"blender 渲对照图失败(rc={r.returncode})", "log": tail}, 500)
    pngs = sorted(glob.glob(os.path.join(outdir, stem + "_c_*.png")))
    if not pngs:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])
        return h._json({"error": "渲对照图无产物", "log": tail}, 500)
    aroot = _asset_root(adir) or ""
    views = _compare_views(aroot, adir, str(req.get("outfit", "") or "").strip(), rel)
    return h._json({"ok": True, "stem": stem + "_c",
                       "pngs": [_reports_url("compare", adir, os.path.basename(x)) for x in pngs],
                       "views": views})


def _post_compare_grid(h, req):
    """/api/compare-grid 的处理体"""
    adir = str(req.get("dir", "") or "").strip()
    err = _asset_dir_ok(adir)
    if err:
        return h._json({"error": f"非法资产目录名（{err}）"}, 400)
    base = _asset_root(adir)
    if base is None:
        return h._json({"error": f"资产目录不存在: {adir}"}, 400)
    outfit = str(req.get("outfit", "") or "").strip()
    idx = _outfit_index(_status_asset(adir) or {})
    scoped = os.path.join(base, outfit, ".work") if outfit else base
    if not os.path.isdir(scoped):
        scoped = base
    found = []
    for dirpath, dirnames, filenames in os.walk(scoped):
        rel = os.path.relpath(dirpath, base)
        if dirpath == base:
            dirnames[:] = [d for d in dirnames if d == ".work"]
        for fn in filenames:
            if fn == "view_compare_grid.png":
                fp = os.path.join(dirpath, fn)
                st = os.stat(fp)
                rec = _stamp_outfit(idx, {
                    "url": _asset_rel_url(adir, rel),
                    "rel": os.path.relpath(fp, base).replace(os.sep, "/"),
                    "mtime": st.st_mtime, "kb": st.st_size // 1024}, "rel")
                if outfit and rec["outfit"] != outfit:
                    continue
                found.append(rec)
    found.sort(key=lambda r: -r["mtime"])     # 最新在前；旧版留作横评（前端「版本 1/2/3」切换）
    return h._json({"dir": adir, "outfit": outfit,
                       "scoped": os.path.normpath(scoped) != os.path.normpath(base),
                       "grids": found})


def _post_defect(h, req):
    """/api/defect 的处理体"""
    path = str(resolve(req.get("path", "")) or "")
    mode = req.get("mode", "deform")
    if mode not in ("deform", "anim"):
        return h._json({"error": f"mode 只支持 deform/anim，收到: {mode!r}"}, 400)
    if not os.path.isfile(path):
        return h._json({"error": f"文件不存在: {path}"}, 400)
    if not path.lower().endswith(".glb"):
        return h._json({"error": "defect 导出只收 .glb（形变模式）; .obj/.blend 用结构模式, 命令行跑"}, 400)
    if not BLENDER:
        return h._json({"error": "找不到 blender.exe (设 RIGCHECK_BLENDER 环境变量)"}, 500)
    stem = re.sub(r"[^\w\-]", "_", os.path.splitext(os.path.basename(path))[0])
    if mode == "anim":
        out = defect_out_path(path, "animdefect", stem)
        cmd = blender_argv(BLENDER, str(registry.script_file(TOOL_REPO_ROOT, "anim_defect_export.py")), "--glb", path, "--out", out, exit_code="2", python_flag='--python')
        for k in ("step", "top_frames", "top_edges"):
            if k in req:
                cmd += ["--" + k.replace("_", "-"), str(req[k])]
        _clear_stale_out(out)      # 旧读数冒充成功防线（155）：blender 崩了旧文件也判成功
        with _DEFECT_LOCK:
            try:
                r = _run(cmd, 1800)
            except subprocess.TimeoutExpired:
                return h._json({"error": "blender 超时(>1800s)被终止"}, 504)
        if r.returncode != 0:
            tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-12:])
            return h._json({"ok": False, "error": f"blender 动作导出失败(rc={r.returncode})",
                               "asset": _asset_of(path), "log": tail}, 500)
        ok = False
        try:
            _load_json_checked(out)
            ok = True
        except Exception:
            pass
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-12:])
        return h._json({"ok": ok, "out": reports_url(out),
                           "asset": _asset_of(path),
                           "log": tail})
    out = defect_out_path(path, "defect", stem)
    probe = req.get("probe")
    probe_how = "显式指定" if probe else None
    if not probe:
        probe, probe_how = _probe_match(path, stem)
    sys.stderr.write("[serve] probe: %s（%s）\n" % (
        os.path.basename(probe) if probe else "无", probe_how))
    cmd = blender_argv(BLENDER, os.path.join(HERE, "defect", "defect_export.py"), "--glb", path, "--out", out, exit_code="2", python_flag='--python')
    if probe:
        cmd += ["--probe", probe]
    _clear_stale_out(out)      # 旧读数冒充成功防线（155）：同上
    with _DEFECT_LOCK:
        try:
            r = _run(cmd, 600)
        except subprocess.TimeoutExpired:
            return h._json({"error": "blender 超时(>600s)被终止"}, 504)
    if r.returncode != 0:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-12:])
        return h._json({"ok": False, "error": f"blender defect 导出失败(rc={r.returncode})",
                           "asset": _asset_of(path), "probe": os.path.basename(probe) if probe else None,
                           "log": tail}, 500)
    got = None
    try:
        got = _load_json_checked(out)
    except Exception:
        pass
    tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-12:])
    return h._json({"ok": got is not None, "out": reports_url(out),
                       "asset": _asset_of(path),
                       "probe": os.path.basename(probe) if probe else None,
                       "probe_how": probe_how,
                       "poses": len((got or {}).get("poses") or []),
                       "poses_selected": (got or {}).get("poses_selected"),
                       "skips": (got or {}).get("skips"),
                       "gate_mm": (got or {}).get("gate_mm"),
                       "log": tail})


class _PostSink:
    """把现有 `_post_*` 处理体包成线程可执行 callable（仅依赖 h._json）。"""

    def __init__(self):
        self.code = 200
        self.payload = None

    def _json(self, obj, code=200):
        self.code = int(code or 200)
        self.payload = obj
        return obj


def _capture_post(fn, req):
    sink = _PostSink()
    fn(sink, dict(req or {}))
    return sink.code, sink.payload


def _job_analyze(payload):
    return _capture_post(_post_analyze, payload)


def _job_render_variant(payload):
    return _capture_post(_post_render_variant, payload)


def _job_compare_shots(payload):
    return _capture_post(_post_compare_shots, payload)


def _job_defect(payload):
    return _capture_post(_post_defect, payload)


def _job_animdefect(payload):
    req = dict(payload or {})
    req["mode"] = "anim"
    return _capture_post(_post_defect, req)


_JOB_SPECS = {
    "analyze": (_job_analyze, "进门快速分析"),
    "defect": (_job_defect, "形变 defect 导出"),
    "animdefect": (_job_animdefect, "动作逐帧 defect 导出"),
    "render-variant": (_job_render_variant, "白模分色渲图"),
    "compare-shots": (_job_compare_shots, "单版实渲对照"),
}


def _post_jobs(h, req):
    """/api/jobs：把 Blender 长任务从同步 HTTP 拆成「提交—轮询」。"""
    kind = str(req.get("kind", "") or "").strip()
    spec = _JOB_SPECS.get(kind)
    if spec is None:
        return h._json({
            "error": f"未知作业类型: {kind!r}",
            "kinds": sorted(_JOB_SPECS),
        }, 400)
    payload = req.get("payload")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        return h._json({"error": "payload 必须是对象"}, 400)
    fn, label = spec
    job = _JOBS.submit(kind, fn, payload, label=label)
    return h._json({"ok": True, "job": job}, 202)


def _resolve_any(raw):
    """站内 URL 路径（/_rigcheck/...）或仓库相对路径 → 真实文件；找不到返回空。"""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if raw.startswith("/"):
        raw = raw[1:]
    prefix = LOGICAL_TOOL_PREFIX + "/"
    variants = ((raw, raw[len(prefix):]) if raw.startswith(prefix)
                else (raw, os.path.join(LOGICAL_TOOL_PREFIX, raw)))
    for base in (HERE, ROOT, os.getcwd()):
        for c in variants:
            q = os.path.normpath(os.path.join(base, c))
            if os.path.isfile(q):
                return q
    return ""


def _exact_uv_faces(source, target, selected):
    """Require a bijection of unique oriented world triangles, ignoring UV seams."""
    import math

    def keys(mesh):
        points, faces = mesh
        if not all(math.isfinite(x) for pt in points for x in pt):
            return
        for face in faces:
            if len(face) != 3 or any(i < 0 or i >= len(points) for i in face):
                return
            a, b, c = (points[i] for i in face)
            if a == b or b == c or c == a:
                return
            yield min((a, b, c), (b, c, a), (c, a, b))

    n = len(source[1])
    if not n or len(target[1]) != n:
        return None
    lookup = {key: i for i, key in enumerate(keys(target))}
    if len(lookup) != n:
        return None
    wanted = set(selected)
    mapping = {}
    for i, key in enumerate(keys(source)):
        j = lookup.pop(key, None)
        if j is None:
            return None
        if i in wanted:
            mapping[i] = j
    return mapping if not lookup and mapping.keys() == wanted else None


def _uv_correspondence(g, stem):
    """Optional display hint only. Never transfer the source gate verdict."""
    from core.part_peek import load_mesh

    def read(path):
        _, xyz, polygons = load_mesh(str(path))
        triangles = [(f[0] - 1, f[k] - 1, f[k + 1] - 1)
                     for f in polygons for k in range(1, len(f) - 1)]
        return list(zip(*xyz)), triangles

    if not re.fullmatch(r"[\w.\-]+", stem):
        return None
    try:
        rec = _status_asset(g["dir"])
        src = _whitelist_obj(rec, g["obj"]) if rec is not None else None
        dst, _ = _uv_glb_for(g["dir"], stem)
        if not src or not dst or _src_sha(src) != g["src_sha"]:
            return None
        sha = _src_sha(dst)
        if not sha or sha == g["src_sha"]:
            return None
        source, target = read(src), read(dst)
        if len(source[1]) != g["face_count"]:
            return None
        mapping = _exact_uv_faces(source, target, g["faces"])
        if mapping and _src_sha(src) == g["src_sha"] and _src_sha(dst) == sha:
            return dict(target_sha=sha, mapping=mapping)
    except (OSError, ValueError, TypeError, IndexError, KeyError, OverflowError):
        return None
    return None


def _g1_evidence_payload(adir, rel, *, evidence_id=None):
    """G1 SELF_INTERSECT evidence → 当前登记源件的面定位；UNKNOWN/REJECT 都不得当 SAFE。"""
    adir = str(adir or "").strip()
    rel = str(rel or "").replace("\\", "/").strip()
    base = {
        "dir": adir,
        "obj": rel,
        "source": "asset.json.checks.g1gate",
        "source_label": "g1gate evidence",
        "code": "SELF_INTERSECT",
    }

    def unknown(reason, **extra):
        return {**base, "ok": False, "verdict": "UNKNOWN", "face_mapping_safe": None,
                "reason": reason, "evidence": [], "faces": [], **extra}, 200

    def reject(reason, **extra):
        return {**base, "ok": False, "verdict": "REJECT", "face_mapping_safe": False,
                "reason": reason, "evidence": [], "faces": [], **extra}, 200

    if not adir or not rel:
        return unknown("缺 dir 或 obj，未定位 G1 证据")
    err = _asset_dir_ok(adir)
    if err:
        return {**base, "ok": False, "error": f"非法资产目录名（{err}）"}, 400
    rec = _status_asset(adir)
    if rec is None:
        return unknown("status.json 无此资产（先跑 run.py status）")
    if evidence_id is not None and not re.fullmatch(r"[a-f0-9]{64}", evidence_id):
        return reject("跨端证据引用无效；请回 Workbench 查看原报告")
    src = _whitelist_obj(rec, rel, strict=True) if evidence_id is not None else _whitelist_obj(rec, rel)
    if not src:
        return {**base, "ok": False, "error": f"该件不在 {adir} 的登记件清单里（先跑 variant_scan）"}, 400

    cur_sha = _src_sha(src)
    if not cur_sha:
        return unknown("当前源件 SHA 读取失败", obj=rel)
    try:
        ledger = _load_json_checked(_ledger_file(adir))
    except Exception as e:                      # noqa: BLE001 - 缺账=不可验证，不猜
        return unknown(f"asset.json 不可用：{type(e).__name__}: {e}", src_sha=cur_sha)
    g1 = ((ledger.get("checks") or {}).get("g1gate")
          if isinstance(ledger, dict) else None)
    if not isinstance(g1, dict):
        return unknown("asset.json 无 checks.g1gate", src_sha=cur_sha)

    gate_sha = str(g1.get("src_sha256") or "").strip().lower()
    extra = {
        "src_sha": cur_sha,
        "gate_src_sha": gate_sha or None,
        "gate_verdict": g1.get("verdict"),
        "tool_rev": g1.get("tool_rev"),
        "source_file": g1.get("src_file"),
    }
    if not gate_sha:
        return unknown("checks.g1gate 缺 src_sha256，无法核对源件", **extra)
    if cur_sha.lower() != gate_sha:
        return reject(
            f"源件 SHA 不一致：当前 {cur_sha}，G1 记录 {gate_sha}；禁止按旧面号高亮",
            **extra,
        )

    cur_ext = os.path.splitext(src)[1].lower()
    gate_ext = os.path.splitext(str(g1.get("src_file") or ""))[1].lower()
    extra["src_ext"] = cur_ext
    extra["gate_ext"] = gate_ext or None
    if gate_ext not in (".obj", ".glb"):
        return unknown("checks.g1gate 的 src_file 缺 OBJ/GLB 扩展名，无法确认解析口径", **extra)
    if cur_ext != gate_ext:
        return reject(
            f"源件格式不一致：当前 {cur_ext or '?'}，G1 记录 {gate_ext}；禁止跨解析器套面号",
            **extra,
        )

    readouts = g1.get("readouts") if isinstance(g1.get("readouts"), dict) else {}
    face_key = "tri" if gate_ext == ".glb" else "tri_equiv"
    face_count = readouts.get(face_key)
    if isinstance(face_count, bool) or not isinstance(face_count, int) or face_count < 1:
        return unknown(
            f"checks.g1gate.readouts.{face_key} 缺失或非正整数，无法核对三角化面数",
            **extra,
        )
    extra["face_count"] = face_count

    rows = [c for c in (g1.get("checks") or [])
            if isinstance(c, dict) and c.get("code") == "SELF_INTERSECT"]
    if not rows:
        return unknown("checks.g1gate 未保存非 PASS 的 SELF_INTERSECT 行", **extra)
    if len(rows) != 1:
        return unknown("重复 SELF_INTERSECT 记录，无法确认定位来源", **extra)
    row = rows[0]
    extra.update(level=row.get("level"), checked=row.get("exec"),
                 msg=row.get("detail") or row.get("msg") or "", action=row.get("action") or "")
    if row.get("exec") != "OK":
        return unknown("SELF_INTERSECT 未确认执行，报告可读但不可定位", **extra)
    from core.mesh_io import MESH_SNAPSHOT_VERSION
    order = row.get("face_order")
    if (not isinstance(order, dict) or order.get("source_snapshot") != MESH_SNAPSHOT_VERSION
            or order.get("encoding") != "u32le-v1" or any(
        not isinstance(order.get(k), str) or not re.fullmatch(r"[a-f0-9]{64}", order[k])
        for k in ("source_sha256", "indices_sha256")
    )):
        return unknown("历史报告缺同源面序证明，报告可读；需针对同一源件重新检测", **extra)
    if order["source_sha256"][:16] != gate_sha or _source_sha256(src) != order["source_sha256"]:
        return reject("完整源件 SHA 不一致，禁止按面号高亮", **extra)
    raw_evidence = row.get("evidence")
    if not isinstance(raw_evidence, list) or not raw_evidence:
        return unknown("SELF_INTERSECT 未携带 face_a/face_b 证据", **extra)

    if evidence_id is not None:
        from core.gate_codes import g1_finding_ref
        scope = {"asset": adir, "model": rel}
        ref = g1_finding_ref(scope, gate_sha, g1.get("tool_rev"), g1.get("verdict"), rows)
        if g1.get("source_ref") != scope or not ref or ref["id"] != evidence_id:
            return reject("本机这版 G1 证据与 Workbench 记录不同；请查看原报告", **extra)

    evidence, faces = [], set()

    def valid_face(v):
        return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < face_count

    for i, item in enumerate(raw_evidence):
        if not isinstance(item, dict):
            return reject(f"evidence[{i}] 不是对象；整组证据拒绝使用", **extra)
        a, b = item.get("face_a"), item.get("face_b")
        if not valid_face(a):
            return reject(
                f"evidence[{i}].face_a={a!r} 不在 0..{face_count - 1}，拒绝按面号高亮",
                **extra,
            )
        if b is not None and not valid_face(b):
            return reject(
                f"evidence[{i}].face_b={b!r} 不在 0..{face_count - 1}，拒绝按面号高亮",
                **extra,
            )
        evidence.append(dict(item))
        faces.add(a)
        if b is not None:
            faces.add(b)

    return {
        **base,
        "ok": True,
        "verdict": "SAFE",
        "face_mapping_safe": True,
        "reason": "报告已执行且源件已核对；仍须核对当前舞台三角序",
        **extra,
        "face_order": {k: order[k] for k in ("encoding", "source_sha256", "indices_sha256")},
        **({"evidence_ref_id": evidence_id} if evidence_id else {}),
        "evidence": evidence,
        "faces": sorted(faces),
    }, 200


_VCORR_CACHE = {}
_GW_CACHE = {}
_VCORR_LOCK = threading.Lock()

_POST_ROUTES = {
    "/api/ref-art": _post_ref_art,
    "/api/jobs": _post_jobs,
    "/api/verdict": _post_verdict,
    "/api/g2-utilization": _post_g2_utilization,
    "/api/g2-pbr-scan": _post_g2_pbr_scan,
    "/api/analyze": _post_analyze,
    "/api/new-asset": _post_new_asset,
    "/api/render-variant": _post_render_variant,
    "/api/compare-shots": _post_compare_shots,
    "/api/compare-grid": _post_compare_grid,
    "/api/defect": _post_defect,
}

_JOB_ROUTE_RE = re.compile(r"/api/jobs/([A-Za-z0-9_\-]+)")
_GET_ROUTES = {
    '/': '_get_root',
    '/api/datasources': '_get_datasources',
    '/api/jobs': '_get_jobs',
    '/api/pathwarn': '_get_pathwarn',
    '/api/tools': '_get_tools',
    '/api/gate_where': '_get_gate_where',
    '/api/g1-evidence': '_get_g1_evidence',
    '/api/vcorr': '_get_vcorr',
    '/api/status': '_get_status',
    '/api/refimgs': '_get_refimgs',
    '/api/critique': '_get_critique',
    '/api/partmap': '_get_partmap',
    '/api/obj-three': '_get_obj_three',
    '/api/obj-preview': '_get_obj_preview',
    '/api/area3d': '_get_area3d',
    '/api/uv': '_get_uv',
    '/api/uvmesh': '_get_uvmesh',
    '/api/thumb': '_get_thumb',
    '/api/texture': '_get_texture',
    '/api/auxjson': '_get_auxjson',
    '/api/intake': '_get_intake',
}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def translate_path(self, path):
        """静态件**资产相对 URL** 的解析。"""
        rel = unquote(urlparse(path).path).lstrip("/")
        segs = [s for s in rel.split("/") if s]
        if any(s in (".", "..") for s in segs):
            return os.path.join(self.directory, _TRAVERSAL_DENIED)
        # 逻辑工具根 `/_rigcheck/...` 必须指向**当前运行的工具仓**，不能落到主仓里
        # 可能过期的 `_rigcheck` 克隆；`/_rigcheck/reports/...` 则指向外置报告根。
        if segs and segs[0] == LOGICAL_TOOL_PREFIX:
            if len(segs) >= 2 and segs[1] == "reports":
                base, rest = REPORTS, segs[2:]
            else:
                base, rest = HERE, segs[1:]
            base_abs = os.path.abspath(base)
            cand = os.path.abspath(os.path.normpath(os.path.join(base_abs, *rest)))
            return cand if _is_inside(cand, base_abs) else os.path.join(self.directory, _TRAVERSAL_DENIED)
        p = super().translate_path(path)
        if os.path.exists(p):
            return p                     # 主仓根下有（含 /rigcheck-assets/… 这种物理路径 URL）
        if len(segs) < 2:
            return p
        root = _asset_root(segs[0])
        if root is None:
            return p
        cand = os.path.abspath(os.path.normpath(os.path.join(root, *segs[1:])))
        return cand if _is_inside(cand, root) else p

    def log_message(self, fmt, *args):
        first = args[0] if args else ""
        is_api = isinstance(first, str) and "/api/" in first
        code = args[1] if len(args) > 1 else ""
        try:
            code_n = int(str(code).split()[0])
        except (ValueError, IndexError):
            code_n = 0
        if is_api or code_n >= 400:
            try:
                sys.stderr.write("[serve] %s\n" % (fmt % args))
            except Exception:
                pass

    def end_headers(self):
        path = getattr(self, "last_path", "")
        if path.endswith((".js", ".html", ".css")):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, code=200):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        if code >= 400:
            err = obj.get("error") if isinstance(obj, dict) else obj
            _oplog("%s %s → %s %s", self.command, self.path, code,
                   str(err)[:200] if err else "")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.last_path = urlparse(self.path).path
        p = self.last_path
        name = _GET_ROUTES.get(p)
        if name is not None:
            return getattr(self, name)()
        m_job = _JOB_ROUTE_RE.fullmatch(p)
        if m_job:
            return self._get_job(m_job.group(1))
        return super().do_GET()

    def _get_root(self):
        qs = urlparse(self.path).query
        loc = _tool_url("defect_viewer", "index.html") + (("?" + qs) if qs else "")
        self.send_response(302)
        self.send_header("Location", loc)
        self.end_headers()
        return

    def _get_datasources(self):
        out = []
        pats = _DS_PATTERNS
        seen = set()
        outfit_idx = {}   # asset → 归属索引；几十份读数共查一次 status.json
        for pat in pats:
            for fp in sorted(glob.glob(os.path.join(REPORTS, pat)),
                             key=os.path.getmtime, reverse=True):
                b = os.path.basename(fp)
                rel = os.path.relpath(fp, REPORTS).replace(os.sep, "/")
                if rel in seen:          # 同一份文件被两条 pattern 命中（平铺 + 子目录）
                    continue
                seen.add(rel)
                raw = defect_meta(fp)
                src = raw.get("src") or ""
                meta = {k: v for k, v in raw.items() if k != "src"}
                asset = _asset_of(src) or (rel.split("/")[1] if rel.startswith("defect/") else None)
                if asset not in outfit_idx:
                    outfit_idx[asset] = _outfit_index(_status_asset(asset) or {})
                entry = {"file": _reports_url(rel), "rel": rel, "kind": _kind(b),
                         "name": b, "mtime": os.path.getmtime(fp),
                         "kb": os.path.getsize(fp) // 1024,
                         "asset": asset,
                         "src_name": os.path.basename(src) or None,
                         "probe_name": os.path.basename(meta.get("probe_ref") or "") or None,
                         **meta}
                out.append(_stamp_outfit(outfit_idx[asset], entry,
                                         "name", "src_name", str(meta.get("source") or "")))
        nested = {x["name"] for x in out if x["rel"].startswith("defect/")}
        out = [x for x in out if x["rel"].startswith("defect/") or x["name"] not in nested]
        out.extend(_fixture_entries())      # 契约夹具（env 未设时为空）
        out.sort(key=lambda x: -x["mtime"])
        return self._json(out)

    def _get_jobs(self):
        qs = parse_qs(urlparse(self.path).query)
        limit = qs.get("limit", ["30"])[0]
        active = qs.get("active", ["0"])[0].lower() in ("1", "true", "yes")
        try:
            limit = max(1, min(int(limit), 100))
        except ValueError:
            limit = 30
        return self._json({"jobs": _JOBS.list(limit=limit, active_only=active)})

    def _get_pathwarn(self):
        try:
            st = _load_json_checked(os.path.join(REPORTS, "status.json"))
        except Exception as e:
            return self._json({"count": 0, "warnings": [], "error": "status.json 不可用: %s" % e}, 500)
        sd = [os.path.basename(x) for x in glob.glob(os.path.join(REPORTS, "shots_*"))]
        return self._json(pathwarn.collect(st, REPORTS, _asset_bases(), sd))

    def _get_tools(self):
        body = json.dumps(tools_index_data(), ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        return

    def _get_gate_where(self):
        qs = parse_qs(urlparse(self.path).query)
        raw = (qs.get("path") or [""])[0]
        gp = _resolve_any(raw)
        if not gp or not os.path.isfile(gp):
            return self._json({"ok": False, "where": {}, "reason": "GLB 不存在"}, 200)
        try:
            st = os.stat(gp)
            with _VCORR_LOCK:
                hit = _GW_CACHE.get((gp, st.st_mtime_ns, st.st_size))
            if hit is None:
                import tools.glb.glb_gate as gg
                rep = gg.gate(gp)
                where = {}
                for f in rep.get("findings") or []:
                    if f.get("where") and f.get("code") not in where:
                        where[f["code"]] = f["where"]
                hit = {"ok": True, "verdict": rep.get("verdict"), "where": where}
                with _VCORR_LOCK:
                    if len(_GW_CACHE) > 128: _GW_CACHE.clear()
                    _GW_CACHE[(gp, st.st_mtime_ns, st.st_size)] = hit
            return self._json(hit, 200)
        except Exception as e:              # noqa: BLE001 - 算不出来=空，不瞎给索引
            return self._json({"ok": False, "where": {}, "reason": f"{type(e).__name__}: {e}"}, 200)

    def _get_g1_evidence(self):
        qs = parse_qs(urlparse(self.path).query, keep_blank_values=True)
        refs = qs.get("g1ref")
        payload, code = _g1_evidence_payload(
            (qs.get("dir") or [""])[0],
            (qs.get("obj") or [""])[0],
            evidence_id=refs[0] if refs and len(refs) == 1 else "" if refs else None,
        )
        if refs is None and payload.get("face_mapping_safe") is True and qs.get("uv_stem"):
            payload["uv_match"] = _uv_correspondence(payload, qs["uv_stem"][0])
        return self._json(payload, code)

    def _get_vcorr(self):
        qs = parse_qs(urlparse(self.path).query)
        gp = _resolve_any((qs.get("path") or [""])[0])
        dp = _resolve_any((qs.get("data") or [""])[0])
        if not gp or not dp or not os.path.isfile(gp) or not os.path.isfile(dp):
            return self._json({"verdict": "UNKNOWN", "vertex_mapping_safe": None,
                               "face_mapping_safe": None,
                               "reason": "缺 GLB 或读数文件，未对拍"}, 200)
        try:
            import tools.viewer.viewer_vertex_correspondence as vc
            ck = (gp, os.stat(gp).st_mtime_ns, os.stat(gp).st_size,
                  dp, os.stat(dp).st_mtime_ns, os.stat(dp).st_size)
            with _VCORR_LOCK:
                hit = _VCORR_CACHE.get(ck)
            if hit is None:
                hit = vc.compare_defect(gp, dp)
                with _VCORR_LOCK:
                    if len(_VCORR_CACHE) > 64: _VCORR_CACHE.clear()
                    _VCORR_CACHE[ck] = hit
            return self._json(hit, 200)
        except Exception as e:              # noqa: BLE001 - 算不了=UNKNOWN，不冒充 SAFE
            return self._json({"verdict": "UNKNOWN", "vertex_mapping_safe": None,
                               "face_mapping_safe": None,
                               "reason": f"{type(e).__name__}: {e}"}, 200)

    def _get_status(self):
        qs = urlparse(self.path).query
        force = "force=1" in qs
        sp = os.path.join(REPORTS, "status.json")
        has_status = os.path.isfile(sp)
        d_stale = False
        refreshing = False
        refresh_error = ""

        # 有旧 status.json 时先回旧读数、后台刷新；首次没有 status.json 也先回
        # 「生成中」轻响应，由后台唯一刷新线程补文件，避免首屏同步等 120s。
        # force 遇到后台持锁时同样立即回旧读数 + status_refreshing。
        boot = False
        if not has_status:
            started = _start_status_refresh()
            running, failure = _status_refresh_state()
            if not (started or running):
                return self._json({"error": f"status 首次生成失败: {failure or '后台刷新未启动'}"}, 503)
            d = {"generated": "（首次生成中）", "assets": []}
            boot = True
        elif force and has_status:
            # force 也不再同步跑 run.py status：锁空闲时启动唯一后台线程，
            # 本次立即回旧 payload + status_refreshing，前端沿用轮询。
            started = _start_status_refresh(force=True)
            running, failure = _status_refresh_state()
            refreshing = started or running
            d_stale = not _status_is_fresh(sp)
            if not refreshing:
                refresh_error = failure or "force 刷新未启动"
                d_stale = True
        elif not _status_is_fresh(sp):
            refreshing = _start_status_refresh()
            running, failure = _status_refresh_state()
            refreshing = refreshing or running
            if not refreshing:
                refresh_error = failure or "后台刷新尚未启动"
                d_stale = True
        if not boot:
            try:
                d = _load_json_checked(sp)
            except Exception as e:
                return self._json({"error": f"status.json 不可用: {e}"}, 500)
        if boot:
            d["status_boot"] = True
            d["status_refreshing"] = True
        if d_stale:
            d["status_stale"] = True
        if refreshing:
            d["status_refreshing"] = True
        if refresh_error:
            d["status_refresh_error"] = refresh_error
        d["shots_dirs"] = [os.path.basename(x) for x in glob.glob(os.path.join(REPORTS, "shots_*"))]
        d["md_dangling"] = d.get("md_dangling") or []
        d["viewer"] = {"sha": VIEWER_SHA, "started": VIEWER_STARTED,
                       "port": self.server.server_address[1], "three": THREE_REV}
        d["env"] = {"blender": BLENDER or None}
        d["dirs_error"] = _DIRS_ERR or None
        _sd = d.get("shots_dirs") or []
        _vp = pathwarn.visual_proof_index(REPORTS)      # 整表扫一次，别每件 glob（12 件 × 0.13s）
        for a in d.get("assets", []):
            ap = _ledger_file(a.get("dir", ""))
            try:
                aj = _load_json_checked(ap)
            except Exception:
                aj = {}
            a["art"], a["art_reg"] = _art_for(a.get("dir", ""), aj)
            _tw = pathwarn.resolve_thumb(a.get("dir", ""), a.get("asset_id", ""), _sd, REPORTS, _vp)
            a["thumb"] = _tw["url"]
            a["thumb_warn"] = _tw["warn"]
            a["path_warn"] = pathwarn.count_for_asset(a, _asset_bases(), _sd, REPORTS, _vp)
        return self._json(d)

    def _get_refimgs(self):
        qs = parse_qs(urlparse(self.path).query)
        _adir = qs.get("dir", [""])[0]
        _err = _asset_dir_ok(_adir)
        if _err:
            return self._json({"error": f"非法资产目录名（{_err}）"}, 400)
        return self._json(_refimgs(_adir) or {})

    def _get_critique(self):
        from infrastructure.reports import critique_log
        qs = parse_qs(urlparse(self.path).query)
        view = (qs.get("view", ["index"])[0] or "index")
        fid = qs.get("id", [None])[0]
        return self._json(critique_log.api_view(ROOT, view=view, fid=fid))

    def _get_partmap(self):
        qs = parse_qs(urlparse(self.path).query)
        return self._json(_partmap(qs.get("dir", [""])[0]))

    def _get_obj_preview(self):
        qs = parse_qs(urlparse(self.path).query)
        adir, rel = qs.get("dir", [""])[0], qs.get("obj", [""])[0]
        err = _asset_dir_ok(adir)
        if err:
            return self._json({"error": f"非法资产目录名（{err}）"}, 400)
        rec = _status_asset(adir)
        if rec is None:
            return self._json({"error": "status.json 无此资产（先跑 run.py status）"}, 404)
        match = _registered_model(rec, rel, strict=qs.get("exact") == ["1"])
        if match is None:
            return self._json({"error": f"该件不在 {adir} 的登记件清单里（先跑 variant_scan）"}, 400)
        src, _md, _name, canonical = match
        if os.path.splitext(src)[1].lower() != ".obj":
            return self._json({"error": "速写预览仅支持 OBJ"}, 415)
        try:
            body = _obj_preview_png(adir, canonical, src)
        except Exception as e:
            return self._json({"error": f"OBJ 预览生成失败: {type(e).__name__}: {e}"}, 500)
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        return

    def _get_obj_three(self):
        qs = parse_qs(urlparse(self.path).query)
        adir, rel = qs.get("dir", [""])[0], qs.get("obj", [""])[0]
        err = _asset_dir_ok(adir)
        if err:
            return self._json({"error": f"非法资产目录名（{err}）"}, 400)
        rec = _status_asset(adir)
        if rec is None:
            return self._json({"error": "status.json 无此资产（先跑 run.py status）"}, 404)
        match = _registered_model(rec, rel, strict=qs.get("exact") == ["1"])
        if match is None:
            return self._json({"error": f"该件不在 {adir} 的登记件清单里（先跑 variant_scan）"}, 400)
        src, md, name, canonical = match
        out = _viewer_three_cache(adir, canonical)
        pj = _parts_json_for(rec, md, name)
        from core.mesh_io import MESH_SNAPSHOT_VERSION, mesh_source_snapshot
        try:
            parts_bytes, parts_digest = _stage_parts_snapshot(pj)
            hit = _read_stage_hit(out, src, parts_digest, MESH_SNAPSHOT_VERSION)
            if hit is not None:
                return self._json(hit)

            def build_stage():
                again = _read_stage_hit(out, src, parts_digest, MESH_SNAPSHOT_VERSION)
                if again is not None:
                    return again, 200
                from tools.part.obj_three import build
                override = None
                if parts_bytes is not None:
                    parts_report = json.loads(parts_bytes)
                    if not isinstance(parts_report, dict):
                        raise ValueError("parts report must be a JSON object")
                    override = parts_report.get("parts")
                with mesh_source_snapshot(src) as snapshot:
                    built_sha256 = sha256_file(snapshot)
                    extra = {}
                    try:
                        heavy = int(os.environ.get("RIGCHECK_STAGE_MAX_VERTS", "") or 0)
                    except ValueError:
                        heavy = 0
                    if heavy > 0:
                        extra["max_verts"] = heavy
                    r = build(snapshot, parts_override=override, source_label=src, **extra)
                    if "error" in r:
                        return {"error": str(r["error"]).replace(str(snapshot), rel)}, 500
                r["stage_source_sha256"] = built_sha256
                r["stage_source_snapshot"] = MESH_SNAPSHOT_VERSION
                r["stage_parts_sha256"] = parts_digest
                os.makedirs(os.path.dirname(out), exist_ok=True)
                write_json(out, r)   # 原子替换，防半截文件（同 status 写入惯例）
                return r, 200

            source_key = _source_sha256(src)
            if source_key is None:
                payload, code = build_stage()
            else:
                key = (out, parts_digest, source_key, MESH_SNAPSHOT_VERSION)
                payload, code = _stage_inflight_call(key, build_stage)
            return self._json(payload, code)
        except Exception as e:
            return self._json({"error": f"obj_three 生成失败: {type(e).__name__}"}, 500)

    def _get_area3d(self):
        # 12-04 P1：面积预算 three 视图（顶点→壳 + 权威壳色）
        qs = parse_qs(urlparse(self.path).query)
        adir, rel = qs.get("dir", [""])[0], qs.get("obj", [""])[0]
        err = _asset_dir_ok(adir)
        if err:
            return self._json({"error": f"非法资产目录名（{err}）"}, 400)
        rec = _status_asset(adir)
        if rec is None:
            return self._json({"error": "status.json 无此资产（先跑 run.py status）"}, 404)
        src = _whitelist_obj(rec, rel)
        if src is None:
            return self._json({"error": f"该件不在 {adir} 的登记件清单里（先跑 variant_scan）"}, 400)
        base = os.path.basename(src)
        cands = []
        for jp in glob.glob(os.path.join(REPORTS, "uv", adir, "**", "*.json"), recursive=True):
            try:
                d = _load_json_checked(jp)
                if d.get("tool") == "uv_area_budget.py" and os.path.basename(str(d.get("file") or "")) == base:
                    cands.append((os.path.getmtime(jp), jp))
            except (OSError, ValueError):
                continue
        if not cands:
            return self._json({"error": f"{base} 无 uv_area_budget 读数（先跑 uv_area_budget.py --json）"}, 404)
        try:
            from tools.uv.uv_area_budget import area3d_build
            r = area3d_build(src, max(cands)[1])
            if "error" in r:
                return self._json(r, 500)
            return self._json(r)
        except Exception as e:
            return self._json({"error": f"area3d 生成失败: {e}"}, 500)

    def _get_uv(self):
        qs = parse_qs(urlparse(self.path).query)
        return self._json(_uvreports(qs.get("dir", [""])[0]))

    def _get_uvmesh(self):
        qs = parse_qs(urlparse(self.path).query)
        adir, stem = qs.get("dir", [""])[0], qs.get("stem", [""])[0]
        err = _asset_dir_ok(adir)
        if err:
            return self._json({"error": f"非法资产目录名（{err}）"}, 400)
        if not re.fullmatch(r"[\w\u4e00-\u9fff.\-]+", stem or ""):
            return self._json({"error": "非法 stem"}, 400)
        compact = qs.get("compact", ["0"])[0].lower() in ("1", "true", "yes")
        return self._json(_uv_mesh_body(adir, stem, compact=compact))

    def _get_thumb(self):
        qs = parse_qs(urlparse(self.path).query)
        adir, rel = qs.get("dir", [""])[0], qs.get("rel", [""])[0]
        err = _asset_dir_ok(adir)
        if err:
            return self._json({"error": f"非法资产目录名（{err}）"}, 400)
        try:
            width = max(96, min(int(qs.get("w", ["480"])[0]), 960))
        except ValueError:
            width = 480
        norm = os.path.normpath(rel).replace(os.sep, "/")
        if not rel or norm.startswith("../") or norm == ".." or os.path.isabs(norm):
            return self._json({"error": "非法图片相对路径"}, 400)
        if norm.startswith(adir + "/"):
            norm = norm[len(adir) + 1:]
        root, fp = _asset_root(adir), _asset_file(adir, norm)
        if not root or not fp or not _is_inside(os.path.abspath(fp), root):
            return self._json({"error": "图片不在该资产目录内"}, 404)
        if os.path.splitext(fp)[1].lower() not in _VIEW_EXTS:
            return self._json({"error": "只支持 png/jpg/jpeg/webp 参考图"}, 415)
        body = _thumb_bytes(fp, width)
        if body is None:
            return self._json({"error": "缩略图生成失败（Pillow/图片解码）"}, 500)
        self.send_response(200)
        self.send_header("Content-Type", "image/webp")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        return

    def _get_texture(self):
        # 210：贴图审核页读数（PBR 槽位/外链/尺寸），=_uvreports 同构
        qs = parse_qs(urlparse(self.path).query)
        return self._json(_texreports(qs.get("dir", [""])[0]))

    def _get_auxjson(self):
        qs = parse_qs(urlparse(self.path).query)
        return self._json(_asset_aux_json(qs.get("dir", [""])[0], qs.get("name", [""])[0]))

    def _get_intake(self):
        return self._json(_intake_rows(os.path.join(REPORTS, "intake")))

    def _get_job(self, job_id):
        job = _JOBS.get(job_id, detail=True)
        if job is None:
            return self._json({"error": "作业不存在或已被清理"}, 404)
        return self._json(job)

    def do_POST(self):
        try:
            self._do_POST_inner()
        except (BrokenPipeError, ConnectionResetError):
            raise                       # 客户端先断开，不是服务端 bug
        except Exception as e:
            _oplog("500 %s %s: %r", self.command, self.path, e)
            try:
                self._json({"error": f"内部错误: {e!r}"}, 500)
            except Exception:
                pass

    def _do_POST_inner(self):
        n = int(self.headers.get("Content-Length", 0))
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._json({"error": "bad json"}, 400)
        p = urlparse(self.path).path

        fn = _POST_ROUTES.get(p)
        if fn is None:
            _oplog("404 POST %s — 前端调了不存在的端点", self.path)
            return self._json({"error": "unknown endpoint"}, 404)
        return fn(self, req)

def _port_busy(port):
    """端口是否已被本机另一个进程听着"""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0

class _ViewerHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128
    # R46-F15：关 TIME_WAIT 端口复用。`_port_busy` 预检与 bind 之间有 TOCTOU，
    # 旧连接残留 TIME_WAIT 时若 allow_reuse_address=True，第二个进程会 bind 成功——
    # 两个服务各听各的（请求随机分走），比直接拒起更糟。预检已挡常规双开，
    # 这里把残留窗口也关掉：bind 失败就报端口占用退出，不抢。
    allow_reuse_address = False


def preflight(here=None):
    """启动前体检：页面壳缺失 = 服务起来了但只能白屏。"""
    here = os.path.abspath(here or REPO)
    vd = os.path.join(here, "defect_viewer")
    missing = [n for n in ("index.html", "app.js") if not os.path.isfile(os.path.join(vd, n))]
    warn = [] if os.path.isfile(os.path.join(vd, "vendor", "three.module.js")) else [
        "vendor/three.module.js（npm pack three@0.187.0 → 拷 build/three.module.js、"
        "build/three.core.js、examples/jsm/controls/OrbitControls.js）"]
    return missing, warn

def main(port=8123, log=None):
    """起服务。run.py serve 直接把 port 传进来。"""
    if hasattr(sys.stdout, "reconfigure"):
        ensure_utf8_stdio()
    missing, warn = preflight()
    for w in warn:
        print(f"[viewer] ⚠ vendor 缺：{w}——页面能起但 3D 会空（退化为纯表格）", flush=True)
    if missing:
        print(f"[viewer] × 页面壳缺失：{', '.join(missing)}——服务起来也只会白屏。"
              f" 拒绝启动（rc=2），先补齐 defect_viewer/ 再起。", flush=True)
        return 2
    if _port_busy(port):
        print(f"[viewer] × 127.0.0.1:{port} 已有服务在听——多半是上一轮没关的 viewer_serve。")
        print("           两个进程同端口会随机分走请求，读数来自哪份代码无从判断。")
        print("           先关旧进程，或换端口：python _rigcheck\\run.py serve --port 9000")
        print("           （rc=2 拒绝启动：起了也不能保证请求落到新代码）", flush=True)
        return 2
    if log:
        try:
            _logf = open(log, "a", encoding="utf-8", buffering=1)   # line-buffered
            class _Tee:
                def __init__(self, *ts): self.ts = ts
                def write(self, s):
                    for t in self.ts:
                        try: t.write(s)
                        except Exception: pass
                    return len(s)
                def flush(self):
                    for t in self.ts:
                        try: t.flush()
                        except Exception: pass
            sys.stderr = _Tee(sys.stderr, _logf)
            sys.stdout = _Tee(sys.stdout, _logf)
            print(f"[viewer] 日志落盘: {log}", flush=True)
        except OSError as e:
            print(f"[viewer] ⚠ 日志落盘失败({e})，只出控制台", flush=True)
    global VIEWER_STARTED
    VIEWER_STARTED = time.time()
    srv = _ViewerHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=_warm_meta_cache, daemon=True, name="meta-warm").start()
    print(f"[viewer] http://127.0.0.1:{port}/_rigcheck/defect_viewer/  "
          f"(viewer {VIEWER_SHA} · three r{THREE_REV or '?'})", flush=True)
    print(f"[viewer] blender: {BLENDER or '未找到'}", flush=True)
    srv.serve_forever()
    return 0

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8123)
    ap.add_argument("--log", default=None, help="stderr 同时落盘到此文件（155 操作日记）")
    a = ap.parse_args()
    sys.exit(main(a.port, a.log))
