# STORY-045 · Verify refactor parity, run real diamond smoke test, and merge

**Implemented** · Phase C · Depends on: [STORY-044](STORY-044.md) · [Feature 03.1](../FEATURE.md)

Prove the refactor branch behaves identically to `main` before it merges and Feature 04 begins.

## Acceptance criteria

- **Unmodified-suite parity:** in a temporary `git worktree` of `main` (end of Phase B), replace only `ralph/` with the branch's `ralph/` and run `main`'s `tests/` unmodified: all pass. Never run `git checkout main -- tests/` in the active working tree.
- **Output parity:** run identical stub scenarios on `main` and the branch — `--dry-run`, `--resume --dry-run`, diamond retrigger, repeated failure, `check contract`, `blocked.json`, `checks modified` — and confirm matching stdout/stderr, exit codes, `.ralph/state.json` values, `.ralph/progress.md` lines (ignoring timestamps and SHAs), and commit subjects.
- **Coverage:** `python3 -B dev/coverage.py --compare dev/coverage-baseline.json` passes; save the new baseline including the new unit-test modules.
- **Diff audit:** walk `git diff main...HEAD` across `ralph/` and `tests/` with `dev/skills/review/SKILL.md`, tick every guard-inventory item, and record the result in the merge notes; also run any automated code-review command available to the agent on the same diff.
- **Real run:** in a disposable target repo copied from `examples/diamond/`, run a real agent to completion and confirm via `git log --format=%s <base>..HEAD` that every commit on `ralph/run-001` starts with `ralph run-001 ` and matches the pass count.
- Mark STORY-027 through STORY-045 and Feature 03.1 `Implemented` in their files and in [features/README.md](../../README.md); merge only after explicit approval.

## Review case

Inspect the parity outputs, coverage compare, diff-audit checklist, and the diamond run's `git log`, `.ralph/state.json`, and `.ralph/progress.md`.
