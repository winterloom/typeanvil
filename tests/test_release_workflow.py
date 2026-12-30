"""Checks on .github/workflows/release.yml that a tag run cannot catch early."""

from __future__ import annotations

import re
from fnmatch import fnmatch
from pathlib import Path

WORKFLOW = (
    Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"
).read_text(encoding="utf-8")

VERSION_EXPR = "${{ needs.derive-version.outputs.version }}"


def _download_steps() -> list[str]:
    """Return the text of each download-artifact step, up to the next step."""
    parts = WORKFLOW.split("uses: actions/download-artifact@")[1:]
    return [re.split(r"\n\s*- (?:name|uses):", part)[0] for part in parts]


def test_every_download_selects_only_build_artifacts():
    """The container job's Docker build record must stay out (CORE-649)."""
    steps = _download_steps()
    assert len(steps) == 3
    targets = re.findall(r"- target: (\S+)", WORKFLOW)
    assert len(targets) == 5
    for step in steps:
        match = re.search(r"^\s*pattern: (.+)$", step, re.MULTILINE)
        assert match, f"download step has no pattern:\n{step}"
        pattern = match.group(1).replace(VERSION_EXPR, "2026.12.1")
        for target in targets:
            assert fnmatch(f"2026.12.1-{target}", pattern)
        assert not fnmatch("winterloom~typeanvil~E5JXRC.dockerbuild", pattern)


def test_npm_publish_logs_the_oidc_failure_reason():
    """npm prints the registry's reason only at verbose level (CORE-649)."""
    commands = [
        line for line in WORKFLOW.splitlines() if line.strip().startswith("npm publish ")
    ]
    assert len(commands) == 1
    assert "--loglevel verbose" in commands[0]


def _job(name: str) -> str:
    """Return the text of one job, up to the next top-level job key."""
    start = WORKFLOW.index(f"\n  {name}:\n")
    rest = WORKFLOW[start + 1:]
    m = re.search(r"\n  [a-z][a-z0-9-]*:\n", rest[len(name) + 3:])
    return rest if m is None else rest[: len(name) + 3 + m.start()]


def _steps(job: str) -> list[str]:
    return re.split(r"\n      - ", job)[1:]


def _step(job: str, name: str) -> str:
    (step,) = [s for s in _steps(job) if s.startswith(f"name: {name}")]
    return step


BUMP = _job("homebrew-bump")


def test_homebrew_bump_runs_on_the_macos_build_label():
    """brew test needs Apple Silicon: reuse the macOS build runner (CORE-650)."""
    mac_labels = set(re.findall(r"apple-darwin\n\s+runs-on: (\S+)", WORKFLOW))
    assert len(mac_labels) == 1
    assert re.search(r"^    runs-on: (\S+)$", BUMP, re.MULTILINE).group(1) in mac_labels


def test_homebrew_merge_runs_only_after_the_formula_test():
    names = [s.splitlines()[0] for s in _steps(BUMP)]
    test_i = names.index("name: Test the formula from a local tap")
    merge_i = names.index("name: Merge the bump PR")
    prepare_i = names.index("name: Push the bump branch and open or reuse its PR")
    assert prepare_i < test_i < merge_i
    test = _step(BUMP, "Test the formula from a local tap")
    assert "brew install" in test and "brew test" in test
    assert "continue-on-error" not in BUMP
    merge = _step(BUMP, "Merge the bump PR")
    assert "homebrew_bump.py merge" in merge
    assert "steps.pr.outputs.head_sha" in merge
    # Without `if: always()`/failure(), a failed test step skips the merge.
    for step in (test, merge):
        assert "steps.creds.outputs.bump == 'true'" in step
        assert "steps.pr.outputs.action == 'push'" in step
        assert "always()" not in step and "failure()" not in step


def test_homebrew_bump_has_no_error_swallowing_fallbacks():
    assert "|| echo" not in BUMP
    assert "gh pr create" not in BUMP
    assert "gh pr merge" not in BUMP  # both live in scripts/homebrew_bump.py


def test_homebrew_bump_skips_green_without_token():
    creds = _step(BUMP, "Check tap credentials")
    assert "bump=false" in creds and "::notice::" in creds
    assert "exit 1" not in creds
    for step in _steps(BUMP)[1:]:
        if step.startswith("uses: actions/checkout"):
            continue
        assert "steps.creds.outputs.bump == 'true'" in step, step


def test_no_release_job_depends_on_homebrew_bump():
    needs = re.findall(r"needs: \[([^\]]*)\]", WORKFLOW)
    assert all("homebrew-bump" not in n for n in needs)
