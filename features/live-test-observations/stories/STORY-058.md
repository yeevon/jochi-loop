# STORY-058 · Checks may write; an agent's check run leaves no trace

**Implemented** (not committed) · Origin: [F-04](../F-04.md) · Decision: [D-04](../../../LESSONS.md#d-04--checks-may-write-only-the-runners-check-run-counts)

A check that writes receipts or baselines no longer fails the pass when the agent runs it. The runner's own check run is the authoritative one, and its writes are committed with the pass. Check authors need no convention or configuration.

## Acceptance criteria

- **Wrapper:** `tools/jochi-loop --run-check COMMAND` runs `COMMAND` through the shell at the repository root (from any subfolder), passes its stdout, stderr and exit code through, and then undoes every non-ignored change it made:
  - paths the agent had already changed go back exactly as the agent left them (content, mode, symbolic links, deletions);
  - paths that matched HEAD are restored from HEAD, and files and folders the command created are removed;
  - ignored files are left alone.
- **Outside a repository:** `--run-check` stops with `jochi-loop stopped: git failed: rev-parse --show-toplevel ...` and exit code 1.
- **Prompt:** the prompt shows the check as `<checkout>/tools/jochi-loop --run-check '<check>'` and tells the agent to run it exactly as shown. `skills/jochi-pass/SKILL.md` says the same.
- **Runner run unchanged:** writes from the runner's own check run are committed with the pass, as before. This is now documented in `README.md` and `skills/jochi-setup/SKILL.md`.

## Tests

- `tests/test_workspace.py` `RunWithoutTraceTests`: check writes to clean, agent-modified, agent-created, agent-deleted, check-created, check-deleted, mode-changed, symbolic-link and ignored paths; output and exit code; outside a repository.
- `tests/test_runner.py` `CheckSideEffectTests`:
  - an agent that runs the prompt's command, with a check that writes a receipt, passes in one pass; the receipt in the pass commit holds only the runner's run; runner commits audited (F-04 regression);
  - an agent that runs the bare check still gets a `paths` finding, which shows the regression is real;
  - the CLI form runs at the root from a subfolder and passes output and exit code through.

## Not in scope

The runner's own check run can still write to protected paths without being stopped ([WATCH-011](../../backlog/WATCH-011.md)).
