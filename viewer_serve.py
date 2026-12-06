# AI生成
"""viewer_serve.py — defect_viewer 正式启动器（2026-11-29, docs/105）

替代裸 `python -m http.server`。一条命令拉起: 静态服务(仓库根) + 数据源列表 +
进门分析(接 intake_watch) + defect 数据导出(blender)。人看图 + AI 生成侧分析共用。

  python _rigcheck/viewer_serve.py            # 默认 8123
  python _rigcheck/viewer_serve.py --port 9000

API（前端/均可直接 fetch）:
  GET  /api/datasources   → [{file, mtime, kb, poses, verts, uv, textures, sev_max, gate_mm}]
  GET  /api/intake        → [{file, mtime, kb, text}]  进门分析报告列表
  GET  /api/critique      → 锐评结论台账只读视图（轮次/发现/覆盖 + 台账指纹；真源 reports/critique/ledger.json）
                          （196：?view=detail&id=… 取单条详情含结清留痕；无参返回形状同 194）
  GET  /api/uvmesh       → {"dir","stem"} 同源交付 GLB 的 POSITION/UV/indices（按 GLB mtime 缓存字节）
  GET  /api/thumb        → {"dir","rel","w"} 参考图 WebP 缩略图（默认 480px，内存 LRU）
  POST /api/analyze       → {"path": 绝对路径}   跑 intake 快速层, 返回报告尾部
  POST /api/verdict       → {"dir","outfit","id":"fv_*|delight|texture_res","state":"...","note"}
                            人工目视三态 / 贴图前决策写回资产根 S5贴图观感.json（旧名兼容；docs/1007）
  POST /api/s35-utilization → {"dir","outfit","value":0..100}  记 Tripo Utilization 读数
  POST /api/s35-pbr-scan   → {"dir","outfit"}  扫 PBR 散图存在性；不冒充 GLB 槽位
  POST /api/defect        → {"path": .glb 绝对路径} blender 出 reports/defect/<资产>/defect_<名>.json
  POST /api/defect        → {"path": .glb, "mode":"anim"} 出 reports/defect/<资产>/animdefect_<名>.json
                            （动作逐帧超线边 + 骨归因; 2026-11-29 新增, docs/505）
                            （读数按资产分目录 = R13-F2 收尾，与 part/uv 的 E2 契约同构；
                              平铺时代的 reports/defect_*.json 仍被 /api/datasources 读，同名以子目录版为准）
                            （1-3 分钟, 同步阻塞, 前端转圈）

健壮性（2026-11-29 后端审计落地, docs/105）:
  - ThreadingHTTPServer: 深检期间其他请求不再冻结
  - subprocess 超时 try/except → 友好 JSON（504）；defect 出文件后 json.load 校验防半截文件误判成功
  - /api/status 60s 缓存（?force=1 强刷）；defect_meta 按 mtime 进程内缓存
  - stdio 强制 utf-8+replace（GBK 控制台防 UnicodeEncodeError）；open 一律 with
R13 轮（2026-11-30 查看器代码设计锐评落地）:
  - status/defect 各自加锁（原先 _STATUS_LOCK 定义了没用，头注还宣称加了）；status.json 写入走临时文件+os.replace 原子替换
  - 数据源条目带 asset 归属（认 defect json 的 glb/source 路径落在哪个资产目录），前端不再靠文件名猜
  - defect 探针自动匹配改认「GLB 皮肤名 == 探针 armature」（逐资产唯一），不再用无判别力的公共前缀
  - 资产卡富化下沉 status_scan（单一真源），本文件只留界面专属件（立绘启发式 art / shots 目录名）
正式入口: python _rigcheck\run.py serve [--port N]（裸跑本文件仍可用）
安全: 只服务本机回环; 静态路径锁在仓库根内; analyze/defect 只收本机存在的文件路径
     （本机单用户威胁模型, 不再收紧路径白名单——绑定回环即边界）。
"""
import slots
import argparse, array, base64, copy, glob, io, json, os, subprocess, sys, re, time, threading, shutil, struct, hashlib, uuid
from collections import OrderedDict
from datetime import date, datetime
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, quote, unquote, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import TEXTURE_VERDICT_FILE, TEXTURE_VERDICT_LEGACY, ensure_utf8_stdio, write_json  # noqa: E402  （UTF-8 stdio 兜底唯一实现）
from rigcheck_util import duplicate_variant_scope, variant_readout_stem  # noqa: E402  （多服饰同名读数，docs/714）
from rigcheck_util import implicit_main_outfit  # noqa: E402  （顶层主服装隐式 tab，docs/716）
from rigcheck_util import repo_rel  # noqa: E402  （路径只写仓库相对，docs/217）
from rigcheck_util import resolve  # noqa: E402  （前端回传的指针路径可能是仓内相对，docs/217）
from rigcheck_util import asset_dir_candidates  # noqa: E402  （资产根枚举单一实现，兼容嵌套/平级六仓布局 docs/753）
from outfit_scope import build_index as _outfit_index, with_outfit as _stamp_outfit  # noqa: E402  读数服装水印单一判据

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                       # 仓库根
# 越界 URL 的拒绝态：解析到一个必然不存在的哨兵名 → 请求落 404，且不会落回任何资产根内。
# 名字带双下划线前缀，与资产目录命名（中文/ASCII 名）不会撞。
_TRAVERSAL_DENIED = ".__denied_traversal__"
REPORTS = os.path.join(HERE, "reports")
PY = sys.executable
# 本文件指纹 + 启动时间：改了后端必须重启服务，否则跑的是旧代码（R12-F5 实测踩过）
# ——把版本露在 /api/status 里，前端顶栏可见，doctor/人一眼能判「源码 ≠ 正在跑的服务」。
try:
    with open(os.path.abspath(__file__), "rb") as _f:
        VIEWER_SHA = hashlib.sha256(_f.read()).hexdigest()[:12]
except Exception:
    VIEWER_SHA = "unknown"
VIEWER_STARTED = time.time()

def _run(cmd, timeout):
    """统一子进程调用。`text=True` 按 **locale** 解码，而子进程（run.py / intake_watch / blender）
    输出里全是中文资产名——GBK 下读线程直接 UnicodeDecodeError，异常还被吞掉，
    表现为「命令跑了、日志没了、状态没刷」。encoding 必须显式 utf-8
    （2026-11-30 实测 /api/status 就崩在这里，只留一条线程 traceback）。"""
    t0 = time.time()
    label = " ".join(os.path.basename(str(c)) for c in cmd[:4])
    _oplog("subproc start %s", label)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, cwd=ROOT)
    except subprocess.TimeoutExpired:
        _oplog("subproc TIMEOUT %s (>%.0fs)", label, timeout)
        raise
    _oplog("subproc end %s rc=%d %.1fs out=%dB err=%dB", label,
           p.returncode, time.time() - t0, len(p.stdout or ""), len(p.stderr or ""))
    return p


def _oplog(msg, *args):
    """操作日记（155）：subprocess 起止/耗时/rc、响应错误原因，全走这里 → stderr。
    落盘由 run.py serve --log 负责（不落盘时至少控制台有一份）。"""
    try:
        sys.stderr.write("[serve] %s %s\n" % (
            time.strftime("%H:%M:%S"), msg % args if args else msg))
    except Exception:
        pass


def _clear_stale_out(out):
    """跑前删旧产物（155 B2）：defect/animdefect 重跑命中同一文件名，exporter 不清旧件，
    blender 崩在写盘前时 _load_json_checked 会拿上一版读数判成功（「半截防误判」只防半截不防整份旧文件）。"""
    try:
        if os.path.isfile(out):
            os.remove(out)
    except OSError:
        pass

def find_blender():
    """Blender 发现已收敛到 blender_path（R9-F4）。保留本函数名与 None 语义。"""
    from blender_path import try_find
    return try_find()

BLENDER = find_blender()

def _refresh_failed(rc: int) -> bool:
    """`run.py status` 的退出码语义：0=全绿 / 1=有红但 status.json 已写出 / ≥2=真失败。

    只有 ≥2 才是"这次刷新没成、接下来回的是旧读数"。把 1 也当失败会让控制台
    永远挂着 stale（2026-12-06 修，见 docs/1049 §六）。
    """
    return rc not in (0, 1)


_STATUS_LOCK = threading.Lock()     # run.py status 会写 status.json, 并发请求串行化
_DEFECT_LOCK = threading.Lock()     # 同理, defect_<stem>.json
_NEW_ASSET_LOCK = threading.Lock()  # new_asset.py 幂等拒绝（已存在→exit）+ status 刷新，并发建同名需串行（E7/P3）
_RENDER_LOCK = threading.Lock()     # part_color 按需渲图（151）：同机 blender -b 并发会抢 GPU/内存，串行
_VERDICT_LOCK = threading.Lock()    # R41-F3：S3.5 三态写回是 read-modify-write，并发点击会互相覆盖
_BLENDER_HINT = ("Blender 未找到。三种配法任选："
                 "① 环境变量 RIGCHECK_BLENDER=blender.exe 的完整路径（R9-F4：路径只许出现在 blender_path.py）；"
                 "② 把 blender.exe 所在目录加进 PATH；"
                 "③ 装到 blender_path.py 的默认发现位（blender_path.py 自动发现）。"
                 "配好后重启 serve（run.py serve）即生效。")
_META_CACHE = OrderedDict()         # {fp: (sig, meta)} — datasources 首屏不再每次全量解析
# L3（2026-12-02 评审）：sig 是双通道指纹——≤256KB 小读数用内容 sha256（cp -p/git 还原保 mtime
# 的改写立即失效，d21890f 还原 49 份料正是这个场景）；>256KB（24MB 级 defect 点云）用
# （注：d21890f 属 2026-12-03 压缩前的工具仓历史，已不可解析；
#   「还原 49 份料」这一场景的判据现以本注释与双通道指纹实现为准。）
# (mtime_ns, size, st_ino) 身份指纹，避免每请求全量 hash 100MB。淘汰 size-aware LRU
# （_meta_evict），只 pop 键不碰值内 dict——与下方 :849「别 pop」注释同源纪律。
_META_SIG_SMALL = 256 * 1024
_META_MAX_ENTRIES = 48              # 现存 16 份 × 3 余量；pattern 可扩
_META_MAX_BYTES = 512 * 1024 * 1024  # 16 份全驻留 102MB 的 5 倍，防大件被逐出后反复重解析
# R14 性能轮（docs 锐评复核后落地）：以下三张表都把「每请求必付的重复解析/序列化」压成
# 每文件 mtime 一次。缓存键含 mtime（status/intake 再加 size），文件一换自然失效，无需 ⟳。
_RAW_JSON_CACHE = {}                # {fp: (mtime, bytes)} — obj-three 命中后直通序列化好的字节
_PROBE_ARM_CACHE = {}               # {fp: (mtime, armature)} — 探针只扫头部字段，不整份 json.load
# 生成侧字节凭据（锐评 2026-12-04）：partmap 变体带源件 sha256 短指纹，GUI 亮出
# 「测过的字节才算」；按 mtime+size 缓存，源件重导自动失效，不大文件全量重 hash。
_SRC_SHA_CACHE = {}                 # {fp: (mtime, size, sha16)}
_STATUS_CACHE = []                  # [(mtime,size), assets 列表] — _status_asset 与 60s 目录名缓存脱节的重复读
_INTAKE_CACHE = {}                  # {fp: (mtime, size, row)} — intake 逐份 txt 的 flags/asset 现算结果
# 2026-12-06 查看器首屏性能：UV 几何 JSON 按 GLB 身份指纹缓存，PBR 目录 mtime 变化即失效。
# 键 (adir, stem) → (glb, glb_sig, pbr_dir, pbr_sig, built_at, body_bytes)。只留最近 24 件，
# 单件 4MB 级，避免 98 件全驻留把进程吃胖。解析结果 dict 仍走 _uv_mesh 给脚本直调。
_UV_MESH_CACHE = OrderedDict()
_UV_GLB_CACHE = {}                  # {(adir, stem): (glb_path|None, matched|None, at)}
_UV_CACHE_LOCK = threading.Lock()
_UV_MESH_MAX_ENTRIES = 24
_UV_GLB_NONE_TTL = 15               # 缺件结果短缓存：导出后新 GLB 落盘最多 15s 可见
# 参考图缩略图（/api/thumb）：WebP 480px 内存 LRU；键含源图 mtime+size，换图自动失效。
_THUMB_CACHE = OrderedDict()
_THUMB_LOCK = threading.Lock()
_THUMB_MAX_ENTRIES = 128
# /api/datasources 的读数清单（B 层进门体检 + 缺陷导出，两类都进数据源）。
# 提到模块级：处理器与启动预热线程共用同一份，别两处各抄一遍（抄漏 = 预热没热到）。
# 缺陷读数自 R13-F2 起落 reports/defect/<资产>/；平铺 patterns 保留 = 迁移前的读数仍可读
_DS_PATTERNS = ("defect/*/defect_*.json", "defect/*/animdefect_*.json",
                "defect_*.json", "animdefect_*.json",
                "*obj_peek*.json", "*objpeek*.json",
                "*part_peek*.json", "*rigfit*.json", "*uv_peek*.json", "e1_*.json",
                "ref_overlay_*.json")

# 契约夹具（12-05）：`viewer_contract_check.py --fixture` 注入一个**仓内**目录，
# /api/datasources 在真实条目之外追加里面的合成 defect 读数。为什么要有：完整 contract
# 要一份 poses>0 的读数，而新 clone / CI 上 reports/defect 常常是空的 —— 于是四页契约
# 只剩 --boot-only 能跑，「深链/图层/边表/写回」那些断言一直没上过电。
# 只追加、不改真实条目；env 不设时零影响（真读数在盘时走原路）。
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
    """用户输入拼进路径前校验（E7/P1 同类漏洞：HTTP → os.path.join）。
    拒路径分隔符/父目录跳转/绝对路径标记，返回 None=合法，str=拒绝理由。"""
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
    """资产目录名单一校验源（147 A5：4 处逐字黑名单拷贝收敛到 _path_component_ok 白名单）。
    与 _path_component_ok 的区别：资产目录名必须非空（空 = 没选资产，直接拒）。
    返回 None=合法，str=拒绝理由。"""
    if not adir:
        return "资产目录名缺失"
    return _path_component_ok(adir, "资产目录名")


