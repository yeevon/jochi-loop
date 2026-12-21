# STORY-018 · Prove Feature 02 on a real cross-agent resume run

**Implemented** · Depends on: [STORY-017](STORY-017.md) · [Feature 02](../FEATURE.md)

Prove agent-agnostic execution and cross-agent resume end to end against two real coding agents (Design Rule 1 and Design Rule 8) before starting Feature 03.

## Acceptance criteria

- Copy `examples/two-step/` into a disposable target git repository and commit the initial files.
- Run `tools/ralph --param item=lantern --agent <agent_a> --dry-run` and `--agent <agent_b> --dry-run` (using two real installed agents, such as `codex` and `claude` or `gemini`), confirming both validate and preview cleanly.
- Start a real run on Agent A with `--limit 1` (`tools/ralph --param item=lantern --agent <agent_a> --limit 1`) so step 1 (`spec`) passes and the run stops before step 2 (`summary`).
- Resume the same run on Agent B (`tools/ralph --resume --agent <agent_b> --limit 4`) so step 2 (`summary`) executes and completes without redoing step 1.
- Confirm:
  - `git log` shows step 1 committed by pass 1 and step 2 committed by pass 2 on the same `ralph/run-001` branch.
  - `.ralph/progress.md` records `<agent_a>` on pass 1 and `<agent_b>` on pass 2.
  - `.ralph/state.json` shows `stop_reason: "complete"`, `finished: true`, `passes: 2`, and `agent: "<agent_b>"`.
  - Both `check_spec.py` and `check_summary.py` exit `0`, and `jochi-loop` itself stays clean (no `.ralph/`).

## Review case

Inspect the disposable target repo's `git log`, `.ralph/state.json`, `.ralph/progress.md`, `.ralph/runs/run-001/pass-01.md`–`pass-02.md`, and generated `out/lantern/` outputs from the real cross-agent run.
