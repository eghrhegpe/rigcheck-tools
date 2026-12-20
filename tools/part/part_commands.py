"""Adapters from run.py namespaces to the part tools’ standalone argument lists."""


def cmd_partblender(a) -> int:
    """GSD 审核工作台 P0-b / P2：用本机 Blender 真导入一遍，逐面核对面号，并出六向正交渲染。

    为什么（docs/908）：906 的面号门全在纯 Python 自证；真正被人工拿来看图的是 Blender/第三方 loader。
    它一旦导入时三角化、合并顶点、按 `o` 段重排，面号整体错位，确认就变成确认一份错的图。
    """
    from tools.part import part_blender_check
    argv = [a.path]
    for flag in ("manifest", "reconciled", "render", "out"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    if getattr(a, "sample", None) is not None:
        argv += ["--sample", str(a.sample)]
    if getattr(a, "seed", None) is not None:
        argv += ["--seed", str(a.seed)]
    return part_blender_check.main(argv)


def cmd_partadjudicate(a) -> int:
    """G3.1 人工语义裁决：把一次人工结论按状态机落成新版本，旧版留档、绝不覆盖。

    为什么（docs/909）：只靠 draft/confirmed 两态，审核者发现错分区只能直接改语义，
    历史被抹掉，等于把「曾经确认过一个错方案」的证据销毁。
    """
    from tools.part import part_adjudicate
    argv = []
    if getattr(a, "queue", False):
        argv += ["--queue"]
    if getattr(a, "dry_run", False):
        argv += ["--dry-run"]
    if getattr(a, "decision", None):
        argv += ["--decision", str(a.decision)]
    for flag in ("manifest", "out", "history_dir"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag.replace("_", "-"), str(v)]
    if getattr(a, "path", None):
        argv.insert(0, str(a.path))
    return part_adjudicate.main(argv)


def cmd_partbinding(a) -> int:
    """G4 硬门禁：绑定计划必须逐条反查到 confirmed region + 完全相等的原始面集 + 同一资产 SHA。

    为什么（docs/909 §五）：「计划里没有 unknown」不等于覆盖完整，也不等于绑对了；
    错绑在渲染里只表现为「某块布跟着错骨头动」，事后极难反查。
    """
    from tools.part import part_binding
    argv = [str(a.path)]
    for flag in ("reconciled", "manifest"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    return part_binding.main(argv)


def cmd_partseg(a) -> int:
    """结构候选切分（不命名）：折角+连通性切块，给人工一个可指着说的边界。

    为什么（docs/911）：蕾娜 z=0 对切被否之后，正确分界不能再用另一个坐标平面去猜；
    折角缝是网格自身的结构事实，块内无 >crease_deg 的折角，边界可以指着说。
    """
    from tools.part import part_seg
    argv = [str(a.path)]
    for flag in ("manifest", "out"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    if getattr(a, "crease", None) is not None:
        argv += ["--crease", str(a.crease)]
    if getattr(a, "min_faces", None) is not None:
        argv += ["--min-faces", str(a.min_faces)]
    return part_seg.main(argv)


def cmd_partmeasure(a) -> int:
    """身体尺寸读数（不命名）：腰围/腿长/脚长的可复算代理量。

    为什么（docs/914）：人工签 region 要用独立物理量纲做旁证——带子多厚、脚多长、
    鞋口高度合不合理。读数只给数，不给 semantics。
    """
    from tools.part import part_measure
    argv = [str(a.path)]
    for flag in ("out",):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    if getattr(a, "step", None) is not None:
        argv += ["--step", str(a.step)]
    if getattr(a, "waist_band", None):
        argv += ["--waist-band", a.waist_band]
    if getattr(a, "min_verts", None) is not None:
        argv += ["--min-verts", str(a.min_verts)]
    return part_measure.main(argv)


def cmd_partsymmetry(a) -> int:
    """左右不对称读数：面积 delta + 镜像形状远点占比（不命名、不下语义结论）。

    为什么（docs/917）：AI 生成网格左右不对称是常态，难点在**发现**而不是解释。
    合成夹具定真值（tests/fixtures/symmetry），真实资产只给带级线索。
    """
    from tools.part import part_symmetry
    argv = [str(a.path)]
    if getattr(a, "bands", None):
        argv += ["--bands", a.bands]
    if getattr(a, "flag", None) is not None:
        argv += ["--flag", str(a.flag)]
    if getattr(a, "out", None):
        argv += ["--out", str(a.out)]
    return part_symmetry.main(argv)


def cmd_partsymmissing(a) -> int:
    """镜像缺失候选：把一侧已选面镜像到对侧，产出**待人工审查**的原始面号集合。

    注意：不认领。3.5mm 只是候选对应阈值，结果必须过六视图逐面判定。
    """
    from tools.part import part_sym_missing
    argv = [str(a.path), str(a.override)]
    if getattr(a, "band", None):
        argv += ["--band", a.band]
    if getattr(a, "tol", None) is not None:
        argv += ["--tol", str(a.tol)]
    if getattr(a, "out", None):
        argv += ["--out", str(a.out)]
    return part_sym_missing.main(argv)


def cmd_partaxis(a) -> int:
    """旧 z 轴读数失效闸：只有 axis_audit.status=='VERIFIED' 的记录可被下游消费。

    为什么（docs/913/914）：作废≠删除；文件留档，但旧高度/接地/观察窗读数不得再被引用。
    """
    from tools.part import part_axis
    argv = ["--scan", str(a.path)]
    if getattr(a, "out", None):
        argv += ["--out", str(a.out)]
    return part_axis.main(argv)


def cmd_partreview(a) -> int:
    """GSD 审核工作台 P0/P1：面号保真门 + 只读 proxy（不焊接/不重排/不三角化）。

    为什么（docs/906）：人工签署语义的全部价值压在 `region.source_faces → 原始面号` 上；
    Blender 导入顺序若错一位，确认就变成确认一份错的图。本机无 Blender，先把不依赖它的半段焊死。
    """
    from tools.part import part_review
    argv = [a.path]
    if getattr(a, "reconciled", None):
        argv += ["--reconciled", a.reconciled]
    if getattr(a, "check", False):
        argv += ["--check"]
    if getattr(a, "proxy", None):
        argv += ["--proxy", a.proxy]
    if getattr(a, "audit", False):
        argv += ["--audit"]
    if getattr(a, "sample", None):
        argv += ["--sample", str(a.sample)]
    if getattr(a, "seed", None) is not None:
        argv += ["--seed", str(a.seed)]
    if getattr(a, "out", None):
        argv += ["--out", a.out]
    return part_review.main(argv)


def cmd_partregion(a) -> int:
    """GSD 阶段三：语义区域层（region）与人工裁决合并（只读资产）。

    为什么（docs/905）：壳 ≠ 语义。蕾娜 1 壳有多个语义区，百可花多壳同属一个裙身，
    唯一公共锚点是原始面索引；region 只由人工/视觉裁决产生，几何候选仅作证据。
    """
    from tools.part import part_region
    if getattr(a, "check", False):
        argv = [a.path, "--manifest", a.manifest, "--check"]
    else:
        argv = [a.path, "--overrides", a.overrides]
        if getattr(a, "out", None):
            argv += ["--out", a.out]
    if getattr(a, "candidates", None):
        argv += ["--candidates", a.candidates]
    return part_region.main(argv)


def cmd_partclassify(a) -> int:
    """GSD 阶段二：几何候选规则（只提候选、不写结论，manifest 保持 unknown）。

    为什么单开一层（docs/904）：语义结论必须能被推翻，所以候选落在**独立文件**
    candidates.json，绑 manifest 的 sha；方向性语义（前后/左右/内外）几何层一律不准出。
    """
    from tools.part import part_classify
    if getattr(a, "check", False):
        argv = [a.path, "--check"] + ([a.manifest] if getattr(a, "manifest", None) else [])
    else:
        argv = [a.path] + (["--out", a.out] if getattr(a, "out", None) else [])
    return part_classify.main(argv)


def cmd_partmanifest(a) -> int:
    """GSD 第一阶段面级基线：obj → manifest + G1 覆盖率断言（只读，不改资产，不开 Blender）。

    为什么（2026-12-14，docs/903）：绑定真正的前置不是「怎么拆」，而是
    「每个原始面去了哪里、属于哪个版本」。本命令只回答这个，不做任何语义推断：
    壳体一律 semantic=unknown / confidence=0 / binding_role=null，等识别器来填。
    """
    from tools.part import part_manifest
    argv = [a.path, "--check"] if getattr(a, "check", False) else [a.path]
    if getattr(a, "out", None) and not getattr(a, "check", False):
        argv += ["--out", a.out]
    return part_manifest.main(argv)
