"""Resolve cross-repo CI inputs once and attest the revisions actually tested."""
from __future__ import annotations
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import exit_cli, git_argv, read_json, run_capture, write_json  # noqa: E402
from paths_hash import (  # noqa: E402
    ASSETS_DIRNAME,
    DIST_DIRNAME,
    LOGICAL_REPORTS_PREFIX,
    LOGICAL_TOOL_PREFIX,
)

import argparse
import os
from pathlib import Path
import re

OWNER = "eghrhegpe"
REPOSITORIES = {
    "docs": ("AI-3d-model-library", "main"),
    "tools": ("rigcheck-tools", f"main/{LOGICAL_TOOL_PREFIX}"),
    "reports": ("rigcheck-data", f"main/{LOGICAL_REPORTS_PREFIX}"),
    "dist": (DIST_DIRNAME, f"main/{DIST_DIRNAME}"),
    "assets": (ASSETS_DIRNAME, f"main/{ASSETS_DIRNAME}"),
}
EXTERNAL = tuple(role for role in REPOSITORIES if role != "tools")
SHA_RE = re.compile(r"[0-9a-fA-F]{40}")


def sha(value, role):
    if not SHA_RE.fullmatch(value):
        raise ValueError(f"{role}: expected a full 40-digit Git SHA")
    return value.lower()


def git(*args):
    return run_capture(git_argv(None, *map(str, args)), timeout=45, check=True).stdout.strip()


def remote_head(role):
    repository, _ = REPOSITORIES[role]
    fields = git("ls-remote", "--exit-code", f"https://github.com/{OWNER}/{repository}.git", "HEAD").split()
    if len(fields) != 2 or fields[1] != "HEAD":
        raise ValueError(f"{role}: exactly one remote HEAD is required")
    return sha(fields[0], role)


def plan(manual, tools):
    """Either resolve every external SHA or demand an entire exact replay tuple."""
    checked = {"tools": sha(tools, "tools")}
    supplied = {role: manual[role] for role in EXTERNAL if manual.get(role)}
    if supplied and supplied.keys() != set(EXTERNAL):
        raise ValueError("Provide all four external SHAs to replay a previous run")
    if supplied:
        checked.update({role: sha(supplied[role], role) for role in EXTERNAL})
    else:
        checked.update({role: remote_head(role) for role in EXTERNAL})
    return checked


def lint_base(event, expected_head, payload):
    """Choose the ancestor for the actual checkout, never a live remote branch."""
    head = sha(expected_head, "GITHUB_SHA")
    if git("rev-parse", "--verify", "HEAD") != head:
        raise ValueError("lint baseline: checkout does not match GITHUB_SHA")
    if event == "push":
        base = sha(payload.get("before", ""), "push.before")
        if base == "0" * 40:
            raise ValueError("lint baseline: branch creation has no push.before commit")
        if sha(payload.get("after", ""), "push.after") != head or base == head:
            raise ValueError("lint baseline: push does not describe a change to the checked-out commit")
        git("merge-base", "--is-ancestor", base, head)
        return base
    if event == "pull_request":
        base = sha(payload["pull_request"]["base"]["sha"], "pull_request.base.sha")
        git("rev-parse", "--verify", "HEAD^2")
        if git("rev-parse", "--verify", "HEAD^1") != base:
            raise ValueError("lint baseline: PR merge checkout does not start from the event base")
        return base
    if event in ("schedule", "workflow_dispatch"):
        # No push range on these events: replay the checkout's latest integration.
        return git("rev-parse", "--verify", "HEAD^1")
    raise ValueError(f"lint baseline: unsupported event {event!r}")


def _print_lint_base():
    event = os.environ["GITHUB_EVENT_NAME"]
    payload = read_json(os.environ["GITHUB_EVENT_PATH"]) if event in ("push", "pull_request") else {}
    print(lint_base(event, os.environ["GITHUB_SHA"], payload))


def attest(root, expected):
    """Nested paths cannot silently resolve to their enclosing Git checkout."""
    found = {}
    for role, expected_sha in expected.items():
        repo, rel = REPOSITORIES[role]
        path = (root / rel).resolve()
        actual_root = Path(git("-C", path, "rev-parse", "--show-toplevel")).resolve()
        if actual_root != path:
            raise ValueError(f"{role}: wrong Git repository at {rel}")
        actual = git("-C", path, "rev-parse", "--verify", "HEAD").lower()
        if actual != sha(expected_sha, role):
            raise ValueError(f"{role}: checkout mismatch; expected {expected_sha}, saw {actual}")
        found[role] = dict(repository=f"{OWNER}/{repo}", path=rel, sha=actual)
    return dict(schema_version=1, repositories=found)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("plan")
    sub.add_parser("lint-base")
    record = sub.add_parser("record")
    record.add_argument("--scope", choices=["gate", "binding"], required=True)
    record.add_argument("--root", type=Path, default=Path.cwd())
    record.add_argument("--out", type=Path, required=True)
    a = parser.parse_args()
    if a.mode == "plan":
        refs = plan({r: os.environ.get(f"REPLAY_{r.upper()}", "") for r in EXTERNAL},
                    os.environ["GITHUB_SHA"])
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fp:
            fp.writelines(f"{k}={v}\n" for k, v in refs.items())
    elif a.mode == "lint-base":
        return exit_cli(_print_lint_base)
    else:
        roles = REPOSITORIES if a.scope == "gate" else ("docs", "tools")
        payload = attest(a.root, {r: os.environ[f"PIN_{r.upper()}"] for r in roles})
        payload["scope"] = a.scope
        write_json(a.out, payload, indent=2, sort_keys=True, ensure_ascii=True, newline=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fp:
            fp.write(f"### Git inputs: {a.scope}\n\n")
            for role, info in payload["repositories"].items():
                fp.write(f"- {role}: `{info['sha']}`\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