def _is_inside(path, parent):
    """`path` 是否在 `parent` 之内（解析后绝对路径比，Windows 走 normcase）。"""
    p = os.path.normcase(os.path.abspath(path))
    q = os.path.normcase(os.path.abspath(parent))
    return p == q or p.startswith(q + os.sep)


def _repo_path_ok(rel, what="路径"):
    """`rel` 必须是**仓库内相对路径**，返回 `(绝对路径, None)`；越界返回 `(None, 理由)`。

    R38-F4/F19 单源：`POST /api/ref-art` 的 `rel`（推测图晋升）与 `GET /api/refimgs?dir=`
    原先都直接 `os.path.join(ROOT, 输入)`，只判 `isfile`/`isdir`——`../` 一跳就出仓，
    `os.path.join` 遇绝对路径（`C:\\Windows`）**直接丢掉前缀**返回其本身。两处实测都能
    读到仓外 PNG（refimgs 还把目录存在性泄露成 url）。

    判据放在解析后的**绝对路径**上（不是字符串前缀）：`assetsX/../outside` 这类绕过
    字符串前缀检查的写法也挡得住；Windows 走 `normcase` 比，避免大小写差异被当成越界。
    """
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
    """`POST /api/ref-art` 的源图解析，返回 `(src, err)`（R38-F4）。

    两条入口的边界不同，别混成一条：
    - `path` = 用户粘贴的**本机绝对路径**（设计允许，界面「基准立绘」框就是干这个的）——
      只判存在 + 扩展名；
    - `rel` = 前端从 `/api/refimgs` 拿到的**资产内相对路径**（推测图晋升；带不带资产名前缀
      两种历史写法都认），必须落在该资产的**物理根**内：这个端点的语义是「把这资产目录里
      已有的推测图升格成权威」，跨资产/越仓的复制不是它该干的事。
    """
    if path:
        if os.path.isfile(path):
            return path, None
        return "", f"源图片不存在: {path}"
    if not rel_in:
        return "", "源图片不存在: (未给 path / rel)"
    rel_n = str(rel_in).replace("\\", "/").strip().lstrip("/")
    if os.path.isabs(rel_in) or re.match(r"^[A-Za-z]:", rel_n):
        return "", "rel 必须是资产内相对路径（不接受绝对路径）"
    # R42-F1：资产可能住 rigcheck-assets/ / rigcheck-dist，`ROOT/<rel>` 那套解析会直接把
    # 真存在的图判成「不存在」（参考图页的每个「晋升」按钮都会 400）。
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

REF_SLOT_DIRS = {"art": "权威源立绘", "figma": "手办图"}   # 服装层槽位目录（2026-12-03 定名）
_FLAT_VIEW_ROLES = ("front", "left", "right", "back", "tpose", "lineart")


def ref_art_dest(asset_root, outfit, role, src_name):
    """`POST /api/ref-art` 的落点计算 —— 纯函数，给 handler 与回归共用（R42-F1）。

    返回 `(dest_dir, sub, bname, refs_key, refs_slot)`；role 不支持时五项全 None。

    两条不变式（旧实现两条都破）：
    1. **落点必须在资产物理根内**。旧版按 `ROOT + 资产名 + 槽位` 三元拼接，资产搬进
       `rigcheck-assets/` 后会在主仓根新建一个同名目录、把图拷进去，而 `refs` 记的是
       **资产相对**路径 ⇒ 图与指针分家（且主仓根多一个脏目录，`repo_hygiene` 也认得出）。
    2. **槽位目录用 2026-12-03 定名**（`权威源立绘` / `三视图输入源`）。写侧还写旧名
       `原始立绘` / `views` 的话，`refs` 指新名、图落旧名，页面又是空槽。
    """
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
    """R28-F13：资产根可选登记 JSON 的统一出口（局部重绘候选/贴图观感表）。
    缺文件回 200+{exists:false}，别让前端裸 fetch 每次加载吃一发 404+console error。
    路径只认 status.json 登记过的资产目录 + 白名单文件名，不接受任意路径。

    2026-12-04 修跨根断链：资产搬进 rigcheck-assets/ 后，旧实现只拼 ROOT/<资产>/，
    S3.5检查.json 明明在资产根却永远读不到（桥卡全树都显示「未登记」）。改走 _asset_file
    的三根顺序（主仓根 → rigcheck-assets → rigcheck-dist），与交付件/源件同一套解析。"""
    rec = _status_asset(str(adir or "").replace("\\", "/").rstrip("/"))
    if rec is None:
        return {"error": "status.json 无此资产（先跑 run.py status）"}
    if fname not in ("局部重绘候选.json", TEXTURE_VERDICT_FILE, *TEXTURE_VERDICT_LEGACY):
        return {"error": "文件名不在白名单"}
    fp = _asset_file(rec["dir"], fname)
    if fp is None and fname == TEXTURE_VERDICT_FILE:
        # 前端只问新名；未迁移的旧资产回落旧名，别让桥卡显示「未登记」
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


