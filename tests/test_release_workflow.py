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
