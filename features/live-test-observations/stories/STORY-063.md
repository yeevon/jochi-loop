# STORY-063 · A run ends on its branch and says how to get back

**Implemented** (2a35f07) · Origin: [F-18](../F-18.md) · Decision: [D-09](../../../LESSONS.md#d-09--a-run-ends-on-its-branch-and-says-how-to-get-back)

Work committed after a run no longer lands on the run branch by accident, and a new run never builds on an earlier run's branch.

## Acceptance criteria

- **Record:** a new run saves `start_ref` in `state.json`: `[<branch>]`, or `['--detach', <commit>]` when started detached. A resume keeps it. A run saved before this story learns it on resume from a branch outside `jochi/`; resumed on its run branch it stays unknown.
- **Report:** when a run ends on its branch, the line after `Stopped:` reads `On branch jochi/<run_id>. To return: git switch <start>`. A new run stopped before its first pass is already back on its start branch and prints no such line.
- **Refuse:** a new run started on a `jochi/` branch stops with `On run branch jochi/<run_id>. Switch back to the branch you started from (git switch <start>) before starting a new run.`, without creating a branch or starting an agent. The hint is left out when the saved state does not know the start. The unfinished-run message still comes first. `--resume` runs where the run's state is: its run branch or a branch made from it.
- **Resume elsewhere (gap found in live tests):** when the current branch has no run state, `--resume` names the `jochi/` branches whose state is not complete, including ones whose state cannot be read: `No unfinished run to resume on this branch. Run state is kept on the run branch: <branches>. Switch to it (git switch <last>) and resume there.` With none, the message stays `No unfinished run to resume`.
- **Validation:** a malformed `start_ref` in a saved state is refused on resume.
- **Docs:** README (stop reasons), setup-guide hand-off, `LESSONS.md` (D-09, fix approach).

## Tests

- `tests/test_runner.py` `ReturnToStartBranchTests`: the return line names the start branch; a new run on the run branch is refused without a new branch or agent call, and works after switching back; a detached start is returned to by commit; a resume from another branch keeps the original start; runs saved without `start_ref` resume either way; `--resume` from the start branch names the run branch, skips completed runs, lists a run branch with a broken state, and keeps the plain message when there is none. Removing the refusal or the return line fails these tests.
- `tests/test_stop.py`: no return line after a new run stopped before its first pass.
- `tests/test_guards.py`: malformed `start_ref` values are refused.
