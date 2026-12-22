# STORY-052 · Rename the package and CLI

**Implemented** · Depends on: None · [Feature 05](../FEATURE.md)

Move the code to its new paths with no change in behavior: the package becomes `jochi/` and the CLI becomes `tools/jochi-loop`. Names that users or agents see at run time (state folder, branches, commit subjects, messages, skills) change in [STORY-053](STORY-053.md), not here.

## Acceptance criteria

- `git mv ralph jochi` and `git mv tools/ralph tools/jochi-loop`, so history follows the files.
- Every import and module path is updated: `from ralph import ...` becomes `from jochi import ...` in `jochi/` and `tests/`, `python3 -m ralph.runner` becomes `python3 -m jochi.runner`, and `jochi/requirements.json` and `jochi/check.py` resolve from the new location.
- `tools/jochi-loop` sets `JOCHI_ROOT` instead of `RALPH_ROOT`, and its usage comment names `tools/jochi-loop`.
- `tests/harness.py` points at `tools/jochi-loop` (the constant is renamed to match). `dev/coverage.py` measures `jochi/*.py`, and its notes name `tools/jochi-loop`.
- The coverage baseline is re-saved under the new `jochi/...` keys, after confirming that coverage per module is unchanged from the old `ralph/...` keys.
- The neutrality test that scans the package (`tests/test_agents.py`) scans `jochi/*.py`.
- `AGENTS.md`'s verification commands use `jochi/check.py`.
- No test assertion changes except paths and imports. The full gate passes, and `tools/jochi-loop --param topic=lantern --dry-run` works in a copy of `examples/diamond/`.
- `git ls-files | grep -i ralph` lists only files under `features/`, `design/`, and `skills/ralph-loop/` (renamed in STORY-053).

## Review case

`git diff -M --stat` shows the package and CLI as renames. Every test passes with only path and import edits.
