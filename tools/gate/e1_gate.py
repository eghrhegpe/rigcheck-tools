# AI生成
"""e1_gate.py — E1 闸门聚合：跑完生成端一条命令出全部判据（docs/603 E1 执行卡）

    python _rigcheck\\e1_gate.py <产物.obj或.glb> [--tag vN] [--outdir reports/e1]
                                 [--baseline 上一版.obj|.glb|上一份UV读数.json]

聚合三条闸门（对应 E1 执行卡的「补没补上手指 / UV 没变差 / 件健康」）：
  1. part_peek   → 件清单 + 可疑件 + 高度带（手指有没有、碎不碎）
  2. glb_uv_peek → UV 岛数 + texel 密度 + 材质数分档（补件不该让 UV 变差）
  3. part_color  → 手部特写渲染（目检 5 根手指——补手指的主判据，脚本测不出「缺件」）

闸门②的判法（2026-12-01 改，docs/195）：**相对基线不恶化**，不是绝对 <200。
绝对 200 是「本地能不能采样取色」的方法门槛，不是质量分——Tripo 件 16/16 全超，
按绝对值判这项等于恒 ❌（2020-12 之前一直是这个状态，检查从未起过作用）。
  - 给 `--baseline`：岛数 ≤ 基线×1.05（向上取整）且材质数不增 → PASS；
  - 基线自身零 UV → 视为「从无到有」，PASS；
  - 不给基线：输出「未比较」（⬜），不再假装失败。

输出：三条判据汇总 + E1 决策建议（PASS → 推广；FAIL → 记 603 台账改走换 prompt）。
产物是 .obj 走 part_peek，是 .glb 走 glb_uv_peek；两者都跑 part_color 全模型正面图（手指靠人眼在图上数）。
"""
import json
from infrastructure.registry import limits as LIM
import os
import re
import sys
import registry

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import run_capture, write_json, py_argv  # noqa: E402
from rigcheck_util import read_json  # noqa: E402
import rigcheck_util  # noqa: E402  （显式入 path 兼容隔离模式：UTF-8 stdio 兜底，防 ✅/❌ 在 GBK 管道下崩）

rigcheck_util.ensure_utf8_stdio()

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.registry.blender_path import try_find as _try_find_blender, blender_argv  # noqa: E402  （R9-F4：Blender 发现唯一实现）
BLENDER = _try_find_blender() or ""   # 空串时下面的 os.path.exists 走「跳过 part_color」分支


def run(cmd, **kw):
    print(f"\n$ {' '.join(str(c) for c in cmd)}")
    # encoding 必须显式 utf-8：探针输出带中文资产名，GBK 控制台下 text=True 按 locale 解码会抛
    # UnicodeDecodeError，reader 线程吞掉后 stdout=None，下游 re.search(None) 直接崩（2026-12-01 实测）。
    kw.setdefault("encoding", "utf-8")
    kw.setdefault("errors", "replace")
    return run_capture([str(c) for c in cmd], **kw)


def _script_path(name):
    """脚本真实路径（分层后可能在族目录）：与 toollint/registry 同一口径。"""
    import registry
    return registry.script_file(HERE, name)


def _comparable_islands(d):
    """读数 dict → 比较口径岛数（R38-F5）。

    OBJ 侧比较只认 `uv_islands_welded`（0.1mm 虚拟焊，docs/723）；原始 `uv_islands`
    会被同坐标重复顶点切碎虚高，拿它比 = 同件不同重复顶点分布就判「恶化」。
    GLB 侧读数没有 welded 键——glb_uv_peek 的岛定义本身以（世界坐标, UV）为键，
    重复坐标已合并，其 `uv_islands` 就是位置合并口径，可直接用。
    """
    if not isinstance(d, dict):
        return None
    if d.get("uv_islands_welded") is not None:
        return d["uv_islands_welded"]
    return d.get("uv_islands")


