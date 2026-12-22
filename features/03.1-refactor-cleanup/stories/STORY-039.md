# STORY-039 · Extract `ralph/workspace.py` for workdir-parameterized git and path enforcement

**Implemented** · Phase C · Depends on: [STORY-038](STORY-038.md) · [Feature 03.1](../FEATURE.md)

Move git operations, change detection, revert, path enforcement, and blocker inspection out of `Runner` into functions that take an explicit `workdir`, so single-tree runs and Feature 04's isolated worktrees share one implementation.

## Acceptance criteria

- Create branch `refactor/03.1-cleanup` from `main` at the end of Phase B (all Phase A/B stories and Phase B `BUG-NNN` fixes committed), and record `dev/coverage.py --save` output as the branch's starting point per `dev/skills/refactoring/SKILL.md`.
- Add `ralph/workspace.py` (imports only stdlib and `ralph.workflow`) with:
  - `git(workdir, *args, check=True)`
  - `changed_paths(workdir)` — identical porcelain v1 `-z -uall` rename/copy handling
  - `revert_paths(workdir, paths)` — identical tracked/untracked/staged/directory/empty-parent handling
  - `next_run_id(workdir, runs_dir)`
  - `commit_pass(workdir, subject)`
  - `enforce_paths(workdir, step_id, writable_patterns, protected_patterns)` returning `(stop_reason_or_None, findings, notices)` instead of printing or appending to a caller's list
  - `inspect_blocker(workdir, step_id)` returning `(blocker_or_None, findings, notices)`
- `Runner` calls these directly with `self.root` and emits returned notices via `self.out`; remove `Runner.git/changed/revert/next_run_id/commit/enforce_paths/inspect_blocker` (none are called by tests — re-verify with grep first).
- Output text, revert behavior, finding dicts, and commit subjects are byte-identical.
- Add `tests/test_workspace.py` with direct tests against throwaway git directories (not via `Runner`): rename/copy parsing, staged/untracked/directory revert, empty-parent cleanup, protected vs outside-writes classification, each blocker rejection; register it in `ralph/requirements.json`.

## Review case

Run the full suite normally and under `-O`, and `dev/coverage.py --compare dev/coverage-baseline.json`. Confirm `ralph/workspace.py` has no reference to `Runner`, agent config, or state, and that the Phase B path-enforcement and blocker tests pass unchanged.
