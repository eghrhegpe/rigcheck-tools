# Rigcheck

[![CI](https://github.com/eghrhegpe/rigcheck-tools/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/eghrhegpe/rigcheck-tools/actions/workflows/ci.yml)
[中文指南](README.zh-CN.md) · [Tool catalog](TOOL_CATALOG.txt) · [MIT license](LICENSE)

**Find mesh and rig defects in AI-generated 3D characters before you animate them.** Rigcheck checks a GLB against a target budget, identifies broken skin weights, and writes a JSON report with locations you can inspect in a modeling tool.

Start with the bundled test rig. It has just two bones, and **eight vertices have no bone influence at all**. The report tells you exactly which eight.

## Try the broken rig

Use Python 3.10+ in a fresh virtual environment. The demo runs without Blender, an API key, or any other repository. Keep the checkout in place because the CLI loads its tools from source.

```sh
git clone https://github.com/eghrhegpe/rigcheck-tools.git
cd rigcheck-tools
python -m pip install -e .
rigcheck quickcheck fixtures/demo/demo_bad_rig.glb --target quest
```

**Expect `FAIL` and exit code `1`.** The [fixture generator](fixtures/demo/make_demo_glb.py) deliberately creates these defects. The terminal explanations are in Chinese. Open `.quickcheck/quickcheck.json` and look under `structure.findings` for the diagnostic codes.

| Finding | What the demo shows | What to do in Blender |
| --- | --- | --- |
| `UNWEIGHTED_VERTS` · FAIL | Vertices 0–7 have zero total weight. | Assign them to the intended deform bones before normalizing. |
| `WEIGHT_SUM` · FAIL | 32 rows have weights that do not sum to one, including those eight. | Normalize the affected weights and check the result in a pose. |
| `TOO_DOMINANT` · WARN | One joint carries almost all the weight. | Check whether the mesh should move as a rigid piece. |
| Triangle budget · WARN | 7,938 triangles exceed Rigcheck’s `quest` preset by 438. | Review the target and reduce geometry if necessary. |

To inspect the affected indices, start Python in the same directory and run

```python
import json
from pathlib import Path

report = json.loads(Path(".quickcheck/quickcheck.json").read_text(encoding="utf-8"))
for finding in report["structure"]["findings"]:
    if finding["code"] == "UNWEIGHTED_VERTS":
        print(finding["where"]["verts"])
```

Expected output is `[0, 1, 2, 3, 4, 5, 6, 7]`. For large findings, `where.count` gives the total and the report includes up to 64 example locations. Findings without a reliable location omit `where`.

For the local Playground, run `python playground/preview.py` (requires the Viewer Three.js files). With `fixtures/uv/weld_reference/ref.obj`, open the UV explorer, select island #3 and neighbor #4, and compare midpoint snap with rigid alignment. Rigid alignment is preview only. Apply an accepted snap, leave the UV explorer, then undo from the preview header. Browser trials and diagnosis JSON do not write the source OBJ or grant formal acceptance.

## Check your own GLB in CI

```sh
rigcheck quickcheck character.glb --target pc --strict --json --out reports/character
```

Replace `character.glb` with your file. This prints a JSON summary and saves the full report, including the source record, to `reports/character/quickcheck.json`. Use a separate output directory per asset.

| Exit | Meaning |
| --- | --- |
| `0` | The check passed or returned warnings in default mode. |
| `1` | The asset failed, or `--strict` promoted a warning to a failing exit code. |
| `2` | The check could not complete. Check the input path, file format and output permissions. |

[Quickcheck](core/quickcheck.py) lists skipped checks explicitly. A passing result covers only the checks that ran. Run Blender probes separately for deformation, rendered views and motion.

## Three defects that simple counts can miss

These small, synthetic cases exercise separate tools. Run them from the repository root with the same Python environment as the demo.

### A triangle passes through a solid with all three corners outside

Vertex sampling reports **0 mm** in a [triangle-through-cube test](tests/test_true_depth.py). Sampling the face center finds **5 mm** of penetration. This is a sampled depth for this fixture. Even the denser sampling mode can miss intersections.

```sh
python tests/test_true_depth.py
```

The suite also compares accelerated nearest-point and ray queries with brute-force results. A [historical benchmark](https://github.com/eghrhegpe/rigcheck-tools/commit/a4f5495c) recorded a visibility analysis dropping from 45 s to 1.7 s with identical CSV and JSON output. That timing came from a separate workload. The command above checks correctness.

### Two UV triangles touch along an edge

A shared edge has zero overlap area. Flagging it would send artists after valid seams. The [UV tests](tests/test_uv_injectivity.py) distinguish edge and corner contact from positive-area overlap, including a tiny overlap of about **4.05 × 10⁻¹³** square UV units at the test tolerance.

```sh
python tests/test_uv_injectivity.py
```

### A pose edit moves contacts without changing the total

Both versions in the [paired-contact test](tests/test_pose_contact_ab.py) have **30** severe visible contacts. Comparing triangle pairs reveals **15 removed and 15 added**. Limiting the report to one example leaves those counts intact.

```sh
python tests/test_pose_contact_ab.py
```

This tests the comparison logic with synthetic records. Comparing real poses with [the Blender tool](pose/pose_pair_delta.py) requires matching rigs and triangle order. Sampled poses cannot establish that an entire animation is collision-free.

## Explore the project

- [Defect viewer](defect_viewer/) — browse reports and inspect findings in 3D. The [correspondence check](tools/viewer/viewer_vertex_correspondence.py) verifies mesh indexing before highlighting vertices.
- [Tool catalog](TOOL_CATALOG.txt) — find specialist checks for geometry, UVs, skeletons and export.
- [Chinese operator guide](README.zh-CN.md) — set up the full workspace, run Blender probes and interpret diagnostic limits.
- [Workflow documentation](https://github.com/eghrhegpe/AI-3d-model-library) and [report data](https://github.com/eghrhegpe/rigcheck-data) — companion repositories for the full pipeline. Some workflows also require private production assets.

<details>
<summary>View the tool browser and launch it in a full workspace</summary>

![Rigcheck’s web console showing tools grouped by category](https://raw.githubusercontent.com/eghrhegpe/AI-3d-model-library/927d30cf5e0c42b215d11ed3da1f0bfdc4389dbb/docs/assets/viewer-tools.png)

From the parent workspace with this checkout named `_rigcheck` and report data in `_rigcheck/reports`, run

```sh
python3 _rigcheck/run.py serve --port 9000
```

</details>

## Contribute a reproducible case

Include the command, Python and Blender versions where relevant, expected behavior, and the smallest shareable fixture. A nearby case that should pass helps catch false positives. Review report paths and asset names before posting them publicly.

```sh
python tests/test_quickcheck.py
python run.py pkgcheck
```

The [package check](core/pkgcheck.py) verifies the CLI entry point, sample integrity and README commands. See the [CI workflow](.github/workflows/ci.yml) for the wider regression suite.

Engineering governance: [Python source growth audit (2026-12-21)](bind/PYTHON_GROWTH_AUDIT_20261221.md).

## License

The code and generated demo are available under the [MIT License](LICENSE). Character models and textures in companion projects have separate rights and permissions.