def baseline_uv(path):
    """基线读数 → (uv_islands, materials)；读不出回 (None, None)。

    三种输入：`.json` 直接读（glb 版带 materials，obj 版没有 → None）；
    `.glb` 跑 glb_uv_peek 落临时 JSON；`.obj` 跑 uv_peek（它有 uv_island_count）。
    用读数文件当基线最稳——同一口径、不依赖基线网格还在不在。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        try:
            j = read_json(path)
        except Exception as e:
            print(f"[warn] 读基线读数失败: {e}")
            return None, None
        return _comparable_islands(j), j.get("materials")
    script = "tools/glb/glb_uv_peek.py" if ext == ".glb" else "uv/uv_peek.py"
    tmp = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".e1_baseline_tmp.json")
    try:
        r = run(py_argv(_script_path(script), path, "--json", tmp))
        if r.returncode != 0 or not os.path.isfile(tmp):
            print(f"[warn] 基线探针失败（{script}）：{(r.stderr or r.stdout or '')[-200:]}")
            return None, None
        j = read_json(tmp)
        return _comparable_islands(j), j.get("materials")
    except Exception as e:
        print(f"[warn] 读基线失败: {e}")
        return None, None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return 1
    prod = os.path.abspath(argv[0])
    if not os.path.exists(prod):
        print(f"找不到产物: {prod}")
        return 1

    # 参数
    tag, outdir, json_out, baseline = "e1", os.path.abspath("reports/e1"), None, None
    purpose = "character"
    i = 1
    while i < len(argv):
        if argv[i] == "--tag":
            tag = argv[i + 1]; i += 2
        elif argv[i] == "--outdir":
            outdir = os.path.abspath(argv[i + 1]); i += 2
        elif argv[i] == "--json":
            json_out = os.path.abspath(argv[i + 1]); i += 2
        elif argv[i] == "--purpose":
            purpose = argv[i + 1]; i += 2
        elif argv[i] == "--baseline":
            baseline = os.path.abspath(argv[i + 1]); i += 2
        else:
            i += 1
    os.makedirs(outdir, exist_ok=True)

    ext = os.path.splitext(prod)[1].lower()
    if ext not in (".obj", ".glb"):
        print(f"不支持的格式: {ext}（E1 闸门只吃 .obj / .glb）")
        return 1
    print(f"\n===== E1 闸门聚合：{os.path.basename(prod)} =====")

    parts_json = os.path.join(outdir, f"{tag}_parts.json")
    n_parts = suspect = None
    n_err = n_warn = n_info = n_struct = None
    n_faces = n_verts = None
    uv_islands = n_mats = None

    # 1. part_peek（OBJ 侧件清单）
    if ext == ".obj":
        r = run(py_argv(registry.find_script(HERE, "part_peek.py"), prod, "--purpose", purpose, "--json", parts_json))
        print(r.stdout)
        if os.path.exists(parts_json):
            try:
                data = read_json(parts_json)
                # part_peek --json 顶层是「单元素 list 包 summary dict」，parts 在 dict 里
                if isinstance(data, list):
                    data = next((x for x in data if isinstance(x, dict)), {})
                plist = data.get("parts", [])
                n_parts = len(plist)
                suspect = sum(1 for p in plist if p.get("suspect"))
                # 分级计数（单一事实源 = part_peek.severity_of）：闸门只拦 ERR
                n_err = sum(1 for p in plist if p.get("severity") == "ERR")
                n_warn = sum(1 for p in plist if p.get("severity") == "WARN")
                n_info = sum(1 for p in plist if p.get("severity") == "INFO")
                n_struct = sum(1 for p in plist if p.get("severity_tag") == "STRUCTURAL")
                n_faces = int(data.get("faces") or 0)
                n_verts = int(data.get("verts") or 0)
            except Exception as e:
                print(f"[warn] 读 parts.json 失败: {e}")

    # 2. glb_uv_peek（UV/材质，GLB 侧）
    if ext == ".glb":
        r = run(py_argv(_script_path("tools/glb/glb_uv_peek.py"), prod))
        print(r.stdout)
        m = re.search(r"uv_islands=(\d+)", r.stdout)
        if m:
            uv_islands = int(m.group(1))
        m = re.search(r"materials=(\d+)", r.stdout)
        if m:
            n_mats = int(m.group(1))

    # 3. part_color 全模型正面图（补手指的主判据——纯 Python 测不出「缺件」）
    hand_png = os.path.join(outdir, f"{tag}_front.png")
    if os.path.exists(BLENDER):
        run(blender_argv(BLENDER, os.path.join(HERE, "part_color.py"), "--in", prod, "--outdir", outdir, "--tag", tag, "--views", "front", "--res", "700x900", factory_startup=True, exit_code="2"))
        # 手部判定用全模型正面图（part_color front）：T-pose 手在腰侧张开，五指/脚趾在 700x900 正面图上
        # 已清晰可数（tripo p2 小春实测）。不再跑易框偏的 --box 手部特写——三次实测全框到空气/躯干。
        # 目检位置：图高 60%~52%（手）、95% 以下（脚趾）两行像素带。
    else:
        print(f"\n[跳过 part_color] 找不到 Blender（设 RIGCHECK_BLENDER 环境变量）")

    def mark(ok):
        return "✅" if ok else ("❌" if ok is not None else "⬜ 待读数")

    # 闸门①：件健康——**只拦 ERR**（obj 才有；glb 走不了 part_peek）
    # WARN 不阻断：件数 >20 才额外提示（劣质生成别一次性冲进资产库），单件仍可采纳。
    empty = (n_faces == 0 or n_verts == 0 or n_parts == 0) if n_faces is not None else False
    g1 = None if n_err is None else (n_err == 0 and not empty)
    if empty:
        g1_txt = f"空网格（面 {n_faces} / 顶点 {n_verts} / 件 {n_parts}）——加载未完成或导出损坏"
    elif n_err is None:
        g1_txt = "仅 GLB，跳过（需 .obj 才能逐件体检）"
    else:
        g1_txt = f"ERR {n_err} / WARN {n_warn}（结构 {n_struct}） / INFO {n_info}（件 {n_parts}）"
        if n_struct:
            g1_txt += f" ⚠ 结构破损 {n_struct} 件（高密度非流形），建议局部修复或重摇，不阻断"
        if LIM.over("e1_gate", "warn_density", n_warn):
            g1_txt += f" ⚠ WARN {n_warn}>20，质检密度异常（不阻断单件，建议整批复核）"
    # 闸门②：UV 岛数 + 材质数（glb 才有；obj 需先导 glb）——**相对基线不恶化**（docs/195）
    base_isl = base_mat = None
    if baseline:
        if not os.path.exists(baseline):
            print(f"[warn] --baseline 不存在：{baseline}（按未比较处理）")
        else:
            base_isl, base_mat = baseline_uv(baseline)
            print(f"基线：{os.path.basename(baseline)} → 岛数 {base_isl} / 材质 {base_mat}")
    if uv_islands is None:
        g2, g2_txt = None, "仅 OBJ，跳过（需 .glb 才能读 UV/材质）"
    elif base_isl is None:
        g2, g2_txt = None, (f"岛数 {uv_islands} / 材质 {n_mats} —— 未比较"
                            f"（加 --baseline 上一版才判；绝对 {rigcheck_util.UV_ISLAND_GATE} 不是质量分，docs/192）")
    elif not base_isl:
        g2, g2_txt = True, f"岛数 0→{uv_islands} / 材质 {base_mat}→{n_mats}（基线零 UV，从无到有不算变差）"
    else:
        cap = int(base_isl * 1.05) + 1          # 向上取整 +1：给 5% 的量化余量
        ok_isl = uv_islands <= max(cap, base_isl)
        ok_mat = base_mat is None or (n_mats or 0) <= base_mat
        g2 = ok_isl and ok_mat
        g2_txt = (f"岛数 {base_isl}→{uv_islands}（上限 {cap}）/ 材质 {base_mat}→{n_mats}"
                  + ("" if ok_mat else " 材质增加"))
        if not ok_isl:
            g2_txt += f" 岛数恶化 {uv_islands - base_isl:+d}"
    # 闸门③：手指——只能目检手部特写，脚本测不出「缺件」，诚实标待目检
    g3_txt = hand_png if os.path.exists(hand_png) else "未生成（缺 Blender）"

    print(f"""
