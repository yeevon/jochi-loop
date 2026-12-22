# STORY-061 · Checks have their own timeout, also through `--run-check`

**Implemented** (2aef6da) · Origin: [F-17](../F-17.md) (gap found retesting 9e9b099) · Decision: [D-07](../../../LESSONS.md#d-07--checks-have-their-own-timeout)

A check that hangs while the agent runs it no longer holds the pass until the agent session times out.

## Acceptance criteria

- **Flag:** `--check-timeout SECONDS` (default 600) bounds every check run. The runner's own check run uses it, and `--timeout` (default 3600) now bounds only agent sessions.
- **Agent session:** gets `JOCHI_CHECK_TIMEOUT` with the run's value and `JOCHI_GROUPS`, a folder for recording check process groups.
- **`--run-check`:** uses `--check-timeout` when given, else `JOCHI_CHECK_TIMEOUT`, else the default; an invalid `JOCHI_CHECK_TIMEOUT` stops with `jochi-loop stopped: JOCHI_CHECK_TIMEOUT must be a whole number of seconds, got '<value>'`. It runs the check in its own process group, with output passed straight through.
- **Timeout:** the check's whole group is killed, its writes are restored, the `timeout` finding the runner records (`owner` from `JOCHI_STEP` when set, `check: timeout`, the same reason text) is printed on stdout with a short note on stderr, and the exit code is 1.
- **No orphan checks:** `--run-check` records the check's group in `JOCHI_GROUPS` while it runs; the runner kills every recorded group when the agent session ends, times out, or is stopped.
- **Docs:** README CLI table and findings section, `tools/jochi-loop` usage, `LESSONS.md` (D-07, fix approach).

## Tests

`tests/test_stop.py` `CheckTimeoutTests`:
- a hung check through the CLI, with the flag and with the environment variable: exits 1 within seconds, prints the finding, restores its write, and a background job it started never writes;
- the in-process path: the finding without an owner, invalid `JOCHI_CHECK_TIMEOUT` values, the default;
- an agent session running a hung `--run-check` gets the run's check timeout, and the pass completes;
- a `--run-check` still running when the session ends is killed through the record (fails without the runner's kill).

`tests/test_guards.py`: the runner's check run times out on `--check-timeout`, not `--timeout`.

Mutation checks: without the runner's kill of recorded groups the leftover check writes its file; without the timeout in `--run-check` the hung check runs on.
