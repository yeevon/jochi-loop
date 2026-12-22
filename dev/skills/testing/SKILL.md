---
name: testing
description: Add or change jochi-loop tests with stdlib unittest, the shared stub-agent harness, and the commit-audit rule.
---

# Testing jochi-loop

Use when adding characterization tests (Feature 03.1 Phase B), unit tests for extracted modules (Phase C), or a regression test for a `BUG-NNN` fix.

## Stack
- stdlib `unittest` only. No new dependencies. Single-quoted strings, as in the rest of the repo.
- Run tests with `python3 -B` so no `__pycache__` is written.

## Choose the layer
- Pure logic gets direct unit tests: `workflow`, `agents`, and after Phase C `checks`, `state`, `workspace` (the last against a throwaway git dir).
- Use harness scenario tests (`tests/harness.py`) only for behavior that needs a real git repo, a stub agent, and a check subprocess.

## Harness rules
- Use `tests/harness.py`; do not copy harness code into a new test module.
- Every run test audits `git log --format=%s <base>..<branch>`: exactly `state['passes']` commits, each starting with `jochi <run_id> `. Raise `AssertionError`; never bare `assert`.
- CLI subprocess runs (`tools/jochi-loop`) are audited the same way.

## Safety
- Tests must pass under `python3 -O -B` (bare `assert` is stripped there).
- Everything lives in `tempfile.TemporaryDirectory()`.
- No test may leave a `.jochi/` directory in the `jochi-loop` checkout.

## Characterization tests
- Pin current behavior, including surprising behavior, with a one-line comment saying it is pinned.
- If the pinned behavior is a defect, file `BUG-NNN` under the feature and fix it instead of silently asserting it.

## Determinism
- No sleeps except to trigger a timeout, and then use the smallest timeout that works (for example `timeout=1`).
- Prefer `subTest` tables for input variants.
- Do not script agent writes that a queued check result ignores.

## Bug fixes
- Every `BUG-NNN` fix ships a regression test that reproduces the original condition and fails without the fix.

## Registration and verification
- Add each new test module to `jochi/requirements.json` (`checks`).
- Before finishing, run all of:
  - `python3 -B -m unittest discover -v`
  - `python3 -B jochi/check.py`
  - `python3 -O -B jochi/check.py`
  - `python3 -B dev/coverage.py` (use `--compare dev/coverage-baseline.json` once a baseline exists)
- Confirm `git status` shows no stray `.jochi/` or `.cover` files.