===== E1 判据汇总（读数非模板）=====
  {'✅' if g1 else '❌' if g1 is not None else '⬜'} 件健康（part_peek）: {g1_txt}
  {'✅' if g2 else '❌' if g2 is not None else '⬜'} UV/材质（glb_uv_peek）: {g2_txt}
  👁 手指（全模型正面图目检，脚本测不出「缺件」）: {g3_txt}
     → 打开正面图：双手腰部两侧张开，每手数到 5 根手指 + 脚趾分明 = 补上；无指球桩 = FAIL
三条全过 → E1 PASS，此法推广；任一 FAIL → 记 docs/603「❌ 不值」栏，改走换 prompt/多视角整件重生成
→ 本轮自动结论：{'❌ 拦下（有 ERR 或空网格），不进 S4/S5' if (g1 is False or g2 is False) else '✅ 放行（手指仍需目检）'}
产物落 {outdir}/
""")

    # 机读输出（自动化消费口径，别扒 stdout）
    if json_out:
        doc = {
            "file": prod, "tag": tag,
            "gates": {
                "part_health": None if g1 is None else {"pass": g1, "err": n_err, "warn": n_warn, "info": n_info, "suspect": suspect, "parts": n_parts},
                "uv_material": (None if uv_islands is None else {
                    "pass": g2, "uv_islands": uv_islands, "materials": n_mats,
                    # pass 可空 = 未比较（没给 --baseline）；自动化消费方别把 null 读成失败
                    "rule": "relative_baseline" if base_isl else "uncompared",
                    "baseline": None if base_isl is None else {
                        "uv_islands": base_isl, "materials": base_mat,
                        "cap_islands": int(base_isl * 1.05) + 1 if base_isl else None},
                }),
                "fingers_visual": {"png": g3_txt if os.path.isabs(g3_txt) else None},
            },
        }
        write_json(json_out, doc, indent=1)
        print(f"json → {json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
