#!/usr/bin/env python3
"""Push the generated formula to the Homebrew tap and open or reuse its PR.

The release workflow runs this in two steps:

    python3 scripts/homebrew_bump.py prepare --tap-dir tap \
        --formula typeanvil.rb --version 2026.12.3 --tap winterloom/homebrew-tap
    # ... formula test (brew install + brew test) ...
    python3 scripts/homebrew_bump.py merge --tap winterloom/homebrew-tap \
        --pr 4 --head-sha <sha>

`prepare` decides what the run must do and writes `action`, `pr` and
`head_sha` to $GITHUB_OUTPUT:

- action=push:     the tap is older; the bump branch was pushed and the PR
                   created or reused. The workflow tests the formula, then merges.
- action=current:  the tap default branch already has this version (a re-run,
                   or the PR was merged already). Nothing to do.
- action=newer:    the tap holds a NEWER version. Nothing is pushed, so a re-run
                   of an older release never replaces a newer formula.

`tap-dir` is a clone of the tap with its default branch checked out.
Spec: docs/specifications/homebrew-tap.spec.md (CORE-137, CORE-650).
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

FORMULA_PATH = "Formula/typeanvil.rb"
CALVER = re.compile(r"^[0-9]{4}\.[0-9]{1,2}\.[0-9]+$")
VERSION_LINE = re.compile(r'^\s*version\s+"([^"]+)"', re.MULTILINE)


def parse_version(text: str) -> tuple[int, ...]:
    """CalVer string -> tuple of ints, so 2026.12.10 > 2026.12.9."""
    if not CALVER.match(text):
        raise ValueError(f"version {text!r} is not CalVer YYYY.M.PATCH")
    return tuple(int(p) for p in text.split("."))


def formula_version(formula_text: str) -> str | None:
    m = VERSION_LINE.search(formula_text)
    return m.group(1) if m else None


def decide(tap_formula: str | None, version: str) -> str:
    """Return push | current | newer for the tap's formula text vs `version`."""
    ours = parse_version(version)
    if tap_formula is None:
        return "push"
    theirs_text = formula_version(tap_formula)
    if theirs_text is None or not CALVER.match(theirs_text):
        return "push"
    theirs = parse_version(theirs_text)
    if theirs > ours:
        return "newer"
    if theirs == ours:
        return "current"
    return "push"


def _run(cmd: list[str], cwd: Path | None = None) -> str:
    print("+ " + " ".join(cmd), flush=True)
    res = subprocess.run(cmd, cwd=cwd, check=True, text=True, stdout=subprocess.PIPE)
    return res.stdout.strip()


def _gh() -> str:
    return os.environ.get("GH", "gh")


def _write_outputs(values: dict[str, str]) -> None:
    for k, v in values.items():
        print(f"{k}={v}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            for k, v in values.items():
                f.write(f"{k}={v}\n")


def find_open_pr(tap: str, branch: str) -> str | None:
    out = _run([_gh(), "pr", "list", "--repo", tap, "--head", branch,
                "--state", "open", "--json", "number", "--jq", ".[].number"])
    numbers = [line for line in out.splitlines() if line.strip()]
    return numbers[0] if numbers else None


def prepare(tap_dir: Path, formula: Path, version: str, tap: str) -> dict[str, str]:
    target = tap_dir / FORMULA_PATH
    existing = target.read_text(encoding="utf-8") if target.exists() else None
    action = decide(existing, version)
    if action == "newer":
        print(f"::notice::Tap has typeanvil {formula_version(existing)}, newer than "
              f"{version} — not replacing it.")
        return {"action": action, "pr": "", "head_sha": ""}
    if action == "current":
        print(f"::notice::Tap already has typeanvil {version} — nothing to bump.")
        return {"action": action, "pr": "", "head_sha": ""}

    branch = f"bump-typeanvil-{version}"
    _run(["git", "checkout", "-B", branch], cwd=tap_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(formula.read_text(encoding="utf-8"), encoding="utf-8")
    _run(["git", "add", FORMULA_PATH], cwd=tap_dir)
    _run(["git", "commit", "-m", f"typeanvil {version}"], cwd=tap_dir)
    head_sha = _run(["git", "rev-parse", "HEAD"], cwd=tap_dir)
    _run(["git", "push", "--force", "origin", branch], cwd=tap_dir)

    pr = find_open_pr(tap, branch)
    if pr is None:
        _run([_gh(), "pr", "create", "--repo", tap, "--head", branch,
              "--title", f"typeanvil {version}",
              "--body", "Automated bump from the release workflow. It merges "
                        "after the formula passes `brew test`."])
        pr = find_open_pr(tap, branch)
        if pr is None:
            raise RuntimeError(f"PR for {branch} not found after gh pr create")
    return {"action": "push", "pr": pr, "head_sha": head_sha}


def merge(tap: str, pr: str, head_sha: str) -> None:
    _run([_gh(), "pr", "merge", pr, "--repo", tap, "--squash", "--delete-branch",
          "--match-head-commit", head_sha])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--tap-dir", required=True, type=Path)
    p.add_argument("--formula", required=True, type=Path)
    p.add_argument("--version", required=True)
    p.add_argument("--tap", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--tap", required=True)
    m.add_argument("--pr", required=True)
    m.add_argument("--head-sha", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "prepare":
            _write_outputs(prepare(a.tap_dir, a.formula, a.version, a.tap))
        else:
            merge(a.tap, a.pr, a.head_sha)
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as e:
        print(f"::error::homebrew bump failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
