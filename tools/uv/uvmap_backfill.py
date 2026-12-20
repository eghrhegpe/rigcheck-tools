"""补 UV 判读页缺失的 UV 岛分色图（reports/uv/<资产>/<读数stem>_uvmap.png）。

背景（docs/749）：全模型 17 条三问几何件里 9 条当年只写了 JSON 没出 uvmap，
three 视图呈白剪影。reports 是账仓、PNG 是可重跑「料」不进 git（reports/.gitignore:16），
所以不写读数 JSON、不碰账仓 tracked 文件，只按后端 _uv_map_fallback 的同名口径补图。

用法：
  python _rigcheck/uvmap_backfill.py            # dry-run：列出待补件
  python _rigcheck/uvmap_backfill.py --apply    # 实际生成 1024 PNG
  python _rigcheck/uvmap_backfill.py --apply --asset 千恋万花-朝武芳乃   # 限定资产

判据：三问产物字段（同 uvReadKind）+ 几何可读（同源 GLB 有 POSITION/TEXCOORD_0）
+ 有贴图可算密度（textures>0，否则 glb_uv_peek 按设计不出分色图——白模白剪影属预期）
+ 缺同 stem uvmap。已有图一律跳过，不覆盖（账仓 mtime/内容不动）。
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402

import os, sys, glob, argparse

HERE = str(TOOL_REPO_ROOT)
ROOT = str(REPO_ROOT)
from proc_io import read_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402  （直跑件打印 ✓⚠→ 的 GBK 兜底，docs/143 #6）
ensure_utf8_stdio()

from tools.glb import glb_uv_peek
from tools.viewer import viewer_serve as vs

THREEQ = ("verdict_code", "island_density", "texel_density_px_per_m", "textures",
          "tex_desc", "total_texels", "worst_islands_world", "uv_area_sum")


def targets(asset=None):
    """返回 [(资产, JSON文件名, GLB路径, 目标PNG路径)]，只含真正缺图的几何件。"""
    out = []
    adirs = [asset] if asset else sorted(os.listdir(os.path.join(vs.REPORTS, "uv")))
    for adir in adirs:
        udir = os.path.join(vs.REPORTS, "uv", adir)
        if not os.path.isdir(udir):
            continue
        for fp in sorted(glob.glob(os.path.join(udir, "*.json"))):
            try:
                c = read_json(fp)
            except Exception:
                continue
            if c.get("tool") == "uv_area_budget.py":
                continue
            if not any(k in c for k in THREEQ):
                continue
            # 无贴图件：glb_uv_peek 无 isl_rows → 不出图，3D 白剪影是预期（docs/749 边界），
            # 不算「可补缺口」。不靠文件后缀，靠读数的 textures 字段（与 uvReadKind 同口径）。
            if not c.get("textures"):
                continue
            base = os.path.basename(fp)
            stem = os.path.splitext(os.path.basename(str(c.get("file") or "")))[0]
            if not stem:
                stem = base[:-5] if base.lower().endswith(".json") else base
            mesh = vs._uv_mesh(adir, stem)          # 同源 GLB + 归一化改名兜底，与判读页同口径
            if "error" in mesh:
                continue
            # 后端 _uv_map_fallback 按 JSON 文件名找 PNG（去掉 .json / _uv 尾）
            jstem = base[:-5] if base.lower().endswith(".json") else base
            if jstem.lower().endswith("_uv"):
                jstem = jstem[:-3]
            png = os.path.join(udir, jstem + "_uvmap.png")
            if os.path.isfile(png):
                continue
            # GLB 绝对路径：_uv_mesh 返回的是 repo 相对路径
            glb = os.path.join(ROOT, mesh["source"].replace("/", os.sep))
            if not os.path.isfile(glb):
                continue
            out.append((adir, base, glb, png))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="实际生成 PNG（默认只 dry-run）")
    ap.add_argument("--asset", help="限定资产目录名")
    a = ap.parse_args()
    rows = targets(a.asset)
    if not rows:
        print("无待补件")
        return 0
    print(f"{'模式':<8} {'资产':<28} {'读数':<44} {'GLB':<50} PNG")
    for adir, base, glb, png in rows:
        print(f"{'生成' if a.apply else '预览':<8} {adir:<28} {base:<44} "
              f"{os.path.relpath(glb, ROOT):<50} {os.path.basename(png)}")
    print(f"\n共 {len(rows)} 件。", "已生成" if a.apply else "加 --apply 实际生成")
    if a.apply:
        ok, fail = 0, 0
        for adir, base, glb, png in rows:
            try:
                glb_uv_peek.main(glb, uvmap_out=png)   # 默认 1024，逐岛密度分色
                # main 在 isl_rows 空时静默跳绘仍返回 None——查文件才算真成功，
                # 否则「无贴图但 textures 字段误写」会把缺口报成已补。
                if os.path.isfile(png) and os.path.getsize(png) > 0:
                    ok += 1
                else:
                    print(f"FAIL {adir}/{base}: 未产出 PNG（GLB 可能无贴图可算密度）",
                          file=sys.stderr)
                    fail += 1
            except Exception as e:
                print(f"FAIL {adir}/{base}: {e}", file=sys.stderr)
                fail += 1
        print(f"结果：成功 {ok}，失败 {fail}")
        return 1 if fail else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
