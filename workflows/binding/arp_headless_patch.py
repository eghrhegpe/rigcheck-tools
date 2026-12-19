"""arp_headless_patch.py — 让 Auto-Rig Pro 能在 `blender -b` 下 import / 跑 append_arp

两处 vendor 补丁，都只影响无头后台，不影响 GUI 使用：

1) src/reset_all_controllers.py 末尾在 import 期直接调 `reset_all_controllers()`，
   里面读 `bpy.context.active_object`。`-b` 启动时拿到的是 `_RestrictContext`，
   连这个属性都没有 → AttributeError → **整个 auto_rig_pro 包 import 失败**，
   `bpy.ops.arp.*` 一个都不注册。表现为 `bpy.ops.arp.append_arp` 报
   "could not be found"，很容易误判成版本不兼容。

2) src/auto_rig.py 里两处 `bpy.context.space_data.overlay.show_relationship_lines`：
   后台没有 space_data（None），append 到一半抛异常。

幂等：已打过就跳过。文件是 CRLF，按字节处理，别用普通字符串精确匹配。

    python _rigcheck/arp_headless_patch.py "D:/GameDev/sandbox/arp_addons"
"""
import os
import pathlib
import re
import sys

MARK = "headless_patch"


def _step(target, status, detail):
    """每一步的结果都长成同一个形状：机器读 status，人读 detail。"""
    return {"target": target, "status": status, "detail": detail}


def patch_reset(root: pathlib.Path) -> dict:
    p = root / "auto_rig_pro" / "src" / "reset_all_controllers.py"
    raw = p.read_bytes().decode("utf-8")
    if MARK in raw:
        return _step("reset_all_controllers", "already", "已打过")
    pat = re.compile(r"^reset_all_controllers\(\)\s*$", re.M)
    m = pat.search(raw)
    if not m:
        return _step("reset_all_controllers", "not_found", "未找到裸调用（版本可能变了）")
    guard = (
        "import bpy as _bpy\n"
        "try:\n"
        "    if _bpy.context.active_object is not None and _bpy.context.active_object.type == 'ARMATURE':\n"
        "        reset_all_controllers()\n"
        "except AttributeError:\n"
        "    pass  # [headless_patch] -b 的 import 期是 _RestrictContext，连 active_object 都没有\n"
    )
    if "import bpy as _bpy" in raw:
        guard = guard.replace("import bpy as _bpy\n", "", 1)
    raw = raw[:m.start()] + guard.rstrip("\n") + raw[m.end():]
    p.write_bytes(raw.encode("utf-8"))
    return _step("reset_all_controllers", "applied", "已打 1 处")


def patch_space_data(root: pathlib.Path) -> dict:
    p = root / "auto_rig_pro" / "src" / "auto_rig.py"
    raw = p.read_bytes().decode("utf-8")
    if MARK in raw:
        return _step("auto_rig", "already", "已打过")
    pat = re.compile(r"^( *)(bpy\.context\.space_data\.overlay\.show_relationship_lines = False)\s*$", re.M)

    def rep(m):
        ind = m.group(1)
        return (f"{ind}try:\n"
                f"{ind}    {m.group(2)}\n"
                f"{ind}except AttributeError:\n"
                f"{ind}    pass  # [headless_patch] 后台 space_data 是 None，不吞会中断 append\n")

    out, n = pat.subn(rep, raw)
    if n == 0:
        return _step("auto_rig", "not_found", "未找到目标片段")
    p.write_bytes(out.encode("utf-8"))
    return _step("auto_rig", "applied", f"已打 {n} 处")


def main():
    argv = list(sys.argv[1:])
    # `--json <path>`：这脚本此前只 print「已打 2 处」这种人话，机器读不了——
    # 幂等补丁到底打了没有、哪一步没找到片段，全得靠人看终端。
    json_out = None
    if "--json" in argv:
        i = argv.index("--json")
        json_out = argv[i + 1] if len(argv) > i + 1 else "arp_headless_patch.json"
        del argv[i:i + 2]
    arg = argv[0] if argv else os.environ.get("ARP_ADDON_DIR", "")
    if not arg:
        print("用法: arp_headless_patch.py <含 auto_rig_pro 的目录>（或设 ARP_ADDON_DIR）[--json out.json]")
        return 2
    root = pathlib.Path(arg)
    if not (root / "auto_rig_pro").is_dir():
        print(f"没找到 {root}/auto_rig_pro")
        return 2
    steps = [patch_reset(root), patch_space_data(root)]
    for st in steps:
        print(f"{st['target']}: {st['detail']}")
    if json_out:
        from rigcheck_util import emit_json
        emit_json({"root": str(root), "steps": steps,
                   "verdict": "PASS" if all(s["status"] in ("applied", "already") for s in steps)
                              else "FAIL"},
                  json_out, echo=False)
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
