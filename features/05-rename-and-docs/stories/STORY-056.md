# STORY-056 · Prove the rename and the setup guide

**Implemented** · Depends on: [STORY-055](STORY-055.md) · [Feature 05](../FEATURE.md)

Prove the rename on a real run, and prove that an agent can set up a project from the guide alone, before Feature 05 is called done.

## Acceptance criteria

- **Stray names:** `git grep -i ralph` matches only `features/` history, `design/`, the README origin note, and the `features/README.md` rename note.
- **Gate:** the full gate passes, and no `.jochi/` or `.ralph/` is left in this repository.
- **Real run** (only with the user's go-ahead, since it spends agent quota): `examples/diamond/` copied into a disposable repository and run with `tools/jochi-loop --param topic=lantern --max-workers 2 --limit 12`. It completes, and:
  - state is in `.jochi/`;
  - the run branch is `jochi/run-001`;
  - the manual audit of `git log --format=%s <base>..jochi/run-001` shows every commit starting with `jochi run-001 `, with the count equal to the passes;
  - working copies were named `jochi-run-001-*`, and none remain.
- **Setup guide trial** (with the user's go-ahead): in a small disposable project (for example a Python module with a failing test), an agent is told only "set up jochi-loop in this project, following `skills/jochi-setup/SKILL.md` from <checkout path>". It produces setup files that pass `--dry-run` and commits them. Any step of the guide the agent got wrong or had to guess becomes a fix to the guide before this story closes.
- Record the results in [Feature 05](../FEATURE.md), and mark STORY-052 to STORY-056 and Feature 05 `Implemented` there and in [features/README.md](../../README.md).

## Review case

Inspect the real run's `git log`, `.jochi/state.json`, and `git worktree list`, and the setup trial's generated files and `--dry-run` output.
