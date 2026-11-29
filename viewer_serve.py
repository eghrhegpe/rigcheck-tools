# AI生成
"""viewer_serve.py — defect_viewer 正式启动器（2026-11-29, docs/105）

替代裸 `python -m http.server`。一条命令拉起: 静态服务(仓库根) + 数据源列表 +
进门分析(接 intake_watch) + defect 数据导出(blender)。人看图 + AI 生成侧分析共用。

  python _rigcheck/viewer_serve.py            # 默认 8123
  python _rigcheck/viewer_serve.py --port 9000

API（前端/均可直接 fetch）:
  GET  /api/datasources   → [{file, mtime, kb, poses, verts, uv, textures, sev_max}]
  GET  /api/intake        → [{file, mtime, kb, text}]  进门分析报告列表
  POST /api/analyze       → {"path": 绝对路径}   跑 intake 快速层, 返回报告尾部
  POST /api/defect        → {"path": .glb 绝对路径} blender 出 defect_<名>.json
  POST /api/defect        → {"path": .glb, "mode":"anim"} 出 animdefect_<名>.json
                            （动作逐帧超线边 + 骨归因; 2026-11-29 新增, docs/505）
                            （1-3 分钟, 同步阻塞, 前端转圈）

健壮性（2026-11-29 后端审计落地, docs/105）:
  - ThreadingHTTPServer: 深检期间其他请求不再冻结
  - 同端点加锁: status/defect 并发写同文件互不踩
  - subprocess 超时 try/except → 友好 JSON（504）；defect 出文件后 json.load 校验防半截文件误判成功
  - /api/status 60s 缓存（?force=1 强刷）；defect_meta 按 mtime 进程内缓存
  - stdio 强制 utf-8+replace（GBK 控制台防 UnicodeEncodeError）；open 一律 with
安全: 只服务本机回环; 静态路径锁在仓库根内; analyze/defect 只收本机存在的文件路径
     （本机单用户威胁模型, 不再收紧路径白名单——绑定回环即边界）。
"""
import argparse, glob, json, os, subprocess, sys, re, time, threading, shutil
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, quote, unquote, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                       # 仓库根
REPORTS = os.path.join(HERE, "reports")
PY = sys.executable

def find_blender():
    """Blender 发现已收敛到 blender_path（R9-F4）。保留本函数名与 None 语义。"""
    from blender_path import try_find
    return try_find()

BLENDER = find_blender()

_STATUS_LOCK = threading.Lock()     # run.py status 会写 status.json, 并发请求串行化
_DEFECT_LOCK = threading.Lock()     # 同理, defect_<stem>.json
_META_CACHE = {}                    # {fp: (mtime, meta)} — datasources 首屏不再每次全量解析

def _tex_dims(b64):
    """从 base64 头解析贴图分辨率（PNG IHDR / JPEG SOF），并查 2 的幂（mipmap 口径）"""
    import base64 as _b64
    try:
        img = _b64.b64decode(b64[:8192] + "==")
    except Exception:
        return None
    try:
        if img[:8] == b"\x89PNG\r\n\x1a\n" and len(img) >= 24:
            w, h = int.from_bytes(img[16:20], "big"), int.from_bytes(img[20:24], "big")
        elif img[:2] == b"\xff\xd8":                      # JPEG: 扫 SOF0/2 段
            i = 2
            w = h = None
            while i + 9 < len(img):
                if img[i] != 0xFF: break
                m = img[i + 1]
                if m in (0xC0, 0xC2):
                    h, w = int.from_bytes(img[i + 5:i + 7], "big"), int.from_bytes(img[i + 7:i + 9], "big")
                    break
                i += 2 + int.from_bytes(img[i + 2:i + 4], "big")
            if w is None:
                return None
        else:
            return None
        return {"w": w, "h": h, "pow2": (w & (w - 1)) == 0 and (h & (h - 1)) == 0}
    except Exception:
        return None

