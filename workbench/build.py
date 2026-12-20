"""Build a read-only G1 snapshot from a single committed rigcheck-data tree."""
import argparse
import base64
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
from urllib.parse import quote

REPORT = re.compile(r"(.+?)-(v\d+(?:-.*)?)_g1gate\.json")
VERDICTS = {"BLOCKED", "PASS", "PASS_WITH_LIMITS", "UNVERIFIED"}
PIN = re.compile(r"[a-f0-9]{16,64}")

def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])

def row(path, raw, revision):
    path = PurePosixPath(path)
    match = REPORT.fullmatch(path.name)
    if len(path.parts) != 3 or path.parts[0] != "gate" or not match or ".." in path.parts:
        raise ValueError(f"invalid report path: {path}")
    name, version = match.groups()
    model = PurePosixPath(raw["file"])
    if model.is_absolute() or model.parts[:2] != ("rigcheck-assets",path.parts[1]) or ".." in model.parts or model.stem != path.stem.removesuffix("_g1gate"):
        raise ValueError(f"model/report mismatch: {path}")
    sha, verdict = raw["src_sha"], raw["verdict"]
    if not PIN.fullmatch(sha) or verdict not in VERDICTS:
        raise ValueError(f"unrecognized source tag or verdict: {path}")
    selected = {}
    checks = raw.get("checks", [])
    for item in checks:
        code = item.get("code")
        if code in {"SELF_INTERSECT", "WELD_STUCK", "UV_ABSENT"}:
            if code in selected:
                raise ValueError(f"duplicate check: {code} in {path}")
            selected[code] = {k:item[k] for k in ("code","level","detail","action","exec","evidence") if k in item}
    return {"asset":path.parts[1], "name":name, "version":version, "key":str(path),
            "source":f"https://github.com/eghrhegpe/rigcheck-data/blob/{revision}/{quote(str(path),safe='/')}",
            "model":model.name,"source_tag":sha, "rev":raw.get("g1gate_rev"),
            "verdict":verdict,"readout":{"before":raw["readouts"].get("components"),"after":raw["readouts"].get("weld_components")},
            "structure":[{k:item[k] for k in ("code","exec","level") if k in item}
                         for item in checks if str(item.get("code","")).startswith("STRUCT_")],
            "checks":selected}

THEME_TOKENS = (
    "--bg", "--bg-soft", "--panel", "--panel-2", "--line", "--tx", "--muted",
    "--accent", "--accent-soft", "--grad-primary", "--green", "--amber", "--red",
    "--warn-tx", "--warn-bg", "--warn-line", "--focus-ring", "--radius", "--radius-sm",
    "--radius-pill",
)

def theme_css(viewer_css):
    """Stage only the Viewer design variables; never import its page layout."""
    clean = re.sub(r"/\*.*?\*/", "", viewer_css, flags=re.S)
    root = re.match(r"\s*:root\s*\{([^{}]*)\}", clean)
    pairs = re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;{}]+);", root.group(1) if root else "")
    owned = {}
    for key, value in pairs:
        if key in THEME_TOKENS:
            if key in owned:
                raise ValueError(f"重复 Viewer 变量: {key}")
            owned[key] = value.strip()
    missing = set(THEME_TOKENS) - owned.keys()
    if missing:
        raise ValueError("缺少 Viewer 变量: " + ", ".join(sorted(missing)))
    return "/* Generated from defect_viewer/viewer.css */\n:root {\n" + "".join(
        f"  {key}:{owned[key]};\n" for key in THEME_TOKENS
    ) + "}\n"


def build(reports, revision, output, preview=None):
    revision = git(reports, "rev-parse","--verify",revision+"^{commit}").decode().strip()
    paths = git(reports,"ls-tree","-rz","--name-only",revision,"gate").decode().split("\0")
    cases = [row(p,json.loads(git(reports,"show",f"{revision}:{p}")),revision)
             for p in sorted(paths) if p.endswith("_g1gate.json")]
    if not cases or len(cases) != len({(r["asset"],r["name"],r["version"]) for r in cases}):
        raise ValueError("report catalog is empty or has duplicate case identities")
    output.mkdir(parents=True, exist_ok=True)
    for p in ("index.html","app.mjs","semantics.mjs","style.css"):
        shutil.copyfile(Path(__file__).with_name(p),output/p)
    viewer = Path(__file__).resolve().parents[1] / "defect_viewer" / "viewer.css"
    (output/"theme.css").write_text(theme_css(viewer.read_text(encoding="utf-8")),encoding="utf-8")
    if preview:
        images={Path(x["asset"]).name:x for x in json.loads(preview.read_text()) if x.get("image")}
        for r in cases:
            x=images.get(r["model"])
            if x and x["verifiedMeshSha"].startswith(r["source_tag"]) and x["image"].startswith("data:image/webp;base64,"):
                image=base64.b64decode(x["image"].split(",",1)[1],validate=True)
                if image.startswith(b"RIFF") and image[8:12]==b"WEBP":
                    name="preview-"+r["source_tag"]+".webp"
                    (output/name).write_bytes(image)
                    r["preview"]=name
    (output/"snapshot.json").write_text(json.dumps({"schema":1,"revision":revision,"cases":cases},ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    print(f"{len(cases)} reports at {revision[:8]}")
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--reports",type=Path,required=True);ap.add_argument("--revision",default="HEAD")
    ap.add_argument("--out",type=Path,required=True);ap.add_argument("--preview",type=Path)
    a=ap.parse_args();build(a.reports,a.revision,a.out,a.preview)
if __name__=="__main__":
    main()
