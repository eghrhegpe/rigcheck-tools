"""Serve only the public playground files on loopback. Run with Python 3.10+."""
import argparse
import shutil
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
ROOT = TOOL_REPO_ROOT
from proc_io import write_json
from rigcheck_util import BUDGET_TIERS, BIND_BLOCK_TRI, BONES_MIN
from tools.rig.rig_families import TOO_DOMINANT_PCT


def stage(out):
    viewer = ROOT / "defect_viewer"
    for name in ("index.html", "style.css", "inspect.mjs", "inspectMesh.mjs", "inspectMaterial.mjs", "inspectSelfint.mjs",
                 "inspectObj.mjs", "joinExport.mjs", "view.mjs", "app.mjs"):
        shutil.copyfile(HERE / name, out / name)
    for name in ("selection.js", "camera.js", "stage_core.js", "webgl_context_ui.js"):
        shutil.copyfile(viewer / "js" / name, out / name)
    shutil.copyfile(viewer / "js" / "evidence_semantics.mjs", out / "semantics.mjs")
    shutil.copyfile(viewer / "viewer.css", out / "viewer.css")
    for name in ("three.module.js", "three.core.js", "OrbitControls.js"):
        src = viewer / "vendor" / name
        if not src.is_file():
            version = (viewer / "THREE_VERSION").read_text().strip()
            raise SystemExit(f"Missing {src}. Install viewer dependencies from three@{version}.")
        shutil.copyfile(src, out / name)
    shutil.copyfile(ROOT / "fixtures/demo/demo_bad_rig.glb", out / "demo_bad_rig.glb")
    rules = dict(tiers=BUDGET_TIERS, block=BIND_BLOCK_TRI, minBones=BONES_MIN,
                 dominant=TOO_DOMINANT_PCT)
    write_json(out / "rules.json", rules)


class Static(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".mjs": "text/javascript"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="rigcheck-web-") as temp:
        stage(Path(temp))
        with ThreadingHTTPServer(("127.0.0.1", args.port), partial(Static, directory=temp)) as server:
            print(f"http://127.0.0.1:{server.server_port}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