def _kind(name):
    """数据源类型：defect/animdefect=缺陷导出（可渲染），其余是 B 层体检读数（仅列表展示）"""
    if name.startswith(("defect_", "animdefect_")):
        return "defect"
    if name.startswith("ref_overlay_"):
        return "overlay"
    if "_peek" in name or "rigfit" in name or name.startswith("e1_"):
        return "intake"
    return "misc"

def defect_meta(fp):
    """读 defect json 头部摘要；按 mtime 进程内缓存（10MB 级文件多时线性收益明显）"""
    mt = os.path.getmtime(fp)
    c = _META_CACHE.get(fp)
    if c and c[0] == mt:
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
            dims = next((t for t in (_tex_dims(x.get("b64", "")) for x in texs if x.get("b64")) if t), None)
            comps = d.get("components", [])
            n_comps = comps if isinstance(comps, int) else (len(comps) or None)
            meta = {
                "poses": len(poses), "verts": d.get("verts", len(d.get("positions", [])) // 3) or 0,
                "uv": d.get("uv", len(d.get("uvs", [])) // 2) or 0, "textures": len(texs),
                "tex_dims": dims,
                "sev_max": round(worst, 2), "components": n_comps,
            }
    _META_CACHE[fp] = (mt, meta)
    return meta

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")

def _art_for(asset_dir, aj):
    """基准立绘解析（设计意图优先于产出——用户权威口径：卡片该显示原始立绘/喂 Tripo 的三视图）：
    refs.outfits.<主服装>.character_art（v2）→ 顶层 refs.character_art（存量）→ *三视图* 目录启发式 → None
    返回 (url 或 None, 是否已登记)。主服装 = 有 character_art 的第一套 outfits；无 outfits 则顶层即主服装。"""
    refs = (aj.get("refs") or {}) if isinstance(aj, dict) else {}
    rel = None
    outfits = refs.get("outfits") or {}
    if outfits:
        rel = next(( (od or {}).get("character_art") for od in outfits.values() if (od or {}).get("character_art") ), None)
    if not rel:
        rel = refs.get("character_art")
    if rel:
        if os.path.isfile(os.path.join(ROOT, asset_dir, rel)):
            return "/" + quote(asset_dir + "/" + rel.replace("\\", "/")), True
    cands = []
    for sub in glob.glob(os.path.join(ROOT, asset_dir, "*三视图*")):
        for f in glob.glob(os.path.join(sub, "**", "*.*"), recursive=True):
            if f.lower().endswith(IMG_EXT):
                cands.append(f)
    def _score(f):
        n = os.path.basename(f)
        if "原始立绘" in n: return 0
        if "原图" in os.path.basename(os.path.dirname(f)): return 1
        if "原图" in n: return 2
        return 5
    cands.sort(key=_score)
    if cands:
        rel = os.path.relpath(cands[0], os.path.join(ROOT, asset_dir)).replace("\\", "/")
        return "/" + quote(asset_dir + "/" + rel), False
    return None, False

SLOT_ROLES = ("art", "front", "left", "right", "back", "figma", "lineart", "tpose")
_OUTFIT_VIEW_KEYS = ("front", "left", "right", "back", "tpose", "figma", "lineart")


def _refimgs(adir):
    """一个角色的全套参考图，存储 v2 三层权威度（docs/138，取代 Charakuru 的存放职责）：
    权威 = asset.json.refs（outfits.<服装>.{character_art,views}，旧顶层 refs 折进「默认」服装）；
    推测 = 目录扫描+文件名关键词（只扫旧 *-三视图/ 形状，新 参考图/ 槽位目录按路径不猜名）；
    缺槽 = Tripo 四框（前/左/右/后）与立绘/手办图槽位未填。权威/推测/缺槽页面必须显式分层，禁止混称。
    多服装资产按服装出 tab；单服装（顶层 refs）归入「默认」服装。"""
    base = os.path.join(ROOT, adir)
    if not adir or not os.path.isdir(base):
        return None
    aj = {}
    try:
        aj = _load_json_checked(os.path.join(base, "asset.json"))
    except Exception:
        pass
    refs = aj.get("refs") or {}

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
        # 多服装：auth=各服装；顶层 refs 单列在 top，供资产卡「主服装」取用。
        # 主服装 = 有原始立绘（character_art）的第一套——注意 out_doc 是 asset.json 原始结构
        # （键是 character_art/views），不是归一化槽位（键是 art），别拿两套键名互查。
        primary = next((str(n) for n, s in out_doc.items() if (s or {}).get("character_art")), None)
    else:
        # 单服装（存量）：顶层 refs 折进「默认」服装
        if has_top:
            outfits = {"默认": top}
        primary = "默认" if has_top else None

    # ── 推测层：扫旧目录形状（*-三视图 / *立绘* / 参考图），按文件名关键词归槽。
    #    已在权威层（各服装 + 顶层）出现的 rel 去重，不再猜。
    guess = _blank_outfit()
    auth_pool = dict(outfits)
    if has_top:
        auth_pool["_top"] = top
    seen = set(e["rel"] for o in auth_pool.values() for r in SLOT_ROLES for e in o[r])

    def add(fp, role_hint=None):
        n = os.path.basename(fp)
        nlo = n.lower()
        rel = os.path.relpath(fp, ROOT).replace("\\", "/")
        if rel in seen:
            return
        if role_hint:
            role = role_hint
        elif "手办图" in n or "figma" in nlo: role = "figma"
        elif "lineart" in nlo or "线稿" in n: role = "lineart"
        elif "原始立绘" in n or "原立绘" in n or "立绘原图" in n or "原图" == os.path.splitext(n)[0]: role = "art"
        elif "t姿" in nlo or "t-pose" in nlo or "tpose" in nlo: role = "tpose"
        elif "正面" in nlo or "正视图" in nlo or "front" in nlo: role = "front"
        elif "左侧" in nlo or "左视图" in nlo or "侧" in nlo or "side" in nlo: role = "left"
        elif "右侧" in nlo or "右视图" in nlo or "right" in nlo: role = "right"
        elif "背面" in nlo or "后视图" in nlo or "back" in nlo: role = "back"
        else: role = "other"
        if role not in guess:
            return
        seen.add(rel)
        guess[role].append({"rel": rel, "url": "/" + quote(rel), "name": n})

    for root_d, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("绑定成品", "参考AI建模")]
        if not any("三视图" in x or "立绘" in x or "参考图" in x for x in dirs) \
           and not any(k in os.path.basename(root_d) for k in ("三视图", "立绘", "参考图")):
            continue
        for f in files:
            if f.lower().endswith(IMG_EXT):
                add(os.path.join(root_d, f))

    return {"auth": outfits, "guess": guess, "slots": SLOT_ROLES,
            "primary": primary, "top": top if has_top else {},
            "has_asset_json": bool(aj), "has_outfits": bool(out_doc)}


def _load_json_checked(fp):
    """读 json；坏文件（半截输出）抛异常"""
    with open(fp, encoding="utf-8") as f:
        return json.load(f)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, fmt, *args):
        first = args[0] if args else ""
        if isinstance(first, str) and "/api/" in first:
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
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.last_path = urlparse(self.path).path
        p = urlparse(self.path).path
        if p == "/":
            self.send_response(302)
            self.send_header("Location", "/_rigcheck/defect_viewer/index.html")
            self.end_headers()
            return
        if p == "/api/datasources":
            out = []
            # B 层进门体检 JSON（obj_peek/part_peek/uv_peek/rigfit 等）+ 缺陷导出，两类都进数据源
            pats = ("defect_*.json", "animdefect_*.json", "*obj_peek*.json", "*objpeek*.json",
                    "*part_peek*.json", "*rigfit*.json", "*uv_peek*.json", "e1_*.json",
                    "ref_overlay_*.json")
            seen = set()
            for pat in pats:
                for fp in sorted(glob.glob(os.path.join(REPORTS, pat)),
                                 key=os.path.getmtime, reverse=True):
                    b = os.path.basename(fp)
                    if b not in seen:
                        seen.add(b)
                        out.append({"file": "/_rigcheck/reports/" + b, "kind": _kind(b),
                                    "name": b, "mtime": os.path.getmtime(fp),
                                    "kb": os.path.getsize(fp) // 1024, **defect_meta(fp)})
            out.sort(key=lambda x: -x["mtime"])
            return self._json(out)
        if p == "/api/status":
            qs = urlparse(self.path).query
            force = "force=1" in qs
            sp = os.path.join(REPORTS, "status.json")
            fresh = os.path.isfile(sp) and (time.time() - os.path.getmtime(sp) < 60)
            if force or not fresh:
                try:
                    subprocess.run([PY, os.path.join(HERE, "run.py"), "status"],
                                   capture_output=True, text=True, timeout=120, cwd=ROOT)
                except subprocess.TimeoutExpired:
                    pass            # 过期缓存也比 500 好
            try:
                d = _load_json_checked(sp)
            except Exception as e:
                return self._json({"error": f"status.json 不可用: {e}"}, 500)
            d["shots_dirs"] = [os.path.basename(x) for x in glob.glob(os.path.join(REPORTS, "shots_*"))]
            d["md_dangling"] = d.get("md_dangling") or []
            # 资产卡富化：读各资产 asset.json（known_limits 全文/reasons/版本链/体检摘要/anim 摘要）
            for a in d.get("assets", []):
                ap = os.path.join(ROOT, a.get("dir", ""), "asset.json")
                # 立绘解析不依赖 asset.json——未入库资产（无 asset.json）也能从三视图目录启发式出图
                a["art"], a["art_reg"] = _art_for(a.get("dir", ""), {})
                try:
                    aj = _load_json_checked(ap)
                except Exception:
                    continue
                _r, _reg = _art_for(a["dir"], aj)    # 有 asset.json 时登记路径优先
                if _r:
                    a["art"], a["art_reg"] = _r, _reg
                a["known_limits"] = aj.get("known_limits") or []
                ck = aj.get("checks") or {}
                dp = ck.get("deform_probe") or {}
                if dp:
                    a["deform_summary"] = {
                        "poses_run": dp.get("poses_run"), "over": sum(
                            (w.get("gt_edge") or 0) for w in (dp.get("worst") or [])),
                        "worst_bone": ((dp.get("worst") or [{}])[0].get("bone")),
                        "worst_mm": ((dp.get("worst") or [{}])[0].get("max_mm")),
                    }
                apb = ((ck.get("anim_probe") or {}).get("by_action")) or {}
                if apb:
                    a["anim_summary"] = {k: {"max_mm": v.get("max_mm"),
                                             "frames": v.get("frames"),
                                             "worst_frame": v.get("worst_frame")}
                                         for k, v in apb.items()}
                a["reasons"] = aj.get("reasons") or ((ck.get("anim_probe") or {}).get("reasons")) or []
                if not a.get("versions"):          # status.json 自带版本链, asset.json 只兜底
                    a["versions"] = [{"name": v.get("name"), "stage": v.get("stage"),
                                      "referenced": v.get("referenced")}
                                     for v in (aj.get("versions") or [])][:8]
            return self._json(d)
        if p == "/api/refimgs":
            qs = parse_qs(urlparse(self.path).query)
            return self._json(_refimgs(qs.get("dir", [""])[0]) or {})
        if p == "/api/intake":
            out = []
            d = os.path.join(REPORTS, "intake")
            for fp in sorted(glob.glob(os.path.join(d, "*.txt")),
                             key=os.path.getmtime, reverse=True)[:80]:
                out.append({"name": os.path.basename(fp),
                            "mtime": os.path.getmtime(fp),
                            "kb": os.path.getsize(fp) // 1024,
                            "text": open(fp, encoding="utf-8", errors="replace").read()})
            return self._json(out)
        return super().do_GET()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._json({"error": "bad json"}, 400)
        p = urlparse(self.path).path

        if p == "/api/ref-art":      # 登记参考图（存储 v2）：outfit 空=顶层 refs（存量行为），
            #                       outfit 有=服装层槽位（<outfit>/参考图/…，写 refs.outfits.<outfit>）
            adir, path = req.get("dir", ""), req.get("path", "")
            rel_in = req.get("rel", "")     # 仓库内相对路径（推测图晋升），优先于外部 path
            role = req.get("role", "art")
            outfit = (req.get("outfit") or "").strip()
            if not os.path.isdir(os.path.join(ROOT, adir)) or adir.startswith(("_", "docs", "reports")):
                return self._json({"error": f"资产目录不存在: {adir}"}, 400)
            # 源文件：外部绝对 path 优先；否则仓库内 rel（晋升推测图，已在资产目录里）
            src = path
            if not src and rel_in:
                cand = os.path.join(ROOT, rel_in)
                src = cand if os.path.isfile(cand) else ""
            if not src or not os.path.isfile(src) or not src.lower().endswith(IMG_EXT):
                return self._json({"error": f"源图片不存在: {src or rel_in or '(未给)'}"}, 400)
            _FIXED_VIEW = {"front", "left", "right", "back", "tpose", "lineart"}
            if outfit:
                # 服装层（docs/138）：固定槽位名——同一服装同一槽位=更新固定名，不新增文件
                if role == "art":
                    sub, bname = f"{outfit}/参考图/原始立绘", os.path.basename(src)
                elif role in _FIXED_VIEW:
                    sub, bname = f"{outfit}/参考图/views", f"{role}.png"     # 固定槽位名
                elif role == "figma":
                    sub, bname = f"{outfit}/参考图/手办图", os.path.basename(src)
                else:
                    return self._json({"error": f"未知 role: {role}"}, 400)
                slot_key = role if role in _FIXED_VIEW else ("figma" if role == "figma" else "character_art")
            else:
                if role == "art":
                    sub, key = "基准立绘", "character_art"
                    bname = os.path.basename(src)
                else:
                    if role not in ("front", "left", "right", "back", "figma", "lineart", "tpose"):
                        return self._json({"error": f"未知 role: {role}"}, 400)
                    sub, key = "参考图", "views"
                    bname = os.path.basename(src)
            dest_dir = os.path.join(ROOT, adir, sub)
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, bname)
            if os.path.abspath(src) != os.path.abspath(dest):
                shutil.copy(src, dest)
            rel = f"{sub}/{bname}"
            ap = os.path.join(ROOT, adir, "asset.json")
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
                    with open(ap, "w", encoding="utf-8") as f:
                        json.dump(aj, f, ensure_ascii=False, indent=2)
                    return self._json({"ok": True, "rel": rel, "role": role, "outfit": outfit,
                                       "registered": True,
                                       "note": f"asset.json refs.{keypath} 已更新"})
                except Exception as e:
                    refview = f"--ref-view {outfit}.{slot_key}={rel}" if outfit \
                             else f"--ref-art {rel}"
                    return self._json({"ok": True, "rel": rel, "role": role, "outfit": outfit,
                                       "registered": False,
                                       "note": f"图片已拷入但 asset.json 更新失败（{e}）；"
                                               f"手工登记: python _rigcheck\\manifest.py --asset {adir} {refview} --out {adir}\\asset.json"})
            return self._json({"ok": True, "rel": rel, "role": role, "outfit": outfit, "registered": False,
                               "note": f"图片已拷入 {adir}/{sub.replace('/', '')}/（该资产暂无 asset.json，refs 未落盘）；"
                                       f"建 asset.json 后补 refs.{'outfits.' + outfit + '.' if outfit else ''}{'character_art' if role == 'art' else 'views.' + role} = {rel}"})

        if p == "/api/analyze":      # 快速层: intake_watch 纯 Python
            path = req.get("path", "")
            if not os.path.isfile(path):
                return self._json({"error": f"文件不存在: {path}"}, 400)
            try:
                r = subprocess.run([PY, os.path.join(HERE, "intake_watch.py"), "--file", path],
                                   capture_output=True, text=True, timeout=300, cwd=ROOT)
            except subprocess.TimeoutExpired:
                return self._json({"error": "intake 分析超时(>300s)被终止"}, 504)
            text = "\n".join((r.stdout + r.stderr).strip().splitlines()[-80:])   # 前端只看尾部
            return self._json({"report": text or "(无输出)",
                               "report_files": sorted(glob.glob(os.path.join(REPORTS, "intake", "*.txt")), key=os.path.getmtime)[-3:]})

        if p == "/api/defect":       # 深检层: blender defect_export (GLB 形变模式) / 动作模式
            path = req.get("path", "")
            mode = req.get("mode", "deform")
            if not os.path.isfile(path):
                return self._json({"error": f"文件不存在: {path}"}, 400)
            if not path.lower().endswith(".glb"):
                return self._json({"error": "defect 导出只收 .glb（形变模式）; .obj/.blend 用结构模式, 命令行跑"}, 400)
            if not BLENDER:
                return self._json({"error": "找不到 blender.exe (设 RIGCHECK_BLENDER 环境变量)"}, 500)
            stem = re.sub(r"[^\w\-]", "_", os.path.splitext(os.path.basename(path))[0])
            if mode == "anim":
                # 动作模式: 逐帧超线边 + 骨归因（2026-11-29, docs/505）
                out = os.path.join(REPORTS, f"animdefect_{stem}.json")
                cmd = [BLENDER, "-b", "--python", os.path.join(HERE, "anim_defect_export.py"),
                       "--", "--glb", path, "--out", out]
                for k in ("step", "top_frames", "top_edges"):
                    if k in req:
                        cmd += ["--" + k.replace("_", "-"), str(req[k])]
                with _DEFECT_LOCK:
                    try:
                        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=ROOT)
                    except subprocess.TimeoutExpired:
                        return self._json({"error": "blender 超时(>1800s)被终止"}, 504)
                ok = False
                try:
                    _load_json_checked(out)
                    ok = True
                except Exception:
                    pass
                tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-12:])
                return self._json({"ok": ok, "out": "/_rigcheck/reports/" + os.path.basename(out),
                                   "log": tail})
            out = os.path.join(REPORTS, f"defect_{stem}.json")
            # 探针自动匹配: 现成 *_deform.json 里取与 stem 公共前缀最长者（unicorn_deform ↔ unicorn_animated）
            probe = req.get("probe")
            if not probe:
                cands = glob.glob(os.path.join(REPORTS, "*deform*.json"))
                if cands:
                    probe = max(cands, key=lambda c: len(os.path.commonprefix(
                        [os.path.basename(c).rsplit("_deform", 1)[0], stem])))
                    sys.stderr.write("[serve] probe 自动匹配: %s\n" % os.path.basename(probe))
            cmd = [BLENDER, "-b", "--python", os.path.join(HERE, "defect_export.py"),
                   "--", "--glb", path, "--out", out]
            if probe:
                cmd += ["--probe", probe]
            with _DEFECT_LOCK:
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, cwd=ROOT)
                except subprocess.TimeoutExpired:
                    return self._json({"error": "blender 超时(>600s)被终止"}, 504)
            # 半截输出防误判：出文件必须能整份 json.load 才算成功
            ok = False
            try:
                _load_json_checked(out)
                ok = True
            except Exception:
                pass
            tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-12:])
            return self._json({"ok": ok, "out": "/_rigcheck/reports/" + os.path.basename(out),
                               "log": tail})
        return self._json({"error": "unknown endpoint"}, 404)

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8123)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"[viewer] http://127.0.0.1:{a.port}/_rigcheck/defect_viewer/")
    print(f"[viewer] blender: {BLENDER or '未找到'}")
    srv.serve_forever()

if __name__ == "__main__":
    main()
