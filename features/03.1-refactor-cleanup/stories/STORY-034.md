# STORY-034 · Characterize path enforcement: renames, staged and deleted files, directories, and globs

**Implemented** · Phase B · Depends on: [STORY-033](STORY-033.md) · [Feature 03.1](../FEATURE.md)

Pin the behavior of `Runner.changed()`, `Runner.revert()`, and glob matching before STORY-039 moves them into `ralph/workspace.py`. These are the guards that keep agents inside their `writes`, and most of their edge branches never execute today.

## Acceptance criteria

- Extend the stub agent with actions for `git` commands (for example `mv`, `add`) and `mkdir`, and use the existing unused `delete` action.
- Add harness tests that pin current behavior for:
  - **Rename of a protected file** (`git mv checks/verify.py out/alpha/x.json`): the original path is detected, the run halts with `checks modified`, and both paths are restored.
  - **Rename within `writes`**: no finding, pass proceeds.
  - **Rename from outside `writes` into `writes`**: the original path is reverted and reported as a `paths` finding.
  - **Copy entries** (porcelain `C`): the original path is not reported as changed.
  - **Staged untracked stray file** (`git add stray.txt`): reverted, unstaged, and reported.
  - **Stray directory with nested files**: removed, and now-empty parent directories cleaned up without removing the repo root or non-empty parents.
  - **Deleting a tracked file outside `writes`**: restored and reported.
  - **Deleting a protected tracked file**: halts with `checks modified` and restores it.
- Add direct tests for `matches_any` / glob compilation in `tests/test_workflow.py` covering `?`, `[abc]`, `[!abc]`, an unclosed `[`, a leading `./`, an empty pattern, a bare `**`, and `**/` in the middle of a pattern.
- If any case reveals a defect, record `BUG-NNN` under Feature 03.1 and fix it on `main` with a regression test.

## Review case

Run `python3 -B dev/coverage.py` and confirm the rename/copy branches of `changed()`, the staged and directory branches of `revert()`, and the bracket/`?` branches of glob compilation in `ralph/workflow.py` now execute. Run the full suite under `-O`.
