# STORY-050 · Resume after partial batch failure, timeouts, and crashes during a batch

**Implemented** · Depends on: [STORY-049](STORY-049.md) · [Feature 04](../FEATURE.md)

Prove that a run stopped in the middle of a concurrent batch resumes without redoing passed steps or leaking working copies.

## Acceptance criteria

- A batch where one member passes and another fails its check, then the run stops (`limit` or `repeated`): `--resume` keeps the passed step `passed`, re-runs only the failed or unfinished steps, and continues pass numbering from the saved `state['passes']`.
- A member that times out is recorded like a single-tree agent timeout for that step only; its sibling's result is applied normally and its copy is removed.
- The runner is killed after some batch members are committed and before the rest: the saved state matches the last commit (results not committed are lost and their steps are not `passed`), `--resume` re-runs them, and `prune_copies` removes the orphaned copies at start.
- `--resume` may change `--max-workers` (including back to 1); the overlap check runs again for the new value.
- A resumed state containing `superseded` and `discarded` entries in `attempt_history` passes `state.validate_steps_state` (it already accepts any non-empty outcome; a test pins this).
- Any defect found becomes a `BUG-NNN` doc under this feature with a regression test.

## Review case

Stub-agent tests for each scenario above, including a subprocess run through `tools/ralph` that is killed (`SIGKILL`) while sessions are in flight, followed by `--resume` to completion. Each test checks `.ralph/state.json`, that no `ralph-*` worktree is registered or left on disk, and the `git log --format=%s <base>..ralph/<run_id>` audit. `python3 -B dev/coverage.py --compare dev/coverage-baseline.json` passes and the baseline is re-saved.
