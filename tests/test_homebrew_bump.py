"""scripts/homebrew_bump.py against a local bare tap and a stubbed gh (CORE-650)."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

_p = Path(__file__).resolve().parents[1] / "scripts" / "homebrew_bump.py"
_spec = importlib.util.spec_from_file_location("homebrew_bump", _p)
hb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hb)


def _formula(version: str) -> str:
    return f'class Typeanvil < Formula\n  version "{version}"\nend\n'


def _git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE).stdout.strip()


GH_STUB = """#!/usr/bin/env python3
import json, os, sys
state_path = os.environ["GH_STATE"]
state = json.load(open(state_path))
state["calls"].append(sys.argv[1:])
args = sys.argv[1:]
if args[:2] == ["pr", "list"]:
    if state.get("open_pr"):
        print(state["open_pr"])
elif args[:2] == ["pr", "create"]:
    if state.get("create_fails"):
        json.dump(state, open(state_path, "w")); sys.exit(1)
    state["open_pr"] = "7"
elif args[:2] == ["pr", "merge"]:
    if state.get("merge_fails"):
        json.dump(state, open(state_path, "w")); sys.exit(1)
json.dump(state, open(state_path, "w"))
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A bare tap with `tap_version` on main, a clone of it, and a gh stub."""
    bare = tmp_path / "tap.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True)
    for d in (seed,):
        _git(d, "config", "user.name", "t")
        _git(d, "config", "user.email", "t@example.com")
    stub = tmp_path / "gh"
    stub.write_text(GH_STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    state = tmp_path / "gh.json"
    state.write_text(json.dumps({"calls": []}))
    monkeypatch.setenv("GH", str(stub))
    monkeypatch.setenv("GH_STATE", str(state))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)

    class E:
        pass

    e = E()
    e.tmp, e.bare, e.seed, e.state = tmp_path, bare, seed, state

    def seed_tap(version):
        (seed / "Formula").mkdir(exist_ok=True)
        (seed / "Formula" / "typeanvil.rb").write_text(_formula(version))
        _git(seed, "add", "-A")
        _git(seed, "commit", "-qm", f"typeanvil {version}")
        _git(seed, "push", "-q", "origin", "HEAD:main")

    def clone():
        tap = tmp_path / f"clone{len(list(tmp_path.glob('clone*')))}"
        subprocess.run(["git", "clone", "-q", str(bare), str(tap)], check=True)
        _git(tap, "config", "user.name", "bot")
        _git(tap, "config", "user.email", "bot@example.com")
        return tap

    def formula(version):
        f = tmp_path / f"typeanvil-{version}.rb"
        f.write_text(_formula(version))
        return f

    def gh():
        return json.loads(state.read_text())

    def set_gh(**kw):
        s = gh()
        s.update(kw)
        state.write_text(json.dumps(s))

    e.seed_tap, e.clone, e.formula, e.gh, e.set_gh = seed_tap, clone, formula, gh, set_gh
    return e


def _remote_branch(e, version):
    return _git(e.bare, "rev-parse", f"refs/heads/bump-typeanvil-{version}")


@pytest.mark.parametrize("tap, ours, want", [
    (None, "2026.12.3", "push"),
    ("2026.12.2", "2026.12.3", "push"),
    ("2026.12.9", "2026.12.10", "push"),
    ("2026.12.3", "2026.12.3", "current"),
    ("2026.12.10", "2026.12.9", "newer"),
    ("2027.1.0", "2026.12.9", "newer"),
])
def test_decide_compares_versions_as_numbers(tap, ours, want):
    text = None if tap is None else _formula(tap)
    assert hb.decide(text, ours) == want


def test_bad_version_rejected():
    with pytest.raises(ValueError):
        hb.decide(None, "2026.12")


def test_first_run_pushes_branch_creates_pr_and_reports_head(env):
    env.seed_tap("2026.12.2")
    out = hb.prepare(env.clone(), env.formula("2026.12.3"), "2026.12.3", "o/tap")
    assert out == {"action": "push", "pr": "7",
                   "head_sha": _remote_branch(env, "2026.12.3")}
    calls = env.gh()["calls"]
    assert [c[:2] for c in calls] == [["pr", "list"], ["pr", "create"], ["pr", "list"]]
    # prepare never merges: the workflow merges only after the formula test.
    assert not any(c[:2] == ["pr", "merge"] for c in calls)
    # main is untouched until the merge.
    assert '"2026.12.2"' in _git(env.bare, "show", "main:Formula/typeanvil.rb")


def test_rerun_with_open_pr_reuses_it_at_the_new_head(env):
    env.seed_tap("2026.12.2")
    first = hb.prepare(env.clone(), env.formula("2026.12.3"), "2026.12.3", "o/tap")
    second = hb.prepare(env.clone(), env.formula("2026.12.3"), "2026.12.3", "o/tap")
    assert second["action"] == "push" and second["pr"] == first["pr"]
    assert second["head_sha"] == _remote_branch(env, "2026.12.3")
    creates = [c for c in env.gh()["calls"] if c[:2] == ["pr", "create"]]
    assert len(creates) == 1


def test_rerun_after_merge_is_a_green_no_op(env, tmp_path, monkeypatch):
    env.seed_tap("2026.12.3")
    outputs = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    rc = hb.main(["prepare", "--tap-dir", str(env.clone()), "--formula",
                  str(env.formula("2026.12.3")), "--version", "2026.12.3",
                  "--tap", "o/tap"])
    assert rc == 0
    assert "action=current" in outputs.read_text()
    assert env.gh()["calls"] == []
    assert "bump-typeanvil-2026.12.3" not in _git(env.bare, "branch")


def test_older_release_never_replaces_newer_tap(env):
    env.seed_tap("2026.12.10")
    out = hb.prepare(env.clone(), env.formula("2026.12.9"), "2026.12.9", "o/tap")
    assert out["action"] == "newer"
    assert env.gh()["calls"] == []
    assert "bump-typeanvil-2026.12.9" not in _git(env.bare, "branch")


def test_empty_tap_gets_its_first_formula(env):
    (env.seed / "README.md").write_text("tap\n")
    _git(env.seed, "add", "-A")
    _git(env.seed, "commit", "-qm", "init")
    _git(env.seed, "push", "-q", "origin", "HEAD:main")
    out = hb.prepare(env.clone(), env.formula("2026.12.3"), "2026.12.3", "o/tap")
    assert out["action"] == "push"


def test_pr_create_error_fails_the_run(env):
    env.seed_tap("2026.12.2")
    env.set_gh(create_fails=True)
    rc = hb.main(["prepare", "--tap-dir", str(env.clone()), "--formula",
                  str(env.formula("2026.12.3")), "--version", "2026.12.3",
                  "--tap", "o/tap"])
    assert rc == 1


def test_merge_is_squash_at_the_pushed_commit_and_deletes_branch(env):
    assert hb.main(["merge", "--tap", "o/tap", "--pr", "7", "--head-sha", "abc"]) == 0
    (call,) = env.gh()["calls"]
    assert call[:3] == ["pr", "merge", "7"]
    assert "--squash" in call and "--delete-branch" in call
    assert call[call.index("--match-head-commit") + 1] == "abc"
    assert call[call.index("--repo") + 1] == "o/tap"


def test_merge_failure_fails_the_run(env):
    env.set_gh(merge_fails=True)
    assert hb.main(["merge", "--tap", "o/tap", "--pr", "7", "--head-sha", "abc"]) == 1
