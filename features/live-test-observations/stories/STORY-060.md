# STORY-060 · jochi owns stopping: Ctrl-C, a closed terminal, or `--stop`

**Implemented** (9e9b099) · Origin: [F-16](../F-16.md), [F-17](../F-17.md) · Decision: [D-06](../../../LESSONS.md#d-06--jochi-owns-stopping-ctrl-c-a-closed-terminal-or---stop)

Stopping a run, or a pass that times out, leaves nothing running and nothing half-written. jochi does not try to survive arbitrary kill commands; it gives the user three supported ways to stop, and kills its own child processes completely.

## Acceptance criteria

- **Process groups:** every agent session and every check runs in its own process group. The whole group is killed when the command exits, times out, or the run is asked to stop. A background job an agent leaves behind, or a `--run-check` still running at a timeout, never writes afterwards.
- **`--stop`:** `tools/jochi-loop --stop` writes a stop request inside the git directory (never in the tree) and returns. The runner polls for it about five times a second during agent sessions and check runs, and before each pass. A request left from an earlier run is cleared when a run starts.
- **Ctrl-C and a closed terminal:** SIGINT and SIGHUP become the same stop request while a run is in progress. git commands run in their own session, so these signals cannot kill git in the middle of a commit. The final `Stopped:` line is skipped without error when the terminal is gone.
- **Cancel the running pass:** the agent or check is killed, an agent commit is undone, and the tree goes back to the last recorded pass. The pass is not counted, not committed and not logged, so the run branch keeps one commit per counted pass. The saved state is untouched, so `--resume` reruns the step with the findings it had. The run reports `stopped` and exits 1.
- **New run:** a run stopped before its first pass switches back to where it started (branch or detached commit) and deletes its empty run branch.
- **Concurrent mode:** a stop kills every member, removes every working copy, and applies no result from the batch.
- **Timeouts:** keep today's behavior (partial work in `writes` is kept and the check runs), but kill the whole group. A check the agent ran through `--run-check` dies with the session (F-17); there is no separate timeout for it.
- **Docs:** README (Stopping a run, `stopped` stop reason, `--stop` flag), `skills/jochi-setup/SKILL.md` hand-off, `tools/jochi-loop` usage, `LESSONS.md` (D-06, L-07, fix approach). Other ways of killing a run are documented as unsupported.

## Tests

`tests/test_stop.py`:
- `--stop` during an agent session: tree reverted (including a stray file), pass not counted or logged, saved state unchanged, `--resume` reruns the step and completes; runner commits audited.
- First pass stopped: no run branch left, back on the starting branch, or on the starting commit when detached.
- The runner's own check run is cancelled; an agent commit is undone; a stop between passes cancels nothing; a stale request does not stop the next run.
- Ctrl-C and hangup in-process and against the real CLI (exit 1, `Stopped: stopped`, clean tree); signal handlers restored; a closed terminal does not break the final report; a run outside the main thread still honours `--stop`.
- Process groups: a timed-out session's background job, a finished session's background job, and a hung `--run-check` never write afterwards; `run_group` output, timeout, cancel, and a process that left the group cannot hold the runner.
- Concurrent batch stopped: every member cancelled, no working copies or worktrees left, resume completes.

Mutation checks: killing only the session leader fails the three process-group tests; skipping the tree revert fails the five stop tests.

## Not in scope

`kill`, SIGTERM, a task manager, or SIGKILL sent to the runner or to `--run-check`: unsupported, documented.
