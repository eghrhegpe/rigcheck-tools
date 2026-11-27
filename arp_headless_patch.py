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
import pathlib
import re
import sys

MARK = "headless_patch"


def patch_reset(root: pathlib.Path) -> str:
    p = root / "auto_rig_pro" / "src" / "reset_all_controllers.py"
    raw = p.read_bytes().decode("utf-8")
    if MARK in raw:
        return "reset_all_controllers: 已打过"
    pat = re.compile(r"^reset_all_controllers\(\)\s*$", re.M)
    m = pat.search(raw)
    if not m:
        return "reset_all_controllers: 未找到裸调用（版本可能变了）"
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
    return "reset_all_controllers: 已打"


def patch_space_data(root: pathlib.Path) -> str:
    p = root / "auto_rig_pro" / "src" / "auto_rig.py"
    raw = p.read_bytes().decode("utf-8")
    if MARK in raw:
        return "auto_rig: 已打过"
    pat = re.compile(r"^( *)(bpy\.context\.space_data\.overlay\.show_relationship_lines = False)\s*$", re.M)

    def rep(m):
        ind = m.group(1)
        return (f"{ind}try:\n"
                f"{ind}    {m.group(2)}\n"
                f"{ind}except AttributeError:\n"
                f"{ind}    pass  # [headless_patch] 后台 space_data 是 None，不吞会中断 append\n")

    out, n = pat.subn(rep, raw)
    if n == 0:
        return "auto_rig: 未找到目标片段"
    p.write_bytes(out.encode("utf-8"))
    return f"auto_rig: 已打 {n} 处"


def main():
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "D:/GameDev/sandbox/arp_addons")
    if not (root / "auto_rig_pro").is_dir():
        print(f"没找到 {root}/auto_rig_pro")
        return 2
    print(patch_reset(root))
    print(patch_space_data(root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
