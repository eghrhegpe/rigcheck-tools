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
import argparse, glob, json, os, subprocess, sys, re, time, threading
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                       # 仓库根
REPORTS = os.path.join(HERE, "reports")
PY = sys.executable

def find_blender():
    for pat in [os.environ.get("RIGCHECK_BLENDER", ""),
                r"C:\Program Files\Blender Foundation\Blender *\blender.exe"]:
        hits = sorted(glob.glob(pat)) if pat else []
        if hits:
            return hits[-1]
    return None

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

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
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
                try:
                    aj = _load_json_checked(ap)
                except Exception:
                    continue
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
