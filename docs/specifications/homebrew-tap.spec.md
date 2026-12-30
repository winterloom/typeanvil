---
title: Homebrew tap and formula, bumped per release
type: spec
status: draft
owner: maintainers
created: 2026-10-16
updated: 2026-12-30
slug: /specifications/homebrew-tap
sidebar_position: 47
tags: [release, homebrew, distribution]
spec_id: homebrew-tap
issue_id: CORE-137
applies_to:
  - scripts/homebrew_formula.py
  - scripts/homebrew_bump.py
  - .github/workflows/release.yml
dependencies:
  - release-ci
---

# Homebrew tap and formula

## Overview

The tap repo `winterloom/homebrew-tap` holds `Formula/typeanvil.rb`.
The release workflow generates the formula from the release `SHA256SUMS` and
opens a pull request on the tap.

## Decision

DECIDED 2026-12-30 (user, CORE-650): the bump PR merges automatically (squash)
after the formula passes `brew test`. The PR stays the record of each bump; the
job does not push to the tap's default branch directly. This replaces the
decision of 2026-10-16 below.

History: DECIDED 2026-10-16 (agent), superseded 2026-12-30 — the bump opened
a reviewable PR that a person merged. Homebrew then stayed a version behind
until that merge (tap PR #3 for `v2026.12.2` was still open two days later).

## Behavior

1. The formula shall have per-platform `url` and `sha256` for four targets:
   `aarch64-apple-darwin`, `x86_64-apple-darwin`,
   `x86_64-unknown-linux-musl`, `aarch64-unknown-linux-gnu`.
2. `scripts/homebrew_formula.py` shall read the `SHA256SUMS` file of the release
   and fail with exit 1 if any of the four artifacts is missing or the version
   is not CalVer.
3. The formula `test do` block shall check `typeanvil --version` and render a
   minimal HTML file to a non-empty PDF.
4. The `homebrew-bump` job in `release.yml` shall generate the formula, push it
   to the branch `bump-typeanvil-<version>`, and create the PR on the tap, or
   reuse the open PR for that branch. It shall skip with a notice, and stay
   green, when the `HOMEBREW_TAP_TOKEN` secret is absent.
5. `winterloom/typeanvil` is public, so the formula downloads release archives
   without authentication. `brew install winterloom/tap/typeanvil` works once
   the tap repo exists.
6. The job shall run on the Apple Silicon runner label that the macOS build
   targets use. Before any merge it shall install the generated formula from a
   local tap and run `brew test` on it.
7. The job shall merge the PR (squash, bump branch deleted) only after that
   test passes, and only at the commit this run pushed
   (`gh pr merge --match-head-commit`).
8. If the formula test, the PR creation or the merge fails, the job shall fail
   visibly and leave the PR open. No other release job depends on
   `homebrew-bump`, so the GitHub Release, npm and container jobs are not
   affected.
9. The job shall compare the tap's formula version with the release version as
   numbers (`2026.12.10` is newer than `2026.12.9`). When the tap already has
   this version (a re-run, or the PR was merged), it shall do nothing and stay
   green. When the tap has a newer version, it shall push nothing and stay
   green.
10. The push, PR and merge logic shall live in `scripts/homebrew_bump.py`
    (`prepare` writes `action`, `pr` and `head_sha` step outputs; `merge`
    calls `gh pr merge`), so it is unit-tested without the real tap.

## Acceptance Criteria

- Given a SHA256SUMS with all four artifacts, when the generator runs, then the
  formula holds each URL and SHA256
  (`tests/test_homebrew_formula.py::test_formula_selects_per_platform_artifact_and_sha`).
- Given a missing artifact, then the generator fails
  (`test_missing_target_fails`).
- Given a non-CalVer version, then the generator fails
  (`test_non_calver_rejected`).
- Given the job, then the merge step comes after the formula test step, and
  neither runs on failure (`tests/test_release_workflow.py::test_homebrew_merge_runs_only_after_the_formula_test`).
- Given a tap that already has this version, when `prepare` runs, then it
  reports `current`, pushes nothing and calls no `gh` command
  (`tests/test_homebrew_bump.py::test_rerun_after_merge_is_a_green_no_op`).
- Given an open bump PR, when `prepare` re-runs, then it reuses that PR at the
  new head (`test_rerun_with_open_pr_reuses_it_at_the_new_head`).
- Given a tap at `2026.12.10`, when `prepare` runs for `2026.12.9`, then it
  pushes nothing (`test_older_release_never_replaces_newer_tap`,
  `test_decide_compares_versions_as_numbers`).
- Given `merge`, then it calls `gh pr merge --squash --delete-branch
  --match-head-commit <sha>` and fails on a `gh` error
  (`test_merge_is_squash_at_the_pushed_commit_and_deletes_branch`,
  `test_merge_failure_fails_the_run`, `test_pr_create_error_fails_the_run`).
- Given no token, then every later step is skipped and the credentials step
  does not fail (`tests/test_release_workflow.py::test_homebrew_bump_skips_green_without_token`).

## Verification

2026-11-11: the generator built `typeanvil.rb` from the `v2026.11.0`
`SHA256SUMS`. A local tap install of that formula on Apple Silicon printed
`typeanvil 2026.11.0`, `brew test` passed, and a smoke render wrote a 1-page
PDF.

2026-12-30 (CORE-650): the formula generated from the `v2026.12.2`
`SHA256SUMS` passed the job's exact local-tap sequence on an Apple Silicon host
(`brew tap-new --no-git`, `brew install --formula`, `brew test`). The push, PR
and merge logic was tested against a local bare repository and a stubbed `gh`.
Not yet proved: a real merge with `HOMEBREW_TAP_TOKEN`, and the job on a
GitHub `macos-15` runner. CORE-626 checks both on the next release.

## Open items (need owner)

- The tap repo and the `HOMEBREW_TAP_TOKEN` secret exist (done before
  `v2026.12.2`). The token has contents and pull-requests write on the tap;
  that should allow `gh pr merge`, but no run has merged with it yet. If the
  first merge fails on permissions, the token needs more access (owner).
- Tap PR #3 (`v2026.12.2`) predates this change; the owner handles it.
