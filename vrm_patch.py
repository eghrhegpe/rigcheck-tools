"""vrm_patch：给已导出的 GLB 注入 VRMC_vrm(V1.0) 扩展，产出可被 VRM 生态识别的 .vrm.glb。

为什么不用插件导出：vrm 插件（3.x）在 Blender 5.2 的 glTF 导出器上**不写扩展**——
设好 humanoid 映射后导出，字节与普通 GLB 完全一致（size 相同、sha 相同、extensionsUsed=None）。
而它的**导入**端是好的，所以本支反过来：自己写 JSON，再用插件导入做回读验证。

口径：只注入 humanoid + meta，不动网格/权重/动画；弹簧、表情、第三人称留空（后续再补）。

用法：python3 _rigcheck/vrm_patch.py <in.glb> <out.vrm.glb> [--name 名称] [--version v17]
"""
import json
import struct
import sys


def main():
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = {}
    for i, a in enumerate(sys.argv[1:]):
        if a.startswith("--"):
            opts[a[2:]] = sys.argv[i + 2] if i + 2 < len(sys.argv) else ""
    SRC, OUT = argv[0], argv[1] if len(argv) > 1 else argv[0]
    NAME = opts.get("name", "莲-常服")  # name-ok: CLI 默认展示名，保持历史默认行为
    VER = opts.get("version", "v17")

    MAP = {
        "hips": "DEF-hips", "spine": "DEF-spine", "chest": "DEF-chest",
        "neck": "DEF-neck", "head": "Head",
        "leftShoulder": "DEF-clavicle.L", "leftUpperArm": "DEF-upper_arm.L",
        "leftLowerArm": "DEF-forearm.L", "leftHand": "DEF-hand.L",
        "leftUpperLeg": "DEF-thigh.L", "leftLowerLeg": "DEF-shin.L", "leftFoot": "DEF-foot.L",
        "leftToes": "DEF-toe.L",
        "rightShoulder": "DEF-clavicle.R", "rightUpperArm": "DEF-upper_arm.R",
        "rightLowerArm": "DEF-forearm.R", "rightHand": "DEF-hand.R",
        "rightUpperLeg": "DEF-thigh.R", "rightLowerLeg": "DEF-shin.R", "rightFoot": "DEF-foot.R",
        "rightToes": "DEF-toe.R",
    }
    REQUIRED = ["hips", "spine", "chest", "neck", "head",
                "leftUpperLeg", "leftLowerLeg", "leftFoot",
                "rightUpperLeg", "rightLowerLeg", "rightFoot",
                "leftUpperArm", "leftLowerArm", "leftHand",
                "rightUpperArm", "rightLowerArm", "rightHand"]

    b = open(SRC, "rb").read()
    magic, ver, total = struct.unpack("<III", b[:12])
    assert magic == 0x46546C67, "不是 GLB"
    off, js, binchunk = 12, None, None
    while off < total:
        clen, ctype = struct.unpack("<II", b[off:off + 8])
        chunk = b[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8"))
        elif ctype == 0x004E4942:
            binchunk = chunk
        off += 8 + clen

    names = {}
    for i, n in enumerate(js.get("nodes", [])):
        if "name" in n:
            names.setdefault(n["name"], i)

    human = {}
    missing = []
    OPTIONAL = {"leftToes", "rightToes"}
    for hb, bone in MAP.items():
        if bone in names:
            human[hb] = {"node": names[bone]}
        elif hb in OPTIONAL:
            continue
        else:
            missing.append(bone)
    if missing:
        raise SystemExit("FATAL 节点里找不到骨: %s" % missing)
    lack = [r for r in REQUIRED if r not in human]
    if lack:
        raise SystemExit("FATAL VRM 必需骨缺失: %s" % lack)

    js.setdefault("extensionsUsed", [])
    if "VRMC_vrm" not in js["extensionsUsed"]:
        js["extensionsUsed"].append("VRMC_vrm")
    if "VRMC_vrm" not in js["extensionsUsed"]:
        js["extensionsUsed"].append("VRMC_vrm")
    exts = js.get("extensions")
    if not isinstance(exts, dict):
        exts = {}
        js["extensions"] = exts
    exts["VRMC_vrm"] = {
        "specVersion": "1.0",
        "meta": {
            "name": NAME,
            "version": VER,
            "authors": ["rigcheck"],
            "licenseUrl": "https://vrm.dev/licenses/1.0/",
            "avatarPermission": "everyone",
            "allowExcessivelyViolentUsage": False,
            "allowExcessivelySexualUsage": False,
            "commercialUsage": "personalNonProfit",
            "allowPoliticalOrReligiousUsage": False,
            "allowAntisocialOrHateUsage": False,
            "creditNotation": "required",
            "allowRedistribution": False,
            "modification": "prohibited",
        },
        "humanoid": {"humanBones": human},
    }

    payload = json.dumps(js, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    payload += b" " * ((4 - len(payload) % 4) % 4)
    out = bytearray()
    out += struct.pack("<III", 0x46546C67, 2, 0)     # 占位，稍后回填
    out += struct.pack("<II", len(payload), 0x4E4F534A) + payload
    if binchunk:
        out += struct.pack("<II", len(binchunk), 0x004E4942) + binchunk
    out[8:12] = struct.pack("<I", len(out))
    open(OUT, "wb").write(bytes(out))
    # 自检：回读新文件，确认扩展、必需骨、节点名一一对应
    rb = open(OUT, "rb").read()
    L2 = struct.unpack("<I", rb[8:12])[0]
    off2, js2 = 12, None
    while off2 < L2:
        clen, ctype = struct.unpack("<II", rb[off2:off2 + 8])
        if ctype == 0x4E4F534A:
            js2 = json.loads(rb[off2 + 8:off2 + 8 + clen].decode("utf-8"))
        off2 += 8 + clen
    ext2 = (js2.get("extensions") or {}).get("VRMC_vrm") or {}
    hb2 = (ext2.get("humanoid") or {}).get("humanBones", {})
    assert "VRMC_vrm" in js2.get("extensionsUsed", []), "extensionsUsed 缺 VRMC_vrm"
    assert len(hb2) == len(human), "humanBones 数量不一致"
    for k, v in hb2.items():
        assert js2["nodes"][v["node"]]["name"] == MAP[k], "节点名对不上: %s" % k
    print("VP in=%d out=%d bones=%d ext=%s check=OK" % (len(b), len(out), len(human), js2["extensionsUsed"]))


if __name__ == "__main__":
    main()