# ── S3.5 目视三态写回（R41-F3 / docs/1007 第四步）─────────────────────────
# 三态是**人的裁定**：AI 只渲图/读快照，按钮由用户点。status 沿用既有词表
# pass/partial；verdict 保留 complete/suspect/uncertain，别把「有嫌疑」与
# 「不确定」压成同一个 partial 后无法区分。delight 是贴图前决策（开/关/两版），
# 单独记 decision，不混进 verdict。
_S35_VERDICT_STATES = {
    "complete": ("pass", "没问题"),
    "suspect": ("partial", "有嫌疑"),
    "uncertain": ("partial", "不确定"),
}
# 贴图前决策：不是目视三态，也不是「待补」检查项。选定即 pass，并单独记 decision。
_S35_DECISIONS = {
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


def _s35_apply_verdict(adir, outfit, item_id, state, note=""):
    """把一条 fv_* 目视三态或贴图前决策写回资产根 S5贴图观感.json（旧名读侧兼容）。
    返回 (payload, http_status)。fv_* 是观感裁定；delight 是贴图前参数，不走三态。"""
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
    decision_states = _S35_DECISIONS.get(item_id)
    if not is_fv and not decision_states:
        return {"error": "id 只接受 fv_* 观感项或 delight / texture_res（贴图前决策）"}, 400
    states = _S35_VERDICT_STATES if is_fv else decision_states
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
                    "hint": "按 s35-bridge-check/v1 建表（docs/204、s5a-texture-first）后再逐项判定"}, 404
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
        tmp = f"{fp}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cj, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, fp)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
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
    """读数指纹（L3 双通道）：小文件内容 sha256、大文件 (mtime_ns, size, st_ino)。

    纯 mtime 键的病根：cp -p / git restore 保 mtime 的改写不会失效——正是 d21890f 还原
    # 49 份料的场景（当时服务若在跑就会继续端旧摘要）。st_ino 变化 = 文件被整份替换
    # （cp/restore 的实现路径），mtime_ns 兜住「同 inode 被原地改写」的极端。
    # 注：d21890f 属 2026-12-03 压缩前的工具仓历史，已不可解析（见上方同族注）。
    49 份料的场景（当时服务若在跑就会继续端旧摘要）。st_ino 变化 = 文件被整份替换
    （cp/restore 的实现路径），mtime_ns 兜住「同 inode 被原地改写」的极端。
    """
    st = os.stat(fp)
    if st.st_size <= _META_SIG_SMALL:
        h = hashlib.sha256()
        with open(fp, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    return (st.st_mtime_ns, st.st_size, getattr(st, "st_ino", 0))


def _meta_evict():
    """size-aware LRU 淘汰（只在请求路径触发；预热线程只 get/put 不淘汰，GIL 下单键赋值
    无跨键不变式的论证不变）。只 pop 键——dict 本体由持有方引用，与 :849 注释纪律一致。"""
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
        with open(fp, encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        meta = {"error": str(e)}
    else:
        # B 层进门体检 JSON 结构多样：part_peek 是「单元素 list 包 dict」，defect 是裸 dict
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
                # R38-F32：色阶阈值必须跟读数走。前端原先只有「当前资产 gate」一个来源，
                # 数据源页给跨资产/旧线读数上色时用的却是当前资产的阈值——同一屏两种口径。
                # 这里把每份读数自己的 gate 带出去（老读数缺省 None，前端回退当前 gate 并在文案里保留口径）。
                "gate_mm": d.get("gate_mm"),
                # 归属与口径（R13-F2/F5）：读数是哪件、什么模式、用了哪份探针——
                # 只有文件名时前端只能猜，猜错就是把旧线/跨资产读数当指针件判读。
                # 195/F18：老读数缺 mode（defect_congyu_textured 等早期导出）→ 按 poses 数兜底，
                # 与前端 normalizeD 同口径（有姿态=deform、无=structure），数据源行不再显示「—」。
                "mode": d.get("mode") or ("deform" if poses else "structure"), "skips": d.get("skips"),
                "poses_selected": d.get("poses_selected"),
                "src": d.get("glb") or d.get("source") or d.get("blend") or "",
                "probe_ref": d.get("probe_ref") or "",
                # R27-F2：全量接缝真值标志——新导出器带 seam_worst_mm，老读数没有。
                # 前端 matchAssetDefect 拿它在同 stem 候选里挑全量件，别再按 mtime 让 sample-only 旧件冒充。
                "seam_worst_mm": d.get("seam_worst_mm"),
                # L4（2026-12-02 评审）：同 stem 双全量件 mtime 打平时的次级键——导出器自报时间，
                # 抗 cp -p/git 还原场景的 mtime 失真（与 d21890f 还原 49 份料同族；该哈希属 2026-12-03
                # 压缩前历史，已不可解析）。老读数缺省 undefined。
                "generated": d.get("generated"),
            }
    _META_CACHE[fp] = (sig, meta)
    _META_CACHE.move_to_end(fp)
    _meta_evict()
    return meta


def _warm_meta_cache():
    """启动后台把数据源读数的摘要先解析完（2026-12-01 实测冷读 749ms / 20 份）。

    `_META_CACHE` 按双通道指纹缓存，所以这笔钱每个服务生命周期只付一次——但付的时点恰好是
    首屏 `/api/datasources`（前端装载即打），用户看到的是「打开控制台卡 0.75 秒」。
    放后台线程预热器：请求来了缓存已热；导出新读数仍只重解析那一个文件（mtime 变了才失效）。
    与处理器线程一样只写 `_META_CACHE`（dict 单键赋值，无跨键不变式），不新增锁。
    """
    try:
        for pat in _DS_PATTERNS:
            for fp in glob.glob(os.path.join(REPORTS, pat)):
                defect_meta(fp)
    except Exception as e:                       # 预热失败不影响服务，首屏退回原路径
        _oplog("meta 预热失败: %r", e)


IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")

def _art_for(asset_dir, aj):
    """基准立绘解析（设计意图优先于产出——用户权威口径：卡片该显示原始立绘/喂 Tripo 的三视图）：
    顶层 refs.character_art（主服装指针）→ refs.outfits 首套 character_art（顶层缺登记时兜底）
    → *三视图* 目录启发式 → None
    返回 (url 或 None, 是否已登记)。
    2026-12-01 修：outfits 可能只登记旁套（芳乃：校服在顶层、私服在 outfits），
    旧顺序会把旁套当主服装显示（docs/715）；顶层才是 overlay/卡片的主指针（docs/138 §五）。"""
    refs = (aj.get("refs") or {}) if isinstance(aj, dict) else {}
    root = _asset_root(asset_dir)      # R42-F1：资产可能在 rigcheck-assets/ / rigcheck-dist
    if root is None:
        return None, False
    rel = refs.get("character_art")
    outfits = refs.get("outfits") or {}
    if not rel and outfits:
        rel = next(( (od or {}).get("character_art") for od in outfits.values() if (od or {}).get("character_art") ), None)
    if rel:
        if os.path.isfile(os.path.join(root, rel.replace("\\", "/"))):
            return _asset_rel_url(asset_dir, rel), True
    # 启发式只走「参考图/立绘/三视图」这几层（资产树里的生成源/绑定成品很大，别全走）
    cands = []
    for dirpath, dirnames, filenames in os.walk(root):
        rd = os.path.relpath(dirpath, root).replace(os.sep, "/")
        depth = 0 if rd == "." else rd.count("/") + 1
        if depth >= 4:
            dirnames[:] = []
            continue
        # 第 0/1 层是服装/子目录（名字任意），再往下只进槽位目录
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
    """账本 asset.json 的真实落点（2026-12-03 分层定稿，与 status_scan.ledger_path 同口径）。

    资产根优先；读不到回落成品区 <bind_root>/<资产名>/asset.json（auto：环境变量
    RIGCHECK_BINDING > 兄弟目录 rigcheck-dist）。不变量仓不收状态台账，权威账本住 dist，
    界面三处读（refs 富化 / status 基准立绘 / ref-art 写回）都必须走这里，别各拼各的。
    """
    import status_scan
    from pathlib import Path as _P
    # R42-F1：资产本体的物理位置先解析（资产根优先读账本，读不到回落成品区）——
    # 旧版固定 `ROOT/<资产>`，资产在 rigcheck-assets/ 时连「资产根有账本」这条支路都进不去，
    # 百可花/静羽这种账本住资产根的会直接判「无账本」。
    _r = _asset_root(adir)
    d = _P(_r) if _r else _P(ROOT) / adir
    return str(status_scan.ledger_path(d, status_scan.auto_bind_root(d.parent)))


def _refimgs(adir):
    """一个角色的全套参考图，存储 v2 三层权威度（docs/138，取代 Charakuru 的存放职责）：
    权威 = asset.json.refs（outfits.<服装>.{character_art,views}，旧顶层 refs 折进「默认」服装）；
    推测 = 目录扫描+文件名关键词（只扫旧 *-三视图/ 形状，新 参考图/ 槽位目录按路径不猜名）；
    缺槽 = Tripo 四框（前/左/右/后）与立绘/手办图槽位未填。权威/推测/缺槽页面必须显式分层，禁止混称。
    多服装资产按服装出 tab；单服装（顶层 refs）归入「默认」服装。"""
    # R42-F1：base 走 `_asset_root` 跨三物理根解析。旧版写死 `ROOT/<资产>/`，资产搬进
    # `rigcheck-assets/` 后 isdir 为假直接 return None ⇒ 12 个资产的参考图页**全空**，
    # 且无报错无黄旗（前端只当「这资产没参考图」）。
    base = _asset_root(adir)
    # R38-F19：本函数原只看 isdir——`dir=../仓外目录` 一样能进（越界读 + 目录存在性泄露）。
    # 资产目录名同样走单一白名单校验；GET 端还有一层 400（见 do_GET），这里是给直接调用方
    # （测试 / 内部预热）的兜底：非法名一律当「没有这个资产」，别退化成扫盘。
    if _asset_dir_ok(adir) or _repo_path_ok(adir, "资产目录名")[1] or base is None:
        return None
    aj = {}
    try:
        aj = _load_json_checked(_ledger_file(adir))
    except Exception:
        pass
    refs = aj.get("refs") or {}
    # 单一事实源：主服装先看 asset.json.files.primary_outfit —— 必须与 status_scan.py
    # 的 rec["primary_outfit"] 同口径，否则顶栏（读 status）与参考图页（读本接口）
    # 会对同一角色给出不同服装名（2026-12-01 实测 5 个资产退化成「默认」）。
    declared_outfit = (aj.get("files") or {}).get("primary_outfit")

    def _to_root(rel):
        return f"{adir}/{rel}".replace("\\", "/")

    def _entry(rel):
        return {"rel": rel, "url": "/" + quote(rel), "name": rel.split("/")[-1]}

    # ── 权威层：按服装分槽。refs.outfits.<服装>（v2）→ 每套服装一张槽位图；
    #    旧顶层 refs.character_art / refs.views（无 outfits 的存量）→ 折进「默认」服装。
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
    # 顶层 refs（单服装存量，或 overlay 主指针）：有 outfits 时单列「主服装」取用，无则归「默认」
    top = _blank_outfit()
    if refs.get("character_art"):
        top["art"].append(_entry(_to_root(refs["character_art"])))
    for role, rel in (refs.get("views") or {}).items():
        if role in _OUTFIT_VIEW_KEYS and rel:
            top[role].append(_entry(_to_root(rel)))
    has_top = any(top[r] for r in SLOT_ROLES)
    if out_doc:
        # 多服装：auth=各服装 + 顶层主服装（隐式）。顶层 refs.character_art 首段目录名
        # （如「校服」）通常不登记在 refs.outfits，但必须作为一个服装 tab 存在：
        # 否则它的图在推测层只是 outfit=None，会漏进旁套 tab（docs/716 串素材事故）。
        main_name = declared_outfit or implicit_main_outfit(refs, base)
        if main_name and main_name not in outfits and has_top:
            outfits = {main_name: top, **outfits}
        elif main_name in outfits:
            # 主服装已显式登记：auth 顺序也置顶，与 status 页头选择器同序（docs/716）
            outfits = {main_name: outfits[main_name],
                       **{k: v for k, v in outfits.items() if k != main_name}}
        # 主服装 = 顶层主指针指向的那套（不再假设「outfits 第一套」；docs/716）
        primary = main_name if main_name in outfits else next(
            (str(n) for n, s in out_doc.items() if (s or {}).get("character_art")), None)
    else:
        # 单服装（存量）：顶层 refs 折进「默认」服装；但若 asset.json 已声明
        # primary_outfit，就用声明名而不是硬造「默认」——顶栏选择器拿的是声明名，
        # 用「默认」会让前端二次选主服装时退档，显示另一套的图（传递链分裂）。
        name = declared_outfit or "默认"
        if has_top:
            outfits = {name: top}
        primary = name if has_top else None

    # ── 推测层：迁移后图已住进规范槽位目录（参考图/{原始立绘,手办图,views}，docs/138），
    #    角色判定**目录名优先**（路径由迁移保证，可靠），文件名关键词仅兜底旧散图。
    #    旧「扫 *-三视图/」已无用——迁移后全树 0 个该夹（docs/148）。已在权威层出现的 rel 去重。
    guess = _blank_outfit()
    auth_pool = dict(outfits)
    if has_top:
        auth_pool["_top"] = top
    seen = set(e["rel"] for o in auth_pool.values() for r in SLOT_ROLES for e in o[r])

    def _dir_role(rel: str):
        """按槽位目录名定位角色（迁移后权威信号）。返回角色或 None。

        R42-F1：槽位目录 2026-12-03 已改名成 `参考图/{权威源立绘,三视图输入源,整件三视图}`
        （`asset.json.refs` 也早已按新名登记），旧名保留作存量别名——只认旧名会让
        **所有**推测图都判不出角色、整层退化成 other。
        """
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
        # R42-F1：rel 一律「资产相对」（<资产>/…），与权威层 `_to_root` 同一口径。
        # 旧版按 `relpath(fp, ROOT)` 算，资产在 rigcheck-assets 时会得到
        # `rigcheck-assets/<资产>/…`——与权威层拼出的 URL 不同前缀，同一页两套路径。
        rel = os.path.relpath(fp, os.path.dirname(base)).replace("\\", "/")
        if rel in seen:
            return
        if role_hint:
            role = role_hint
        else:
            # 目录名优先（迁移后可靠信号），文件名兜底
            drole = _dir_role(rel)
            if drole == "_views":
                # views/ 内按文件名细分 front/back/left/right/tpose/sheet；判不出归 other（不误判 art）。
                # tpose 保留：docs/002 §11.7 槽位定义 views 含 tpose；sheet = 三视图组合图（横板拼图），
                # 全判 other 会让这两个槽永远空、图被藏进 other。art/figma 仍降 other。
                role = _filename_role(n)
                if role in ("art", "figma"): role = "other"  # views 内不会有立绘/手办整图
            elif drole:
                role = drole
            else:
                role = _filename_role(n)
        if role not in guess:
            return
        seen.add(rel)
        # 防串台：推测图带服装归属，前端按当前服装 tab 过滤。
        # 归属判据不能只认 refs.outfits 键：主服装常在顶层（校服），未登记进 outfits；
        # 只认注册表会让它的图 outfit=None，在单 tab 视图里漏进旁套（docs/716）。
        # 因此「注册过的服装」或「长得像服装层（含 参考图/ 子目录）」都归属。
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
        # 防呆：按「相对路径是否落在参考图区」判断，不看单层 basename——
        # 否则 views/ 这层不含关键词会被整段跳过，三视图组合图永远不显示（丛雨实测）。
        _rel_root = os.path.relpath(root_d, base).replace(os.sep, "/")
        if not any(k in _rel_root for k in ("参考图", "立绘", "三视图")):
            continue
        for f in files:
            if f.lower().endswith(IMG_EXT):
                add(os.path.join(root_d, f))

    # 防呆：权威登记指向不存在的文件 = 真图静默掉进推测层的根因，必须显式报出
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
    with open(fp, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict):
        raise ValueError(f"{fp}: 顶层不是 object（{type(d).__name__}），按坏文件处理")
    return d


def _probe_armature(fp):
    """探针读数的顶层 "armature" 字段（R14）：实测该键都在文件头 163 字节内、先于 positions
    大数组落盘——扫头部即可，不必为挑一份探针把 32 份 json 全量 parse（实测 59ms/调用）。
    坏文件/无字段回 ""（调用方按「跳过」处理，与原 try/except→continue 语义一致）。"""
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
            # 值是 JSON 转义串时（\uXXXX）还原成真字符，保证与整份 parse 的结果同值
            arm = json.loads('"' + raw + '"') if "\\" in raw else raw
    except Exception:
        arm = ""
    _PROBE_ARM_CACHE[fp] = (mt, arm)
    return arm


def _raw_json_bytes(fp):
    """fp → 已按 _load_json_checked 校验过的 JSON 字节串，按 mtime 缓存（R14）。
    obj-three 这类 MB 级读数原先每请求 loads+dumps 一趟（实测 2.8MB ≈118ms），
    现在只在文件变化后重算一次；坏文件照抛，调用方语义不变。"""
    mt = os.path.getmtime(fp)
    c = _RAW_JSON_CACHE.get(fp)
    if c and c[0] == mt:
        return c[1]
    body = json.dumps(_load_json_checked(fp), ensure_ascii=False).encode("utf-8")
    _RAW_JSON_CACHE[fp] = (mt, body)
    return body


# ── 142/E3：F2/F3/F6 只读聚合。数据只认 E2 契约路径（reports/part|uv/<资产>/）+
#    status.json 的 model_dirs——接口自己不扫新目录、不算指标（红线①③）。
def _status_asset(adir):
    try:
        p = os.path.join(REPORTS, "status.json")
        sig = (os.path.getmtime(p), os.path.getsize(p))
        if not _STATUS_CACHE or _STATUS_CACHE[0] != sig:
            _STATUS_CACHE[:] = [sig, _load_json_checked(p).get("assets", [])]
        # 浅拷贝：调用方（富化/白名单校验）只读，但别把缓存条目递出去任人改写
        return next((dict(a) for a in _STATUS_CACHE[1] if a.get("dir") == adir), None)
    except Exception:
        return None


def _intake_rows(idir):
    """进门报告行（原 /api/intake 内联，拆出来好单测）。

    2026-12-06（docs/1041）之前：`risk_lines` 导入失败时退化成「只收以 ⚠ 开头的行」，
    而 142/E1f 已把真风险行中性化改写过——报告体里根本没有 ⚠ 行，于是 **每份报告都显示
    「✓ 无风险」**，看不出是兜底算的。现在兜底行带 `risk_source="fallback"`，前端据此
    画「⚠ 正则兜底，可能少报」而不是绿勾；读不出的 txt 也留一行 `broken`，不许整页 500。
    """
    out = []
    for fp in sorted(glob.glob(os.path.join(idir, "*.txt")),
                     key=os.path.getmtime, reverse=True)[:80]:
        mt, sz = os.path.getmtime(fp), os.path.getsize(fp)
        # R14：txt 一份只写不改（跑一次进一份报告），mtime+size 命中即复用现算结果，
        # 免每请求全文读 + risk_lines 正则（实测 ~6ms/请求，随报告数线性涨）。
        c = _INTAKE_CACHE.get(fp)
        if c and c[0] == mt and c[1] == sz:
            # 深拷贝：dict(row) 只复制顶层，flags/neutral 两个 list 与缓存共用——
            # 调用方 append 一次就把缓存污染了（本轮 TestIntakeRowsHonesty 抓到）。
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
        # 142/E3：flags/neutral 以 risk_lines 对全文**现算**为准（E1f 中性化后，
        # 历史报告的「⚠ 无 UV」不再原样上屏；txt 本体不动，分类读时统一）。
        # asset=从首行源路径归属到资产目录（F7 台账按资产分组）；仓外路径→null。
        flags, neutral = [], []
        try:
            from intake_watch import risk_lines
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
    """全资产目录名（status.json 为准，读侧容错：坏文件=空表，intake 的 asset 字段退 None）
    60s 缓存：/api/datasources 与 /api/intake 每请求要查几十次，别每次都重读 status.json。"""
    now = time.time()
    if _DIRS_CACHE and now - _DIRS_CACHE[0] < 60:
        return _DIRS_CACHE[1]
    global _DIRS_ERR
    try:
        names = [a.get("dir", "") for a in _load_json_checked(
            os.path.join(REPORTS, "status.json")).get("assets", [])]
    except Exception as e:  # noqa: BLE001
        # 2026-12-06（docs/1039）：拆前把「读失败」也写进 60s 缓存 —— 一次半截写盘会让
        # 接下来一分钟的 /api/datasources、/api/intake 全把 asset 判成 null（显示「其他资产」），
        # 期间 status.json 已经修好也不会自愈。这里只记错、不动缓存：下一次请求重新读。
        _DIRS_ERR = f"{type(e).__name__}: {e}"
        print(f"[status] 资产目录表读不出（{_DIRS_ERR}）——沿用上次缓存（若无可空表）",
              file=sys.stderr)
        return _DIRS_CACHE[1] if _DIRS_CACHE else []
    _DIRS_ERR = ""
    _DIRS_CACHE[:] = [now, names]
    return names


_DIRS_CACHE = []
_DIRS_ERR = ""   # 最近一次「资产目录表读不出」的原因（读成功即清空）；仅供 /api/status 诊断与测试



def _invalidate_status_derived():
    """status.json 被重写后，所有「由它派生」的缓存必须一起失效（2026-12-01 刷新审计）。

    此前两处刷新出口（/api/status?force=1、/api/new-asset）只重跑了 run.py status，
    没清这两张派生表：
      · _DIRS_CACHE 是 60s TTL → 新建资产后最多一分钟，/api/datasources 的归属判定
        仍拿旧目录表，新读数的 asset= 落到 None（前端显示「归属未知」）；
      · _INTAKE_CACHE 按 txt 自身 mtime+size 缓存，但值里的 asset 字段依赖目录表——
        txt 没变、目录表变了，缓存行就带着过期归属继续上屏。
    与前端 critData 漏随 clearCaches 失效是同一族问题：缓存与它的依赖源不同步。
    """
    _DIRS_CACHE[:] = []
    _INTAKE_CACHE.clear()


def _asset_of(fp):
    """读数 → 资产目录：按路径**段**命中资产目录名（不是子串，防「千恋万花」串到别的资产）。
    defect json 自带绝对 glb/source 路径，这就是归属真源；命中不了回 None（前端标「归属未知」）。"""
    if not fp:
        return None
    dirs = set(_asset_dir_names())
    for seg in re.split(r"[\\/]+", str(fp)):
        if seg in dirs:
            return seg
    return None


def defect_out_path(src, prefix, stem):
    """defect/animdefect 读数落盘位置：reports/defect/<资产>/<prefix>_<stem>.json（R13-F2 收尾）。

    平铺时代 `defect_unicorn_tripo.json`（战舰少女）与 `defect_unicorn.json`（碧蓝航线）同族名，
    跨资产互相看得见、按名猜归属；落进资产目录后**目录即归属**，同 stem 也不再互踩。
    认不出资产（仓外 GLB）时落 `_unsorted/`——仍是一资产一目录，不回平铺。"""
    adir = _asset_of(src) or "_unsorted"
    d = os.path.join(REPORTS, "defect", adir)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{prefix}_{stem}.json")


def reports_url(fp):
    """读数文件 → 前端 URL（保留子目录；平铺时代写死 `reports/` + basename 的写法在这会断链）。"""
    return "/_rigcheck/reports/" + os.path.relpath(fp, REPORTS).replace(os.sep, "/")


def _glb_skins(fp):
    """GLB 的 skin 节点名（= 骨架名）：只读 JSON chunk，纯 stdlib，不开 Blender。
    用途是**选探针**——探针 json 的 armature 与交付件 skin 名逐资产唯一对应，
    比原先「文件名公共前缀」有判别力（骨名集合无判别力：八件同 rigify 模板，重叠恒 ~0.97）。"""
    try:
        with open(fp, "rb") as f:
            if f.read(4) != b"glTF":
                return set()
            f.read(8)                                    # version + total length
            clen, ctype = struct.unpack("<II", f.read(8))
            if ctype != 0x4E4F534A or clen > 200_000_000:
                return set()
            doc = json.loads(f.read(clen).decode("utf-8", "replace"))
        return {s.get("name") for s in doc.get("skins", []) if s.get("name")}
    except Exception:
        return set()


def _probe_match(path, stem):
    """给 defect 导出挑一份同骨架探针：armature 名相等 > 互相包含；都不中 → (None, "无匹配探针")。
    旧判据「与 stem 的公共前缀最长」在 stem 与探针名无关时（全 0 分）返回 glob 首个，静默用错骨架。"""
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


def _whitelist_obj(rec, rel):
    """rel 必须是该资产 model_dirs 登记过的相对路径（.obj/.glb）→ 返回绝对路径，否则 None。
    防任意路径读取/执行（render-variant / obj-three 共用同一白名单判据）。
    （155 B4）md["dir"] 曾是全文唯一硬索引：旧版 status_scan 的 status.json 缺 dir 键
    → KeyError → 请求无 HTTP 响应被砍、前端按钮永久卡 busy。全部改 .get。
    docs/714：跨生成源同名件用「资产相对路径」做变体名（多服饰），这里同时接受两种写法。
    """
    rel_norm = str(rel).replace("\\", "/")
    adir = rec.get("dir") or ""
    for md in rec.get("model_dirs") or []:
        mdir = md.get("dir")
        if not mdir:
            continue
        md_rel = str(mdir).replace("\\", "/")
        prefix = md_rel[len(adir) + 1:] if adir and md_rel.startswith(adir + "/") else md_rel
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            if n == rel_norm or (prefix and f"{prefix}/{n}" == rel_norm):
                cand = _asset_file("", os.path.join(mdir, n))
                return cand if cand and os.path.isfile(cand) else None
    return None


def _parts_json_for(rec, rel):
    """变体名 → 对应的 part_peek *_parts.json（与 _partmap 同一 stem 规则，别再手拼 basename）。

    R28-F9：obj-three 是 part_peek 判据的派生显示快照。缓存失效判据必须看到判据件的
    mtime，否则判据重跑而 OBJ 没动时 three.json 会继续端着旧 suspect（实测 24 组活跃变体
    12 组分叉）。这里复用 duplicate_variant_scope / variant_readout_stem，跨源/同源子目录
    重名都按 E2 契约取同一份 parts.json。
    """
    adir = rec.get("dir") or ""
    rel_norm = str(rel).replace("\\", "/")
    dups, inner = duplicate_variant_scope(rec)
    for md in rec.get("model_dirs") or []:
        mdir = md.get("dir")
        if not mdir:
            continue
        md_rel = str(mdir).replace("\\", "/")
        prefix = md_rel[len(adir) + 1:] if adir and md_rel.startswith(adir + "/") else md_rel
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            n_norm = str(n).replace("\\", "/")
            if n_norm != rel_norm and not (prefix and f"{prefix}/{n_norm}" == rel_norm):
                continue
            base = os.path.splitext(os.path.basename(n_norm))[0]
            stem = variant_readout_stem(mdir, n_norm, base in dups, base in inner.get(mdir, set()))
            # R38-F61：同 stem 双格式（v1.obj+v1.glb）读数名带格式标记，与 variant_scan 写侧对称
            exts = {os.path.splitext(str(x).replace("\\", "/"))[1].lower()
                    for x in (md.get("objs") or []) + (md.get("glbs") or [])
                    if os.path.splitext(os.path.basename(str(x).replace("\\", "/")))[0] == base}
            if len(exts) > 1:
                stem = f"{stem}{os.path.splitext(n_norm)[1].lower()}"
            return os.path.join(REPORTS, "part", adir, stem + "_parts.json")
    return None


def _asset_bases():
    """资产可能落盘的三个物理根（顺序 = 主仓根 → rigcheck-assets → rigcheck-dist）。

    2026-12-03 账本搬家后资产住兄弟仓，仍在主仓内的子目录；本文件的路径解析都得问这里，
    别各拼各的（`_asset_file` 与 `_ref_art_src` 共用一套顺序）。
    """
    # 单源枚举：主仓根 + 资源区 + 成品区，兼容两仓是主仓子目录（当前）或兄弟目录（平级布局）。
    # 原先写死 ROOT/<仓名>，平级布局下 ROOT 下没有这两仓 → 资产整条链静默失效（docs/753）。
    return tuple(asset_dir_candidates(ROOT))


def _asset_root(adir):
    """资产目录的**物理**绝对路径（按 `_asset_bases()` 顺序取第一个存在的），没有则 None。

    R42-F1：URL 口径定为「**资产相对**」——`/<资产>/<资产内相对路径>`，物理根只是实现细节。
    所有 `ROOT/<资产>` 的旧拼法都得换成这里，否则资产一搬家（2026-12-03 搬进
    `rigcheck-assets/`）就整条链静默失效：`isdir` 为假 → 返回空 → 前端读成「这资产没图」。
    """
    if not adir:
        return None
    for b in _asset_bases():
        d = os.path.normpath(os.path.join(b, adir))
        if os.path.isdir(d):
            return os.path.abspath(d)
    return None


def _asset_rel_url(adir, rel):
    """资产内相对路径 → 可直接给 <img src> 的 URL（口径见 `_asset_root`）。

    rel 一律**不含**资产名前缀（= `asset.json.refs` 的写法），拼前缀只在这里做一次。
    """
    return "/" + quote(f"{adir}/{str(rel).replace(os.sep, '/').lstrip('/')}")


# 参考图 views 的槽位目录：先认新名（三视图输入源），再退旧名（views / 整件三视图）——
# 旧名的资产还没迁完（docs/138 v2）。
_VIEW_SLOTS = ("三视图输入源", "views", "整件三视图")

# 槽位内的图片扩展名（R42-F2 补搬时暴露）：原实现只认 `{role}.png`，而
# 碧蓝航线-独角兽 的三视图是 .jpg（front/back/left 全是 jpg）——搬到位也解析不出来，
# 对照视图静默给空。refimgs 侧走的是「按角色词识别 + 任意扩展名」，这里与之对齐。
_VIEW_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _compare_views(aroot, adir, outfit_req, rel):
    """对照闸要并排的参考图 views（R38-F31 后端侧）：返回 [{role, url}]。

    为什么单拎出来：这段决定「对照时并排的是哪套衣服的立绘」，三档回退
    （显式 outfit → 请求路径首段 → 资产根）与「服装层命中即停、不混主立绘」
    全是易错分支，而它原先埋在 HTTP 处理器里——只能真跑一遍 blender 渲图才碰得到，
    F31 的前端缓存键正是踩在「同一 obj 不同 outfit 解析出不同 views」这个前提上。
    抽出来后可用假目录单测，不必等 blender。

    aroot = 资产物理根（`_asset_root` 的结果，可能为 ""）。
    """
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
    """登记件 → 绝对路径，跨资产物理根解析（账本搬家 0c4ef6d 收口漏网：_whitelist_obj
    原先只拼 ROOT/<资产>/，资产搬进 rigcheck-assets/ 后 3D 直显与 src_sha 全部落空）。
    顺序 = 主仓根 → rigcheck-assets → rigcheck-dist，与 status_scan.scan_tree 枢纽合并同名优先序一致。"""
    for base in _asset_bases():
        cand = os.path.normpath(os.path.join(base, adir, rel))
        if os.path.isfile(cand):
            return cand
    return None


def _src_sha(fp):
    """源件 sha256 前 16 位（生成侧字节凭据）。同 _RAW_JSON_CACHE 口径：mtime 变即失效。"""
    try:
        st = os.stat(fp)
        hit = _SRC_SHA_CACHE.get(fp)
        if hit and (hit[0], hit[1]) == (st.st_mtime_ns, st.st_size):
            return hit[2]
        h = hashlib.sha256()
        with open(fp, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        sha = h.hexdigest()[:16]
        _SRC_SHA_CACHE[fp] = (st.st_mtime_ns, st.st_size, sha)
        return sha
    except OSError:
        return None


def _multipart_for(pdir, name):
    """变体 → multipart 读数摘要（docs/751：分件预期 tab 的逐件 UV/贴图块数据源）。

    文件名契约与 docs/751 落盘约定一致：`<read_stem>_multipart.json`（GLB）/
    `<read_stem>_obj_multipart.json`（OBJ），read_stem 与变体读数 `<stem>_parts.json`
    同 stem 规则（variant_readout_stem，含重名格式后缀）。只回读侧要组装的字段
    （summary/verdict/codes/l0/parts），全量读数不进 partmap 响应——parts 逐件行由
    前端按 `file` 字段经 cachedJson 懒加载（分件预期 tab 本来就是这个口径）。
    """
    stem = os.path.splitext(os.path.basename(str(name)))[0]
    ext = os.path.splitext(str(name))[1].lower()
    # 候选按扩展名对齐：OBJ 变体先试 _obj_multipart.json，GLB 先试 _multipart.json。
    # 同名 stem 两契约文件并存时（v1.obj + v1.glb 都跑过），错序会让 OBJ 变体
    # 挂上 GLB 读数（2026-12-04 实测：verdict 串成 GLB 的 DRAWCALL_BAD）。
    cands = (("_obj_multipart.json", "_multipart.json") if ext == ".obj"
             else ("_multipart.json", "_obj_multipart.json"))
    for suffix in cands:
        fp = os.path.join(pdir, stem + suffix)
        if not os.path.isfile(fp):
            continue
        try:
            d = _load_json_checked(fp)
        except Exception:
            return {"broken": True, "json": "/_rigcheck/reports/part/" + os.path.basename(pdir)
                    + "/" + stem + suffix}
        if ext == ".obj":
            d.setdefault("format", "obj")
        return {"file": d.get("file"), "rev": d.get("rev"), "verdict": d.get("verdict_code"),
                "codes": d.get("codes"), "format": d.get("format"),
                "l0": d.get("l0"), "summary": d.get("summary"), "parts": d.get("parts") or [],
                "json": "/_rigcheck/reports/part/" + os.path.basename(pdir) + "/" + stem + suffix}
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
    dups, inner = duplicate_variant_scope(rec)   # 多服饰/同源子目录重名：读数不能互相覆盖（docs/714、715 B4）
    for md in rec.get("model_dirs") or []:
        # R38-F61：同 stem 双格式（v1.obj+v1.glb）读数名带格式标记，读侧按同规则拼，与写侧对称
        _stem_exts: dict[str, set[str]] = {}
        for _n in (md.get("objs") or []) + (md.get("glbs") or []):
            _s = os.path.splitext(os.path.basename(str(_n).replace("\\", "/")))[0]
            _stem_exts.setdefault(_s, set()).add(os.path.splitext(str(_n).replace("\\", "/"))[1].lower())
        # R27（docs/704）：GLB 变体也进变体页；objs/glbs 同契约（相对 md 的路径）。
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            # v3：清单现记相对 md 的路径（可能含子层，如 智能网格/x.obj）。
            # 读数文件名契约是 <件名>_parts.json 不带子层 → stem 取 basename。
            base_stem = os.path.splitext(os.path.basename(n))[0]
            inner_dup = base_stem in inner.get(md["dir"], set())
            read_stem = variant_readout_stem(md["dir"], n, base_stem in dups, inner_dup)
            if len(_stem_exts.get(base_stem, set())) > 1:
                read_stem = f"{read_stem}{os.path.splitext(str(n).replace(chr(92), '/'))[1].lower()}"
            md_rel = str(md["dir"]).replace("\\", "/")
            prefix = md_rel[len(adir) + 1:] if md_rel.startswith(adir + "/") else md_rel
            # 重名件用「资产相对路径」做唯一名，前端把 name 原样回传给 obj-three/render-variant；
            # _whitelist_obj 同时认这种写法（docs/714）。
            name = f"{prefix}/{n}" if (base_stem in dups or inner_dup) else n
            e = {"name": name, "dir": md["dir"], "registered": False,
                 "format": os.path.splitext(n)[1].lower().lstrip("."),
                 "url_md": "/" + quote(md["dir"] + "/" + n),
                 "src_sha": _src_sha(_asset_file("", os.path.join(md["dir"], n)) or "")}
            jp = os.path.join(pdir, read_stem + "_parts.json")
            if os.path.isfile(jp):
                try:
                    r = _load_json_checked(jp)
                    parts = r.get("parts") or []
                    e.update(registered=True, raw_components=r.get("raw_components"),
                             verts=r.get("verts"), faces=r.get("faces"),
                             n_parts=len(parts),
                             n_suspect=sum(1 for p in parts if p.get("suspect")),
                             json="/_rigcheck/reports/part/" + adir + "/" + os.path.basename(jp))
                except Exception:
                    e["broken"] = True
            stems[read_stem] = e
    out["variants"] = sorted(stems.values(), key=lambda x: x["name"])
    # 原生多部件件（tripo_part_N 既成事实）的 multipart 逐件 UV/贴图读数按 stem 挂到变体
    # （2026-12-04，docs/751 分件预期 tab 的 join 数据源）。**独立键 multipart**，不动
    # parts[]（白模 part_peek 口径）——两套判词体系别混，前端 join 逻辑见 js/multipart_join.js。
    for e in out["variants"]:
        mp = _multipart_for(pdir, e["name"])
        if mp:
            e["multipart"] = mp
    # 选版线索（docs/717）：variant_scan.py 已落的聚合读数，原样透传——页面不现算、不现判。
    sp = os.path.join(pdir, "_selection.json")
    if os.path.isfile(sp):
        try:
            out["selection"] = _load_json_checked(sp)
        except Exception as e:  # noqa: BLE001
            # 2026-12-06（docs/1040）：拆前 `pass` → selection 保持 None，前端把
            # 「读数坏了」画成「无选版读数——先跑 variant_scan.py」，等于让人重跑一遍
            # 覆盖掉坏件，而坏在哪一句都看不到。
            out["selection_error"] = f"_selection.json 解析失败（{type(e).__name__}: {e}）"
    for fp in sorted(glob.glob(os.path.join(pdir, "_diff_*.json"))):
        try:
            d = _load_json_checked(fp)
            out["diffs"].append({
                "file": "/_rigcheck/reports/part/" + adir + "/" + os.path.basename(fp),
                "a": d.get("a"), "b": d.get("b"), "axes_swapped": d.get("axes_swapped"),
                "same_topology": d.get("same_topology"),
                "worse_keys": [m["key"] for m in d.get("metrics", []) if m.get("worse")]})
        except Exception as e:  # noqa: BLE001
            # 坏 Δ 也必须占一行：拆前直接丢弃，页面上「少一组对比」与「本来就只有几组」
            # 同形——恰恰是「这一版更差」的证据没了。前端见 broken 会画 ⚠ 打不开。
            out["diffs"].append({
                "file": "/_rigcheck/reports/part/" + adir + "/" + os.path.basename(fp),
                "broken": True, "why": f"{type(e).__name__}: {e}"})
    # part_color PNG：只认 E1e 的 <tag>_meta.json（in 字段对上本资产 obj）。
    # 旧图（honami_parts 等无 meta）不关联——142 D5：页面给复制命令按需重渲，不猜名。
    # 归属口径 = **输出目录名 `<资产>_parts`**（AGENTS「目录即归属」惯例；meta.in 只是裸文件名，
    # 拷贝同名件会跨资产误关联——2026-11-30 模拟新用户实测 pngs 混入真丛雨图）。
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
                out["pngs"].append({"in": m["in"], "tag": m.get("tag"),
                                    "total_parts": m.get("total_parts"),
                                    "dir": "/_rigcheck/" + rel + "/",
                                    "pngs": m.get("pngs") or []})
        except Exception:
            pass
    return out


def _glb_bbox(fp):
    """GLB 全部 POSITION accessor 的联合包围盒（min/max 三元组），纯 stdlib 只读 JSON chunk。
    用途：UV 热区投影到正视图——shot_turnaround 按 mesh bbox 取景，只有同一口径才能把
    center_xyz_m 落到图上正确位置。节点变换不读（交付 GLB 的 mesh 节点多为单位阵；读错
    比不读更糟，故缺变换时只取 accessor 原始范围并在 hot_view.scale_note 里披露）。
    返回 (lo, hi) 或 None。open 一律 with、解码 replace，沿用 _glb_skins 口径。"""
    try:
        with open(fp, "rb") as f:
            if f.read(4) != b"glTF":
                return None
            f.read(8)
            clen, ctype = struct.unpack("<II", f.read(8))
            if ctype != 0x4E4F534A or clen > 200_000_000:
                return None
            doc = json.loads(f.read(clen).decode("utf-8", "replace"))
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
    """按 stem 找交付 GLB：资产根直属 → asset.json 的 files.glb / outfits[].glb 指针。
    交付 GLB 多在「校服/绑定工作区（tripo-p2.0）/」这类深层目录（asset.json 指针带完整
    资产相对路径），只认根直属会让绝大多数件的热区投影静默失效（2026-12-04 芳乃实测）。"""
    hit = _asset_file(adir, stem + ".glb")
    if hit:
        return hit
    try:
        rec = _status_asset(adir) or {}
        aj = _asset_file(adir, "asset.json")
        if not aj:
            return None
        with open(aj, encoding="utf-8") as f:
            d = json.load(f)
        files = d.get("files") or {}
        cands = [files.get("glb")]
        cands += [(o or {}).get("glb") for o in (files.get("outfits") or {}).values()]
        for rel in cands:
            if not rel or os.path.splitext(os.path.basename(str(rel)))[0].lower() != stem.lower():
                continue
            norm = str(rel).replace("\\", "/")
            # 指针可能是「资产/子目录/件.glb」或纯资产内相对路径；两种都试
            if norm.startswith(adir + "/"):
                sub = norm[len(adir) + 1:]
            else:
                sub = norm
            found = _asset_file(adir, sub)
            if found:
                return found
    except Exception:
        pass
    return None


def _find_asset_glb_norm(adir, stem):
    """资产根 glob 兜底：读数 stem 可能是历史生成版本名（连字符/大小写/`*_rigged` 变体），
    交付件后来改名。按归一化 stem 找同件（芳乃 4k/4K 实测），绝不拿别的服装/别的版本冒充。
    返回 (path, matched) 或 (None, None)。matched: "norm"=归一化命中 / "rigged"=改名为 *_rigged。
    """
    norm = lambda s: re.sub(r"[-_]", "", s).lower()
    for base in _asset_bases():
        root = os.path.join(base, adir)
        if not os.path.isdir(root):
            continue
        for fp in glob.glob(os.path.join(root, "**", "*.glb"), recursive=True):
            b = os.path.splitext(os.path.basename(fp))[0]
            if norm(b) == norm(stem):
                return fp, "norm"
            if norm(b) == norm(stem + "_rigged"):
                return fp, "rigged"
    return None, None


def _uv_hot_view(adir, stem, hot):
    """热区投影到标准正视图：给出底图 URL + 每个点的屏幕百分比坐标与身高带。
    没有底图 / GLB / bbox / facing sidecar 时返回 None——定位页退回原 2D 身高带，不空挂。

    投影口径（2026-12-04 facing-aware，docs/754 §二课题收口）：
    底图由 shot_turnaround.py 渲，正交相机放在 facing 侧朝内看、按 bbox 最长边×1.15 取景；
    center_xyz_m 是 glTF Y-up 世界坐标（与 _glb_bbox 同空间）。屏幕横轴按逐件 facing 选：
      facing  屏幕横轴   镜像系数（px = 50 + mirror × (u - ctr)/half × 50）
      +Z      x          +1
      -Z      x          -1
      +X      z          -1
      -X      z          +1
    镜像由 v×u 右手叉积推出（u=+Y，v=正面视向量）；底图正面必须朝内、上向 +Y，
    这是 shot_turnaround.py 相机 to_track_quat("-Z","Y") 的既有行为。
    必须有 facing sidecar（shot_turnaround 落盘的 <stem>_facing.json）才投影——没有就退回
    身高带，不猜默认轴（docs/754：独角兽 +X 硬套 x/y 会横轴错位）。scale_note 披露两处
    近似（节点变换未读 / facing sidecar 缺失时退回），避免图看着准就当尺子用。"""
    front = os.path.join(REPORTS, "shots_" + stem, stem + "_front.png")
    if not os.path.isfile(front):
        return None
    sidecar = os.path.join(REPORTS, "shots_" + stem, stem + "_facing.json")
    try:
        with open(sidecar, encoding="utf-8") as f:
            face = json.load(f)
    except Exception:
        return None
    # blender front_dir（+X/-X/+Y/-Y，z 恒 0）→ glTF 投影参数（横轴下标 + 镜像系数）。
    # 推导（glTF Y-up，相机在 facing 侧朝内看，v=相机视向，屏幕右 r=v×u，u=+Y；
    # blender 与 glTF 绕 X 旋转互换 y/z，x 同向）：
    #   blender +Y(=glTF -Z)：v=(0,0,1) r=(-1,0,0) → 投影 x、mirror=-1
    #   blender -Y(=glTF +Z)：v=(0,0,-1) r=(1,0,0) → 投影 x、mirror=+1
    #   blender +X(=glTF +X)：v=(-1,0,0) r=(0,0,-1) → 投影 z、mirror=-1
    #   blender -X(=glTF -X)：v=(1,0,0) r=(0,0,1) → 投影 z、mirror=+1
    # 存量 5 件里 blender +Y（丛雨/茉子/芦花 = glTF -Z）旧代码无镜像=错向；本表已纠。
    fd = face.get("front_dir") or [0, 0]
    fx, fy = float(fd[0]), float(fd[1])
    proj = {(0, 1): (0, -1), (0, -1): (0, 1), (1, 0): (2, -1), (-1, 0): (2, 1)}.get((int(fx), int(fy)))
    if not proj:
        return None
    ui, mirror = proj
    glb = _find_asset_glb(adir, stem)
    if not glb:
        # 交付件改名/历史版本 stem 兜底（_uv_mesh 同源逻辑，见 _find_asset_glb_norm）。
        glb, _ = _find_asset_glb_norm(adir, stem)
    if not glb:
        return None
    box = _glb_bbox(glb)
    if not box:
        return None
    lo, hi = box
    # 正交取景：中心 = bbox 中点，半幅 = max(span_x, span_y) / 2 * 1.15（glTF Y-up）
    # 半幅口径与 facing 解耦：仍取 x/y 最长边。face=±X 时画面横轴换 z，但 z 跨度 ≤ x/y 跨度，
    # 按 x/y 取景只会更宽松（多留白不裁边），保持与 shot_turnaround ortho_for 同族。
    ctr = [(lo[k] + hi[k]) / 2 for k in range(3)]
    half = max(hi[0] - lo[0], hi[1] - lo[1], 1e-6) / 2 * 1.15
    pts = []
    for h in hot or []:
        xyz = h.get("center_xyz_m") or [0, 0, 0]
        if len(xyz) < 2:
            continue
        # 屏幕 0~100%：px 由 facing 选轴（ui）+ mirror 定；py 向上为正 → 屏幕 y 翻转
        u = float(xyz[ui]) - ctr[ui]
        px = 50 + mirror * u / half * 50
        py = 50 - (float(xyz[1]) - ctr[1]) / half * 50
        pts.append({"px": round(px, 1), "py": round(py, 1),
                    "xyz": xyz, "px_per_m": h.get("px_per_m"), "area_pct": h.get("area_pct")})
    src = face.get("source") or ""
    return {"front": "/_rigcheck/reports/shots_" + stem + "/" + stem + "_front.png",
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
    """把 `...-v4_2K` / `...-v4-uv` / `...-v4-4k` 归一成同一版本键，避免把别版贴图贴错件。"""
    s = os.path.splitext(os.path.basename(str(name or "")))[0].lower()
    s = re.sub(r"[_-](basecolor|base_color|albedo|diffuse|normal|metallic|roughness)$", "", s)
    s = re.sub(r"[_-](uv|pbr)$", "", s)
    s = re.sub(r"[_-](2k|4k|8k)$", "", s)
    return s


def _uv_pbr_maps(adir, stem):
    """同源 PBR 散图定位（2026-12-06）：只返回与当前件同版本键的四张图 URL，不改盘。

    为什么按文件名找：2K PBR 的 GLB 在 `贴图生成（2Kpbr）`，旁边四张 jpg 才是完整
    BaseColor/Normal/Roughness/Metallic；JSON 读数只记 `images=3`，前端拿不到槽位。
    按 `(目录, 件stem)` 分组，要求版本键完全相等；4K 目录里现存的是旧「居家服」件，
    不能因为都叫 v4 就把它的图贴到私服上。没有完整同版本组时返回 None，前端保持白模。
    """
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
        cand_res = re.search(r"(2k|4k|8k)", cand_stem.lower())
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
    missing = [s for s in ("basecolor", "normal", "roughness", "metallic") if s not in slots]
    return {
        "stem": cand_stem,
        "folder": repo_rel(dirpath),
        "res": (re.search(r"(2k|4k|8k)", cand_stem.lower()).group(1).upper()
                if re.search(r"(2k|4k|8k)", cand_stem.lower()) else ""),
        "slots": {k: _asset_rel_url(adir, os.path.relpath(v, root)) for k, v in slots.items()},
        "complete": not missing,
        "missing": missing,
    }


def _uv_glb_for(adir, stem):
    """(adir, stem) → (glb, matched)，带进程内解析缓存。

    `_find_asset_glb_norm()` 在芳乃私服实测 0.58s/次：它每次递归 glob 整个资产树。
    解析结果按 (adir, stem) 缓存；命中时只 stat 缓存路径确认还在。缺件结果只缓存 15s，
    避免「服务先起、随后导出 GLB」后一直看不到。
    """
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
        # 读数记的是「当时喂给 glb_uv_peek 的输入名」，交付件可能后来改名为 *_rigged.glb，
        # 或大小写/连字符写法不同（芳乃 4k / 4K 实测）。按归一化 stem 兜底找同件，
        # 并把匹配方式回给前端披露——绝不拿别的服装/别的版本冒充同源几何。
        glb, matched = _find_asset_glb_norm(adir, stem)
    with _UV_CACHE_LOCK:
        _UV_GLB_CACHE[key] = (glb, matched, now)
    return glb, matched


def _uv_mesh(adir, stem):
    """判读件的精简几何（three 直吃）：POSITION + TEXCOORD_0 + indices + bbox。

    2026-12-04：UV 判读页此前只有三问数字与一张 2D 岛分色图，能定位身体部位的 three
    在「变体」页的 OBJ 白模里，两边不同源、要人脑对接。这里让判读页直接渲染**当前选中
    的交付 GLB**（pygltflib 不用，复用 glbchunk 纯 stdlib），岛分色图当纹理贴上 UV ——
    3D 热力图与 2D 分色图同源同色，也不再绕 OBJ 生成源冒充交付件。

    只读属性，不改盘上文件；顶点上限保护，避免超大件把浏览器 WebGL 拖死。
    2026-12-06：附带可选 `pbr`（同版本四张散图 URL），供前端 3D 贴图；没有就保持白模。
    node 变换同样不读（与 _glb_bbox / _uv_hot_view 同口径），bbox 只用于归一化取景。
    """
    MAX_VERTS = 120_000
    glb, matched = _uv_glb_for(adir, stem)
    if not glb:
        return {"error": f"找不到 {stem}.glb（资产根 / asset.json 指针 / 归一化改名都没有）；"
                         "读数仍有效，几何视图跳过"}
    try:
        import glbchunk
        doc, binb = glbchunk.load(glb)
        accs = doc.get("accessors") or []
        positions, uvs, indices = [], [], []
        vbase = 0
        for m in doc.get("meshes") or []:
            for pr in m.get("primitives") or []:
                attrs = pr.get("attributes") or {}
                pi, ti = attrs.get("POSITION"), attrs.get("TEXCOORD_0")
                if pi is None or ti is None or pi >= len(accs) or ti >= len(accs):
                    continue
                if vbase >= MAX_VERTS:
                    break
                prows = glbchunk.read_accessor(doc, binb, pi)
                urows = glbchunk.read_accessor(doc, binb, ti)
                if not prows or not urows:
                    continue
                n = min(len(prows), len(urows), MAX_VERTS - vbase)
                ii = pr.get("indices")
                irows = (glbchunk.read_accessor(doc, binb, ii)
                         if ii is not None and ii < len(accs) else None)
                if not irows:
                    irows = [[k] for k in range(n)]
                for row in prows[:n]:
                    positions.extend(float(v) for v in row[:3])
                for row in urows[:n]:
                    uvs.extend(float(v) for v in row[:2])
                for row in irows:
                    if row and 0 <= int(row[0]) < n:
                        indices.append(int(row[0]) + vbase)
                vbase += n
        if not positions:
            return {"error": "GLB 没有可读的 POSITION/TEXCOORD_0（可能是无 UV 白模）"}
        lo = [min(positions[k::3]) for k in range(3)]
        hi = [max(positions[k::3]) for k in range(3)]
        out = {"stem": stem, "source": repo_rel(glb), "match": matched,
               "positions": positions, "uvs": uvs, "indices": indices, "bbox": [lo, hi],
               "vertices": vbase, "triangles": len(indices) // 3,
               "truncated": vbase >= MAX_VERTS}
        # 2026-12-06：生成源 GLB 本身 textures=0，但同源 2K PBR 四张散图已在盘。
        # 只把同版本键的图给前端做 3D 贴图；前端不从文件名自己猜，避免贴错件。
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
    """把 4MB 级 float/int JSON 压成 1.7MB 级 base64；字段名显式带 encoding，旧前端不受影响。"""
    d = dict(out)
    d["encoding"] = "f32b64"
    d["positions_b64"] = _b64_f32(d.pop("positions", []))
    d["uvs_b64"] = _b64_f32(d.pop("uvs", []))
    d["indices_b64"] = _b64_u32(d.pop("indices", []))
    return d


def _uv_mesh_body(adir, stem, compact=False):
    """/api/uvmesh 的字节出口：同源 GLB 只解析/序列化一次，直通 Content-Length。

    `_uv_mesh()` 返回 dict 供脚本（uvmap_backfill）直调；浏览器每次拿 4MB 级 JSON，
    命中时连 json.dumps 都不做。失效键 = GLB 的 (mtime_ns, size, ino)；带 PBR 的条目
    再叠一层 PBR 目录 mtime（同目录新增/删除散图会让缩略图列表过期）。
    `compact=True` 时 positions/uvs/indices 改走小端 Float32/Uint32 + base64，
    只给判读页 three 用；旧客户端不传 compact 仍拿原数组形状。
    """
    glb, _ = _uv_glb_for(adir, stem)
    if not glb:
        return json.dumps(_uv_mesh(adir, stem), ensure_ascii=False).encode("utf-8")
    try:
        st = os.stat(glb)
        sig = (st.st_mtime_ns, st.st_size, getattr(st, "st_ino", 0))
    except OSError:
        return json.dumps(_uv_mesh(adir, stem), ensure_ascii=False).encode("utf-8")

    key = (adir, stem, bool(compact))
    now = time.time()
    with _UV_CACHE_LOCK:
        hit = _UV_MESH_CACHE.get(key)
    if hit and hit[0] == glb and hit[1] == sig:
        pbr_dir, pbr_sig, built_at, body = hit[2], hit[3], hit[4], hit[5]
        fresh = False
        if pbr_dir:
            try:
                fresh = os.stat(pbr_dir).st_mtime_ns == pbr_sig
            except OSError:
                fresh = False
        elif now - built_at < 30:       # 无 PBR 的件：30s 内也不重扫贴图目录
            fresh = True
        if fresh:
            with _UV_CACHE_LOCK:
                _UV_MESH_CACHE.move_to_end(key)
            return body

    out = _uv_mesh(adir, stem)
    if compact and "error" not in out:
        out = _compact_uv_mesh(out)
    body = json.dumps(out, ensure_ascii=False).encode("utf-8")
    if "error" in out:                 # 坏件不缓存：修好 GLB 后下一请求要能重试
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
        _UV_MESH_CACHE[key] = (glb, sig, pbr_dir, pbr_sig, now, body)
        _UV_MESH_CACHE.move_to_end(key)
        while len(_UV_MESH_CACHE) > _UV_MESH_MAX_ENTRIES:
            _UV_MESH_CACHE.popitem(last=False)
    return body


def _thumb_bytes(fp, width=480):
    """参考图 → WebP 缩略图字节；按 (源路径, 宽, mtime_ns, size) 做 LRU。

    参考图页原来直接吃 2K/4K 原图，CSS 只显示 170px 高；服务端 480px 宽足够 2x 屏，
    WebP 质量 82 通常只剩原图的 1/10 左右。Pillow 不可用时返回 None，端点回 500，
    前端 `<img>` 走 onerror，不静默换回原图。
    """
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
    """读数 uvmap 空但同 stem 的 PNG 在盘 → 补登记路径（reports 是生成物不进库，只能在
    读侧兜底；改 JSON 会被下次重跑冲掉，2026-12-04 芳乃实测）。返回新 c，不改源文件。"""
    if c.get("uvmap"):
        return c
    stem = base[:-5] if base.lower().endswith(".json") else base
    if stem.lower().endswith("_uv"):            # 读数名 <件>_uv.json → 图名 <件>_uvmap.png
        stem = stem[:-3]
    png = stem + "_uvmap.png"
    if not os.path.isfile(os.path.join(REPORTS, "uv", adir, png)):
        return c
    return {**c, "uvmap": "_rigcheck/reports/uv/" + adir + "/" + png,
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
    # 12-04：每条读数带 outfit 水印。前端按顶栏服装过滤，不再拿 mtime 前 3 份
    # 当「版本 1/2/3」——真树三份面积预算分别是居家服/校服/私服，旧口径必挂错。
    idx = _outfit_index(_status_asset(adir) or {})
    udir = os.path.join(REPORTS, "uv", adir)
    skipped = []   # 坏读数（2026-12-06，docs/1038）：全坏时 error 要说出来，别让页面显示「没有读数」
    for fp in sorted(glob.glob(os.path.join(udir, "*.json")), key=os.path.getmtime, reverse=True):
        try:
            c = _load_json_checked(fp)
            base = os.path.basename(fp)
            if c.get("tool") == "uv_area_budget.py":
                # UV 面积预算（OBJ 源连通壳 + texel density，选版给用户看的图）单独出字段——
                # 它带 rev=1，旧版会经 UV 页 !!rev 判据混进 GLB 三问表出全 — 垃圾行（2026-12-03 实锤）。
                # jsonpath 无前导斜杠（同 glb_uv_peek 的 uvmap 字段风格），JS 侧 "/"+path 推同目录 PNG。
                out["area_budgets"].append(_stamp_outfit(idx, {
                    **c,
                    "jsonpath": "_rigcheck/reports/uv/" + adir + "/" + base,
                    "mtime": os.path.getmtime(fp)}, "file", base))
            else:
                # GLB/OBJ 三问读数：默认 file 用 JSON 路径，读数自带的输入件名 file 可覆盖
                # （uv.js 按输入件名匹配指针件，B4 归口契约）。
                c = _uv_map_fallback(adir, base, c)
                # 热区正视图投影：只在 GLB 件 + 有热区时算（OBJ 源无 world 坐标/无标准三视图）
                if str(c.get("file", "")).lower().endswith(".glb") and c.get("worst_islands_world"):
                    hv = _uv_hot_view(adir, os.path.splitext(str(c["file"]).split("/")[-1])[0],
                                      c["worst_islands_world"])
                    if hv:
                        c = {**c, "hot_view": hv}
                out["reports"].append(_stamp_outfit(idx, {
                    "file": "/_rigcheck/reports/uv/" + adir + "/" + base,
                    "mtime": os.path.getmtime(fp), **c}, "file", base))
        except Exception as e:                 # 单份坏读数不该带走整页，但要留痕（别静默）
            print(f"[uv] 读数跳过 {fp}: {e}", file=sys.stderr)
            skipped.append(os.path.basename(fp))
    if skipped and not out["reports"]:
        out["error"] = (f"{len(skipped)} 份 UV 读数全部解析失败（如 {skipped[0]}）"
                        "——不是「本资产没有 UV 读数」，修好或删掉重导")
    # 夹具三问读数（env 未设时为空）：放最后，mtime 给最大值免得被排序挤到不可见
    for c in _fixture_uv(adir):
        out["reports"].append(_stamp_outfit(idx, {
            "file": c.get("file") or adir, "mtime": 2 ** 31 - 1, "fixture": True, **c},
            "file", str(c.get("file") or adir)))
    return out


def _texreports(adir):
    """贴图/材质结构读数（docs/210 第一刀产物），与 _uvreports 同构。
    读 reports/texture/<资产>/*.json —— 由 glb_texture_peek.py --json 产出。
    """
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
                "file": "/_rigcheck/reports/texture/" + adir + "/" + base,
                "mtime": os.path.getmtime(fp), **_load_json_checked(fp)}, "file", base))
        except Exception as e:  # noqa: BLE001
            # 同一个病（docs/1038）：静默 skip 让「读数坏了」与「没有读数」同形
            print(f"[texture] 读数跳过 {fp}: {e}", file=sys.stderr)
            skipped.append(os.path.basename(fp))
    if skipped and not out["reports"]:
        out["error"] = (f"{len(skipped)} 份贴图读数全部解析失败（如 {skipped[0]}）"
                        "——不是「本资产没有贴图读数」，修好或删掉重导")
    return out


# ── POST 端点处理体（12-05 从 _do_POST_inner 375 行切出的 8 块）─────────────
# 每块是独立的一段「读 req → 做事 → h._json()」，由 _POST_ROUTES 派发。
# 整段只碰 h._json 这一个 self 成员，所以能用假请求对象直接驱动（见 TestViewerPostEndpoints）。

def _post_ref_art(h, req):
    """/api/ref-art 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
    adir, path = req.get("dir", ""), req.get("path", "")
    rel_in = req.get("rel", "")     # 仓库内相对路径（推测图晋升），优先于外部 path
    role = req.get("role", "art")
    outfit = (req.get("outfit") or "").strip()
    _bad = _path_component_ok(adir, "dir", 80)   # E7/P1 同类：isdir 挡不住 ../existing
    if not _bad:
        _bad = _path_component_ok(outfit, "outfit")
    if _bad:
        return h._json({"error": _bad}, 400)
    root = _asset_root(adir)     # R42-F1：资产住 rigcheck-assets/ 时旧判据必假
    if root is None or adir.startswith(("_", "docs", "reports")):
        return h._json({"error": f"资产目录不存在: {adir}"}, 400)
    # 源文件：外部绝对 path 优先；否则仓库内 rel（晋升推测图）。两条入口的边界不同，
    # 单源在 _ref_art_src（R38-F4）：path 允许本机绝对路径，rel 必须在该资产目录内。
    src, _src_err = _ref_art_src(adir, path, rel_in)
    if _src_err:
        return h._json({"error": _src_err}, 400)
    if not src.lower().endswith(IMG_EXT):
        return h._json({"error": f"源图片格式不支持（只收 {'/'.join(IMG_EXT)}）: {src}"}, 400)
    # 落点计算单源在 ref_art_dest（纯函数，R42-F1）：物理根 + 新槽位名 + refs 键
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
            # 原子写（155）：与 status.json 同口径 tmp+os.replace。写一半断电/被杀
            # 曾会留半截 asset.json → 8 处读侧 except 静默降级成「资产无立绘」。
            # R38-F1：本服务是 ThreadingHTTPServer，固定 ".tmp" 会被并发请求互踩
            # （实测 397 次 PermissionError）⇒ tmp 必须带 pid+uuid。
            tmp = f"{ap}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(aj, f, ensure_ascii=False, indent=2)
            os.replace(tmp, ap)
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
                                       f"手工登记: python _rigcheck\\manifest.py --asset {adir} {refview} --out {adir}\\asset.json"})
    return h._json({"ok": True, "rel": rel, "role": role, "outfit": outfit, "registered": False,
                       "note": f"图片已拷入 {adir}/{sub.replace('/', '')}/（该资产暂无 asset.json，refs 未落盘）；"
                               f"建 asset.json 后补 refs.{'outfits.' + outfit + '.' if outfit else ''}{'character_art' if role == 'art' else 'views.' + role} = {rel}"})


def _post_verdict(h, req):
    """/api/verdict 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
    out, code = _s35_apply_verdict(req.get("dir", ""), req.get("outfit", ""),
                                   req.get("id", ""), req.get("state", ""),
                                   req.get("note", ""))
    return h._json(out, code)


def _post_s35_utilization(h, req):
    """/api/s35-utilization：把 Tripo 网页版 Utilization 读数记进 utilization 行，置 pass。"""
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
        tmp = f"{fp}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cj, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, fp)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return h._json({"error": f"写回失败: {e}"}, 500)
        rows = [c for c in cj["checks"] if isinstance(c, dict)]
        return h._json({"ok": True, "id": "utilization", "status": "pass",
                        "value": value, "passed": sum(1 for c in rows if c.get("status") == "pass"),
                        "total": len(rows), "file": repo_rel(fp)}), 200


def _post_s35_pbr_scan(h, req):
    """/api/s35-pbr-scan：扫当前服装目录下的 PBR 散图；只报文件存在性，不冒充 GLB 槽位。"""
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
    """/api/analyze 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
    path = str(resolve(req.get("path", "")) or "")
    if not os.path.isfile(path):
        return h._json({"error": f"文件不存在: {path}"}, 400)
    # 只收 intake_watch 能解析的模型格式（R160：此前任意本机文件都会被当资产喂给分析器）
    if not path.lower().endswith((".glb", ".obj", ".zip", ".fbx")):
        return h._json({"error": "analyze 只收 .glb/.obj/.zip/.fbx"}, 400)
    try:
        r = _run([PY, os.path.join(HERE, "intake_watch.py"), "--file", path], 300)
    except subprocess.TimeoutExpired:
        return h._json({"error": "intake 分析超时(>300s)被终止"}, 504)
    if r.returncode != 0:
        # 156 遗留1：此前 traceback 文本被当正经报告回给前端展示
        text = "\n".join((r.stdout + r.stderr).strip().splitlines()[-80:])
        return h._json({"error": f"intake_watch 失败(rc={r.returncode})", "report": text}, 500)
    text = "\n".join((r.stdout + r.stderr).strip().splitlines()[-80:])   # 前端只看尾部
    return h._json({"report": text or "(无输出)",
                       "report_files": sorted(glob.glob(os.path.join(REPORTS, "intake", "*.txt")), key=os.path.getmtime)[-3:]})


def _post_new_asset(h, req):
    """/api/new-asset 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
    name = (req.get("name") or "").strip()
    series = (req.get("series") or "").strip()
    outfit = (req.get("outfit") or "").strip()
    target = (req.get("target") or "").strip()     # E7：计划块（目标精度/拓扑）
    fmt = (req.get("format") or "").strip()        # E7：导出格式（登记用）
    multi = bool(req.get("multi"))                 # E7：多服饰声明
    plan = (req.get("plan") or "").strip()         # E7：自由备注
    argv = [PY, os.path.join(HERE, "new_asset.py"), name]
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
            # 建成功 → 让 status 缓存过期，前端切资产时 /api/status?force=1 立刻见新目录
            # R160：此前 except/pass 吞掉刷新失败，建了资产却看不到且无日志——至少回 status_refresh 标志
            status_refresh = False
            try:
                sr = _run([PY, os.path.join(HERE, "run.py"), "status", ROOT], 120)
                status_refresh = sr.returncode == 0
                if not status_refresh:
                    _oplog("new-asset status refresh FAILED rc=%d", sr.returncode)
            except Exception as e:
                _oplog("new-asset status refresh ERROR %s", e)
            # 即使 status 刷新失败也要清派生缓存：留着旧的目录表只会继续错判归属
            _invalidate_status_derived()
    except subprocess.TimeoutExpired:
        return h._json({"error": "建资产超时(>60s)"}, 504)
    return h._json({"ok": True, "dir": name, "status_refresh": status_refresh,
                       "log": "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])})


def _post_render_variant(h, req):
    """/api/render-variant 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
    adir, rel = req.get("dir", ""), req.get("obj", "")
    err = _asset_dir_ok(adir)
    if err:
        return h._json({"error": f"非法资产目录名（{err}）"}, 400)
    rec = _status_asset(adir)
    if rec is None:
        return h._json({"error": "status.json 无此资产（先跑 run.py status）"}, 404)
    # 白名单：件必须是该资产 model_dirs 里登记过的相对路径——防任意路径读取/执行
    src = _whitelist_obj(rec, rel)
    if src is None:
        return h._json({"error": f"该件不在 {adir} 的登记件清单里（先跑 variant_scan）"}, 400)
    if src.lower().endswith(".glb"):
        # GLB 变体直接用变体页 3D 诊断（obj_three 纯 Python），不走 Blender 分色渲染：
        # part_color 的 OBJ 导入链会把 GLB 当另一套流程，且本阶段无分色诉求。
        return h._json({"error": "GLB 变体不走 Blender 分色渲染：直接看变体页 3D 诊断",
                           "hint": "GLB 已在「变体 → 3D / 4模同框」可交互查看"}, 400)
    if not BLENDER:
        return h._json({"error": "找不到 blender.exe",
                           "hint": _BLENDER_HINT}, 500)
    stem = re.sub(r"[^\w\-]", "_", os.path.splitext(os.path.basename(rel))[0])
    outdir = os.path.join(REPORTS, adir + "_parts")
    # 跑前删本次 tag 旧 PNG（155）：part_color.py 从不清旧图，持久目录里的旧图
    # 在 rc=0 但渲染中途异常时仍会冒充本次产物。
    for old in glob.glob(os.path.join(outdir, stem + "_p_*.png")):
        try:
            os.remove(old)
        except OSError:
            pass
    cmd = [BLENDER, "-b", "--factory-startup", "--python", os.path.join(HERE, "part_color.py"),
           "--", "--in", src, "--outdir", outdir, "--tag", stem + "_p", "--meta"]
    with _RENDER_LOCK:
        try:
            r = _run(cmd, 300)
        except subprocess.TimeoutExpired:
            return h._json({"error": "blender 渲图超时(>300s)被终止"}, 504)
    # 旧图冒充成功防线（155）：outdir 是持久目录，blender 崩了 glob 也会抓到上一版的
    # PNG → 先看 rc，非 0 直接 500；rc=0 但无产物同样是失败。
    if r.returncode != 0:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])
        return h._json({"error": f"blender 渲图失败(rc={r.returncode})", "log": tail}, 500)
    pngs = sorted(glob.glob(os.path.join(outdir, stem + "_p_*.png")))
    if not pngs:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])
        return h._json({"error": "渲图无产物", "log": tail}, 500)
    # partmap 缓存在前端（app.js _CACHES），后端只回 ok，前端渲完自己 cacheDel 重取
    return h._json({"ok": True, "tag": stem + "_p", "total_parts": len(pngs),
                       "pngs": [os.path.basename(x) for x in pngs]})


def _post_compare_shots(h, req):
    """/api/compare-shots 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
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
    # 跑前删本次 tag 旧 PNG（同 render-variant 155 防线：持久目录旧图会冒充本次产物）
    for old in glob.glob(os.path.join(outdir, stem + "_c_*.png")):
        try:
            os.remove(old)
        except OSError:
            pass
    cmd = [BLENDER, "-b", "--factory-startup", "--python", os.path.join(HERE, "mesh_render.py"),
           "--", "--in", src, "--outdir", outdir, "--tag", stem + "_c",
           "--views", "front,back,left"]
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
    # 参考图 views 清单（与渲染图逐行并排）：解析在 _compare_views，含
    # 「显式 outfit → 路径首段 → 资产根」三档回退与「命中即停不混主立绘」（R38-F31 后端侧）。
    aroot = _asset_root(adir) or ""      # R42-F1：资产可能在 rigcheck-assets/
    views = _compare_views(aroot, adir, str(req.get("outfit", "") or "").strip(), rel)
    return h._json({"ok": True, "stem": stem + "_c",
                       "pngs": ["/_rigcheck/reports/compare/" + adir + "/" + os.path.basename(x) for x in pngs],
                       "views": views})


def _post_compare_grid(h, req):
    """/api/compare-grid 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
    adir = str(req.get("dir", "") or "").strip()
    err = _asset_dir_ok(adir)
    if err:
        return h._json({"error": f"非法资产目录名（{err}）"}, 400)
    base = _asset_root(adir)      # R42-F1：资产搬进 rigcheck-assets/ 后旧拼法扫空树
    if base is None:
        return h._json({"error": f"资产目录不存在: {adir}"}, 400)
    # 12-04：按顶栏服装收窄搜索范围。服装层有自己的 .work 就从那一层进去，
    # 不再扫全资产——开发和服时不该被校服的选版总拼图混进来（挂错图比没图更糟）。
    outfit = str(req.get("outfit", "") or "").strip()
    idx = _outfit_index(_status_asset(adir) or {})
    scoped = os.path.join(base, outfit, ".work") if outfit else base
    if not os.path.isdir(scoped):
        scoped = base
    found = []
    for dirpath, dirnames, filenames in os.walk(scoped):
        # 只进 .work 子树（.work 是 gitignore 的资产私有目录，glob 直接递归会扫穿全资产含绑定成品大目录）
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
    """/api/defect 的处理体：原 _do_POST_inner 的一个分支，读 req → 做事 → h._json()。"""
    path = str(resolve(req.get("path", "")) or "")
    mode = req.get("mode", "deform")
    # R160：此前任意 mode 值都静默落到 deform 分支并回 ok——拼错=假绿灯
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
        # 动作模式: 逐帧超线边 + 骨归因（2026-11-29, docs/505）
        # 动作模式: 逐帧超线边 + 骨归因（2026-11-29, docs/505）
        out = defect_out_path(path, "animdefect", stem)
        cmd = [BLENDER, "-b", "--python", os.path.join(HERE, "anim_defect_export.py"),
               "--", "--glb", path, "--out", out]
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
    # 探针自动匹配（R13-F5）：认「GLB 皮肤名 ↔ 探针 armature」（逐资产唯一）。
    # 旧判据是「与 stem 的公共前缀最长」，全 0 分时 max() 返回 glob 首个 →
    # 拿别的骨架的姿态清单出数，下游整批 SKIP 仍报成功（莲→luhua、碧蓝→tripo 实测）。
    probe = req.get("probe")
    probe_how = "显式指定" if probe else None
    if not probe:
        probe, probe_how = _probe_match(path, stem)
    sys.stderr.write("[serve] probe: %s（%s）\n" % (
        os.path.basename(probe) if probe else "无", probe_how))
    cmd = [BLENDER, "-b", "--python", os.path.join(HERE, "defect_export.py"),
           "--", "--glb", path, "--out", out]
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
    # 半截输出防误判：出文件必须能整份 json.load 才算成功；顺带把溯源字段直接回给前端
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


_POST_ROUTES = {
    "/api/ref-art": _post_ref_art,
    "/api/verdict": _post_verdict,
    "/api/s35-utilization": _post_s35_utilization,
    "/api/s35-pbr-scan": _post_s35_pbr_scan,
    "/api/analyze": _post_analyze,
    "/api/new-asset": _post_new_asset,
    "/api/render-variant": _post_render_variant,
    "/api/compare-shots": _post_compare_shots,
    "/api/compare-grid": _post_compare_grid,
    "/api/defect": _post_defect,
}

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def translate_path(self, path):
        """静态件**资产相对 URL** 的解析（R42-F1）。

        口径：`/<资产>/<资产内相对路径>` —— 与 `asset.json.refs` / `_refimgs` 返回的 url 一致，
        物理根（主仓根 / `rigcheck-assets` / `rigcheck-dist`）由服务端解析，前端不感知。

        旧实现只有 `directory=ROOT`：资产 2026-12-03 搬进 `rigcheck-assets/` 后，
        `/千恋万花-丛雨/和服/参考图/…` 一律 404（实测），而 HTML 本身照常打开 ⇒
        用户看到的是「图全没了」，日志里连一条 /api/ 错误都没有。
        """
        p = super().translate_path(path)
        if os.path.exists(p):
            return p                     # 主仓根下有（含 /rigcheck-assets/… 这种物理路径 URL）
        rel = unquote(urlparse(path).path).lstrip("/")
        segs = [s for s in rel.split("/") if s]
        # 越界/相对跳转一律显式拒绝。旧实现把 "." / ".." 从段里**滤掉**，等于把
        # /资产A/../../etc/passwd 静默洗成 /资产A/etc/passwd——既落回了资产根内，又可能命中
        # 同名真文件（test_regression「越界不许落回资产根内」红的就是这条）。
        if any(s in (".", "..") for s in segs):
            return os.path.join(self.directory, _TRAVERSAL_DENIED)
        if len(segs) < 2:
            return p
        root = _asset_root(segs[0])
        if root is None:
            return p
        cand = os.path.abspath(os.path.normpath(os.path.join(root, *segs[1:])))
        return cand if _is_inside(cand, root) else p

    def log_message(self, fmt, *args):
        # （155）请求行日记：/api/ 全打（含静态 404 里带 /api/ 的）；非 /api/ 只打 4xx/5xx。
        # 原判据只看路径含 "/api/"，把「静态资源 404」和「非 api 500」也静音了。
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
        # 开发页禁缓存（ESM 模块缓存是 105b 反复踩的坑：改了 app.js 老 tab 不生效）。
        # 大图/模型走 /api 与 reports 静态件，不在此列——只 no-store 代码与页面。
        path = getattr(self, "last_path", "")
        if path.endswith((".js", ".html", ".css")):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, code=200):
        # R14：bytes = 调用方已序列化（_raw_json_bytes 缓存直通），不再 dumps 一遍
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        if code >= 400:
            # 错误原因进日记（155）：400/500 的 error 字段此前是黑盒，
            # 日志里只有一行请求行状态码，为什么拒绝只能去问前端。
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
        p = urlparse(self.path).path
        if p == "/":
            # 302 必须带上原 query：深链 /?asset=X&tab=overview 走的是根路径，
            # 原先写死 Location 把 query 丢了 → location.search 清空 → app.js 的
            # preDir=q.get('asset') 拿到 null，无头/分享深链都退回空态（2026-11-30 CDP 实测）。
            qs = urlparse(self.path).query
            loc = "/_rigcheck/defect_viewer/index.html" + (("?" + qs) if qs else "")
            self.send_response(302)
            self.send_header("Location", loc)
            self.end_headers()
            return
        if p == "/api/datasources":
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
                    # 别 pop：defect_meta 返回的是 _META_CACHE 里的那个 dict，改它就改坏了缓存
                    # （首请求正常、之后 asset 恒 None——2026-11-30 实测踩过）
                    meta = {k: v for k, v in raw.items() if k != "src"}
                    asset = _asset_of(src) or (rel.split("/")[1] if rel.startswith("defect/") else None)
                    if asset not in outfit_idx:
                        outfit_idx[asset] = _outfit_index(_status_asset(asset) or {})
                    entry = {"file": "/_rigcheck/reports/" + rel, "rel": rel, "kind": _kind(b),
                             "name": b, "mtime": os.path.getmtime(fp),
                             "kb": os.path.getsize(fp) // 1024,
                             "asset": asset,
                             # R13-F2 归属真源：读数里的源路径优先，认不到退回「所在目录=资产」
                             "src_name": os.path.basename(src) or None,
                             "probe_name": os.path.basename(meta.get("probe_ref") or "") or None,
                             **meta}
                    # 12-04：形变/动作读数也带服装水印，前端按顶栏服装分组；
                    # 不在这里删跨服装项——数据源页是诊断入口，删了就没法追旧读数。
                    out.append(_stamp_outfit(outfit_idx[asset], entry,
                                             "name", "src_name", str(meta.get("source") or "")))
            nested = {x["name"] for x in out if x["rel"].startswith("defect/")}
            # 平铺同名副本剔掉：目录才是归属真源，留着会让前端按名命中迁移前的旧份
            out = [x for x in out if x["rel"].startswith("defect/") or x["name"] not in nested]
            out.extend(_fixture_entries())      # 契约夹具（env 未设时为空）
            out.sort(key=lambda x: -x["mtime"])
            return self._json(out)
        if p == "/api/status":
            qs = urlparse(self.path).query
            force = "force=1" in qs
            sp = os.path.join(REPORTS, "status.json")

            def _fresh():
                return os.path.isfile(sp) and (time.time() - os.path.getmtime(sp) < 60)

            d_stale = False
            if force or not _fresh():
                # R13-F1：run.py status 覆写 status.json，服务是 ThreadingHTTPServer，
                # 前端三处 ?force=1 可并发触发。锁内复检一次——等锁期间别人已刷完就别重跑。
                with _STATUS_LOCK:
                    if force or not _fresh():
                        try:
                            st_run = _run([PY, os.path.join(HERE, "run.py"), "status"], 120)
                            # 刷新失败 = 接下来回的是旧读数，必须显式标注（155 B3）：
                            # 「顶栏转完圈数字看着是新的」但整棵树状态是旧的。
                            d_stale = _refresh_failed(st_run.returncode)
                            if st_run.returncode == 1:
                                # rc=1 = 有红但 status.json 已写出（run.py 的退出码语义）。
                                # 旧判据 rc!=0 会把它当失败 → 只要仓里有一件红资产，每次刷新都标
                                # stale「回旧读数」，人看到的是"数据不可信"（docs/1049 §六）。
                                _oplog("status rc=1（有红资产）— 读数已刷新，非失败")
                            if d_stale:
                                _oplog("status refresh rc=%d — 回旧读数(stale)", st_run.returncode)
                        except subprocess.TimeoutExpired:
                            d_stale = True
                            _oplog("status refresh TIMEOUT >120s — 回旧读数(stale)")
                        # status 重写后，依赖它的目录名/intake 归属缓存一起失效（刷新审计）
                        _invalidate_status_derived()
            try:
                d = _load_json_checked(sp)
            except Exception as e:
                return self._json({"error": f"status.json 不可用: {e}"}, 500)
            if d_stale:
                d["status_stale"] = True
            d["shots_dirs"] = [os.path.basename(x) for x in glob.glob(os.path.join(REPORTS, "shots_*"))]
            d["md_dangling"] = d.get("md_dangling") or []
            d["viewer"] = {"sha": VIEWER_SHA, "started": VIEWER_STARTED, "port": self.server.server_address[1]}
            # 环境状态（2026-11-30 指导需求）：blender 找不找得到直接告诉前端，
            # 缺了变体页渲图按钮给「怎么配」而不是点了报错——人和 AI 都少绕路。
            d["env"] = {"blender": BLENDER or None}
            # 资产目录表读不出的原因（docs/1039）：datasources/intake 的 asset 归属都靠它，
            # 它坏时那两页只会显示成「其他资产」——把原因挂在状态页，省得去翻 serve.log。
            d["dirs_error"] = _DIRS_ERR or None
            # 界面专属富化：基准立绘（refs 登记优先，退三视图目录启发式）。
            # 读数类字段（known_limits/deform_summary/anim_summary/reasons/versions）
            # 2026-11-30 起由 status_scan 直接写进 status.json，本处不再二次注入（R13-F6）。
            for a in d.get("assets", []):
                ap = _ledger_file(a.get("dir", ""))
                try:
                    aj = _load_json_checked(ap)
                except Exception:
                    aj = {}
                # 只跑一遍：refs 为空时 _art_for 自己就退到 *三视图* 启发式，
                # 而启发式分支与 aj 无关——原先「先用 {} 再带 aj 各扫一遍」= 12 次重复递归 glob。
                a["art"], a["art_reg"] = _art_for(a.get("dir", ""), aj)
            return self._json(d)
        if p == "/api/refimgs":
            qs = parse_qs(urlparse(self.path).query)
            _adir = qs.get("dir", [""])[0]
            # R38-F19：本端点原先把 dir 直接交给 _refimgs（只判 isdir）→ `dir=../仓外` 能越根扫图。
            # 与 partmap/uv/obj-three 同口径：先过资产目录名白名单，非法即 400（不再静默回 {}，
            # 否则前端把「被拒」读成「这资产没参考图」）。
            _err = _asset_dir_ok(_adir)
            if _err:
                return self._json({"error": f"非法资产目录名（{_err}）"}, 400)
            return self._json(_refimgs(_adir) or {})
        if p == "/api/critique":     # 194：锐评结论台账只读供给（轮次/发现/覆盖 + 台账指纹）。
            #                            真源仍是 reports/critique/ledger.json，本接口不改台账；
            #                            坏 JSON 由 critique_log.api_view 降级成 error 字段，不打崩请求。
            #                            196：?view=detail&id=… 取单条详情（含结清留痕 status_history）；
            #                            无参 / ?view=index 的返回形状与 194 一致（既有契约断言依赖它）。
            import critique_log
            qs = parse_qs(urlparse(self.path).query)
            view = (qs.get("view", ["index"])[0] or "index")
            fid = qs.get("id", [None])[0]
            return self._json(critique_log.api_view(ROOT, view=view, fid=fid))
        if p == "/api/partmap":      # 142/E3：变体(F2)+分件(F3)只读供给，数据=E2 契约路径
            qs = parse_qs(urlparse(self.path).query)
            return self._json(_partmap(qs.get("dir", [""])[0]))
        if p == "/api/obj-three":    # 152：白模 .obj → three 几何 JSON（连通件分色 + 可疑件高亮）。
            #                            纯 Python 现生成（秒级），走同一 model_dirs 白名单，缓存到 E2 契约目录。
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
            # 缓存键含子目录：旧版只取 basename(rel)，不同子目录同名 obj 会共用同一份
            # _three.json → 第二件命中第一件缓存串读数（2026-12-01 复核）。rel 是相对 model_dir 的路径。
            stem = os.path.splitext(rel.replace("\\", "/"))[0].replace("/", "__")
            out = os.path.join(REPORTS, "part", adir, stem + "_three.json")
            # R28-F9：判据真源 = part_peek parts.json；three.json 只是它的显示派生快照。
            # 旧判据只看源 OBJ mtime：判据重跑、OBJ 没动时缓存继续端着旧 suspect。
            pj = _parts_json_for(rec, rel)
            deps = [src] + ([pj] if pj and os.path.isfile(pj) else [])
            need = True
            if os.path.isfile(out) and os.path.getmtime(out) >= max(os.path.getmtime(x) for x in deps):
                try:
                    # schema 升级后旧缓存缺字段 → 重生成，别让前端拿到残缺读数。
                    # facing(2026-12-01) / uv_density(2026-12-04)：前者朝向判据，后者逐顶点 UV 密度热力图。
                    _cached = json.loads(_raw_json_bytes(out))
                    need = any(k not in _cached for k in ("facing", "uv_density"))
                except Exception:
                    need = True
            if need:
                try:
                    from obj_three import build
                    # R28-F9：parts.json 是判据真源，不能让 three.json 自己重算一套"suspect"。
                    override = None
                    if pj and os.path.isfile(pj):
                        override = _load_json_checked(pj).get("parts")
                    r = build(src, parts_override=override)
                    if "error" in r:
                        return self._json({"error": r["error"]}, 500)
                    write_json(out, r)   # 原子替换，防半截文件（同 status 写入惯例）
                except Exception as e:
                    return self._json({"error": f"obj_three 生成失败: {e}"}, 500)
            return self._json(_raw_json_bytes(out))
        if p == "/api/area3d":       # 12-04 P1：面积预算 three 视图（顶点→壳 + 权威壳色）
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
            # 壳色只读存量权威 JSON，不在此重算面积/密度；按 file basename 认件，多版取最新。
            base = os.path.basename(src)
            cands = []
            for jp in glob.glob(os.path.join(REPORTS, "uv", adir, "**", "*.json"), recursive=True):
                try:
                    d = _load_json_checked(jp)
                    if d.get("tool") == "uv_area_budget.py" and os.path.basename(str(d.get("file") or "")) == base:
                        cands.append((os.path.getmtime(jp), jp))
                except Exception:
                    continue
            if not cands:
                return self._json({"error": f"{base} 无 uv_area_budget 读数（先跑 uv_area_budget.py --json）"}, 404)
            try:
                from uv_area_budget import area3d_build
                r = area3d_build(src, max(cands)[1])
                if "error" in r:
                    return self._json(r, 500)
                return self._json(r)
            except Exception as e:
                return self._json({"error": f"area3d 生成失败: {e}"}, 500)
        if p == "/api/uv":           # 142/E3：贴图UV页(F6)读数，=E2 契约路径
            qs = parse_qs(urlparse(self.path).query)
            return self._json(_uvreports(qs.get("dir", [""])[0]))
        if p == "/api/uvmesh":       # 2026-12-04：判读页 three 视图，读同源交付 GLB 的精简几何
            qs = parse_qs(urlparse(self.path).query)
            adir, stem = qs.get("dir", [""])[0], qs.get("stem", [""])[0]
            err = _asset_dir_ok(adir)
            if err:
                return self._json({"error": f"非法资产目录名（{err}）"}, 400)
            if not re.fullmatch(r"[\w\u4e00-\u9fff.\-]+", stem or ""):
                return self._json({"error": "非法 stem"}, 400)
            compact = qs.get("compact", ["0"])[0].lower() in ("1", "true", "yes")
            return self._json(_uv_mesh_body(adir, stem, compact=compact))
        if p == "/api/thumb":        # 2026-12-06：参考图 480px WebP 缩略图（参考页不再全量吃原图）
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
            # _refimgs 的 rel 带资产名前缀（历史口径），_asset_file 要资产内相对路径。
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
            # 缩略图 URL 不含源图 mtime；⟳ 后同一 URL 必须能拿到新图，故不交给浏览器长缓存。
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if p == "/api/texture":      # 210：贴图审核页读数（PBR 槽位/外链/尺寸），=_uvreports 同构
            qs = parse_qs(urlparse(self.path).query)
            return self._json(_texreports(qs.get("dir", [""])[0]))
        if p == "/api/auxjson":      # R28-F13：资产根可选登记 JSON（缺文件=200 exists:false）
            qs = parse_qs(urlparse(self.path).query)
            return self._json(_asset_aux_json(qs.get("dir", [""])[0], qs.get("name", [""])[0]))
        if p == "/api/intake":
            return self._json(_intake_rows(os.path.join(REPORTS, "intake")))
        return super().do_GET()

    def do_POST(self):
        try:
            self._do_POST_inner()
        except (BrokenPipeError, ConnectionResetError):
            raise                       # 客户端先断开，不是服务端 bug
        except Exception as e:
            # 总兜底（155）：此前路由分支抛非预期异常会穿透到基类 → 客户端收到
            # RemoteDisconnected（连接被砍、无 HTTP 响应），前端按钮永久卡 busy。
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
        _oplog("404 POST %s — 前端调了不存在的端点", self.path)
        return self._json({"error": "unknown endpoint"}, 404)

def _port_busy(port):
    """端口是否已被本机另一个进程听着。Windows 下 socketserver 的 allow_reuse_address=1
    让第二个服务**绑定也成功**，两个进程同端口随机分请求——新代码在跑、请求却被旧进程答了，
    是「改了后端没重启」最难查的一种复发（2026-11-30 实测：8126 上同时挂着两个 PID）。"""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0

class _ViewerHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128   # R28-F12：默认 5，无头 Edge 首屏并发连接挤爆队列 → ERR_CONNECTION_REFUSED（docs/211）


def preflight(here=None):
    """启动前体检（2026-12-06，docs/1036）：页面壳缺失 = 服务"起来了"但只能白屏。

    拆前没有任何前置判断：`defect_viewer/` 没拷全时服务照常监听，所有请求 404，
    唯一的证据是浏览器控制台——这正是 P4 要收的「启动期失败被吞成正常启动」。
    返回 (missing, warn)：
      missing → 页面壳文件不在盘 → 拒绝启动（rc=2）
      warn    → vendor 缺（three 未安装）→ 只警告：CI 无依赖时 boot-only 是 SKIP 不是红（docs/756 §三）
    """
    here = os.path.abspath(here or os.path.dirname(os.path.abspath(__file__)))
    vd = os.path.join(here, "defect_viewer")
    missing = [n for n in ("index.html", "app.js") if not os.path.isfile(os.path.join(vd, n))]
    warn = [] if os.path.isfile(os.path.join(vd, "vendor", "three.module.js")) else [
        "vendor/three.module.js（npm pack three@0.187.0 → 拷 build/three.module.js、"
        "build/three.core.js、examples/jsm/controls/OrbitControls.js）"]
    return missing, warn

def main(port=8123, log=None):
    """起服务。run.py serve 直接把 port 传进来（R13-F10：入口收进编排器）。
    --log PATH（155）：stderr 同时落盘。控制台一关证据就没——暗失败审计的高危项
    （旧图冒充成功/usc刷新静默失败）全部只在服务端可观测，不落盘等于没记。"""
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
    # flush：启动器常把输出重定向到日志/管道，无缓冲时这两行会一直压在缓冲区，
    # 用户看不到端口，只能等请求回来才知道服务起没起（2026-11-30 实测 serve.sh >log 为空）
    print(f"[viewer] http://127.0.0.1:{port}/_rigcheck/defect_viewer/  (viewer {VIEWER_SHA})", flush=True)
    print(f"[viewer] blender: {BLENDER or '未找到'}", flush=True)
    srv.serve_forever()
    return 0

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8123)
    ap.add_argument("--log", default=None, help="stderr 同时落盘到此文件（155 操作日记）")
    a = ap.parse_args()
    # 直接跑脚本时 main 的返回值必须变成退出码（拆前吞掉：端口被占也退 0，
    # 启动器按 rc 判成功，实际请求全落到旧进程——docs/1036）。
    sys.exit(main(a.port, a.log))
