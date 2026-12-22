# STORY-062 · The pass limit is per step; the loop is the highest step count

**Implemented** (6eb6851) · Origin: [F-10](../F-10.md) · Decision: [D-08](../../../LESSONS.md#d-08--the-pass-limit-is-per-step-the-loop-is-the-highest-step-count)

Review steps no longer use up the limit twice as fast. jochi still does not know which steps are reviews.

## Acceptance criteria

- **Limit:** `--limit N` caps each step's passes (retriggers and resumes included). After a pass is recorded, the run stops as `limit` when a ready step has already had N passes; it prints `Step <id> reached the limit of N passes` for each such step.
- **Loop:** the most passes any one step has had. The `Stopped:` line reads `Stopped: <reason> · <run_id> · step <id> · loop <n> · <total> passes`.
- **Progress:** each `progress.md` line adds the step's attempt number after the pass number.
- **Resume:** `--resume --limit N` is refused, without switching branches, when a ready step already has N passes: `Run <id> already reached pass limit: step <id> has <n> passes (limit N)`.
- **Concurrency:** a batch is bounded by `--max-workers` only.
- **Defaults unchanged:** `--limit 20`, `--max-workers 1`. `--dry-run` shows `Pass limit: N per step`.
- **Docs:** README (Pass limit section, stop reasons, CLI table, layout), setup-guide hand-off suggestion, `LESSONS.md` (D-08, fix approach).

## Tests

- `tests/test_runner.py` `PassLimitPerStepTests`: a stage-and-review loop with `--limit 3` runs 3 rounds (6 passes) and stops naming the stage, with loop 3 in the report and attempt numbers in progress; resume with `--limit 4` completes; loop and step counts. Fails under the old total-pass rule.
- `tests/test_runner.py`: the CLI stops at `--limit 1` after a failed first pass, with the new report lines; the dry run shows the per-step limit.
- `tests/test_guards.py`: a resume refused at the limit names the step.
- `tests/test_concurrent.py`: with `--limit 1` and two workers, every step gets its one pass and siblings share a batch.
- Tests that only needed a run paused after N passes use the harness's `pause_after`, which stops the run the way a reached limit does.

## Not in scope

F-09 (cycling failure ids are not detected as repeated). A loop that never settles now costs more before the limit stops it, so F-09 is the natural next item.
