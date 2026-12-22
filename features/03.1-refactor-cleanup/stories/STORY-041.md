# STORY-041 · Extract state persistence and validation into `ralph/state.py`

**Implemented** · Phase C · Depends on: [STORY-040](STORY-040.md) · [Feature 03.1](../FEATURE.md)

Move the mechanical half of state handling (paths, persistence, scheduling, validation, resume preparation) out of `Runner`, leaving pass transitions for STORY-042.

## Acceptance criteria

- Add `ralph/state.py` (imports stdlib, `ralph.workflow`, `ralph.checks`) owning the `.ralph` path constants (`RALPH_DIR`, `STATE`, `PROGRESS`, `RUNS`) and:
  - `new_step_state()` and `new_run_state(run_id, workflow_ref, params, agent_name, branch, order)`
  - `load_state(root)` and `save_state(root, state)` (atomic temp file + `os.replace`, same JSON formatting)
  - `ready_steps(state, workflow)` and `next_ready_step(state, workflow)`
  - `validate_steps_state(previous, resolved)`, using `ready_steps()` instead of today's inline copy
  - `prepare_resume_state(previous, resolved, agent_name)` (repeated-stop memory reset, topological key order, `stop_reason`/`finished`/`agent` reset)
- `ralph/runner.py` re-imports the constants it still needs; `Runner.ready_steps()` and `Runner.next_ready_step()` stay as public methods (used by tests) and delegate to `ralph.state`; other moved methods are removed after a grep confirms no test uses them.
- `.ralph/state.json` schema, key order, formatting, and every validation message are byte-identical.
- Add `tests/test_state.py` with direct unit tests: save/load round trip and no leftover temp files, ready-step ordering on diamond and reverse-declared workflows, the full validation-error table from STORY-037, and resume preparation after `repeated` vs other stops; register it in `ralph/requirements.json`.

## Review case

Run the full suite normally and under `-O`, and `dev/coverage.py --compare dev/coverage-baseline.json`. Diff a `state.json` from `main` and from the branch for the same stub run and confirm they match apart from the commit SHAs in `progress.md`.
