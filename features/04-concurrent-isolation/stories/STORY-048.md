# STORY-048 · Run each step in its own working copy with attributed path checks and copy-back

**Implemented** · Depends on: [STORY-047](STORY-047.md) · [Feature 04](../FEATURE.md)

Wire isolated working copies into `Runner` for `--max-workers > 1`, still dispatching one step at a time, so isolation and attribution are proven before concurrency.

## Acceptance criteria

- With `max_workers > 1`, `start()` calls `prune_copies` (after the dirty-tree refusal), and each pass:
  - creates a copy at the current `HEAD` (`base`), renders the agent command with `{workdir}` set to the copy, and resolves the agent `cwd` against the copy;
  - after the session, computes `changes_since(copy, base)`:
    - any change matching `protected` or `RUNNER_PROTECTED` halts the run with `checks modified`, names the step in the notice, and copies nothing back, so the main tree stays untouched;
    - changes outside the step's `writes` plus `COMMON_WRITES` become a `paths` finding owned by that step and are never copied back;
    - a moved `HEAD` produces a notice that commits made inside a working copy are discarded (changes are still judged against `base`, so nothing is hidden);
  - copies back only the allowed changed paths, then runs `inspect_blocker` and the step's `check` in the main tree exactly as the single-tree path does, and commits;
  - removes the copy in a `finally` on pass, failure, halt, agent timeout, runner error, and `KeyboardInterrupt`.
- Before pass 0 with `max_workers > 1`, an agent executable given as a path under `{workdir}` must be tracked at `HEAD` (an untracked or ignored executable would be missing in the copy); otherwise `Stop` names it.
- The `Stop('Concurrent execution is not available yet')` guard from STORY-046 is lifted; batches are still size 1 in this story.
- With `--max-workers 1`, all existing tests pass unmodified.

## Review case

Stub-agent tests in `tests/test_runner.py` with `max_workers=2` on the two-step (linear) example: the run completes with the same states and commit subjects as `max_workers=1`; the stub sees a `{workdir}` that is not the target root; a stray write is reported as a `paths` finding for that step and never appears in the main tree; a protected edit halts with `checks modified` and leaves the main tree byte-identical to `base`; an agent that commits inside its copy is still caught; no `ralph-*` worktree remains registered or on disk after pass, halt, agent timeout, and a raised exception. Every test audits `git log --format=%s <base>..ralph/<run_id>`.
