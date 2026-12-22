# STORY-053 · Rename runtime names and skills

**Implemented** · Depends on: [STORY-052](STORY-052.md) · [Feature 05](../FEATURE.md)

Change every name a user or agent sees at run time, and the skills, to match the naming table in [Feature 05](../FEATURE.md).

## Acceptance criteria

- **State folder:** `.ralph/` becomes `.jochi/` (`.jochi/state.json`, `.jochi/progress.md`, `.jochi/runs/<run_id>/pass-NN.md`), including the always-protected globs (`.jochi/**`, `.jochi`). Constants are renamed to match (for example `RALPH_DIR`).
- **Run branches and commits:** branches are `jochi/<run_id>`, `next_run_id` scans `jochi/run-*` branches and `.jochi/runs`, and commit subjects start `jochi <run_id> `.
- **Working copies:** `create_copy` names them `jochi-<run_id>-<step>-*`, and `prune_copies` removes only `jochi-*` temp worktrees. Orphans left under the old `ralph-*` name are not cleaned up; that is accepted, since only test runs used it.
- **Messages:** errors print `jochi-loop stopped: <reason>`. The CLI's `argparse` program name is `jochi-loop`. `jochi/PROMPT.md` is headed `jochi-loop pass · Step {step_id}`. Module docstrings no longer say "Ralph".
- **Skills:** `git mv skills/ralph-loop skills/jochi-pass`. Its frontmatter `name` is `jochi-pass`, and its body uses `tools/jochi-loop` and `.jochi/**`. The skill neutrality test checks the new path, name, and required terms.
- **Regression guard:** a new test asserts that `ralph` (case-insensitive) appears nowhere in `jochi/`, `tools/`, `skills/`, `tests/`, or `dev/skills/`.
- **Maintainer docs that state runtime rules:** `AGENTS.md` (commit audit prefix `jochi <run_id> `, no `.jochi/` left in this repo, skills table) and `dev/skills/*/SKILL.md` use the new names. `README.md` is left for [STORY-055](STORY-055.md).
- Every test that asserted an old name asserts the new one, including the harness commit audit. The full gate passes, with the coverage baseline re-saved if line numbers shift.

## Review case

`git grep -i ralph -- jochi tools skills tests dev` is empty. A stub run's state lands in `.jochi/`, on branch `jochi/run-001`, with `jochi run-001 ...` commit subjects.
