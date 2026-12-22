# STORY-025 · Add standalone unit and stub-agent tests for DAG scheduling and retriggering

**Implemented** · Depends on: [STORY-022](STORY-022.md), [STORY-023](STORY-023.md), [STORY-024](STORY-024.md) · [Feature 03](../FEATURE.md)

Build complete automated coverage for Feature 03 across graph validation, topological scheduling, cross-step finding routing, selective retriggering, per-step repeated-failure stops, cross-agent DAG resume, prompt/skill guidance, and dry-run previews.

## Acceptance criteria

- Extend `tests/test_workflow.py` to test `STORY-019`:
  - Valid graphs (omitted `after`, linear, diamond, multi-root, out-of-order declarations).
  - Invalid `after` rejection before pass 0: non-list, empty string, duplicate entry, unknown step ID, self-dependency, 2-node cycle, 3-node cycle, and disconnected cycle alongside a valid root.
  - Literal `after` IDs (no parameter substitution), canonical topological tie-breaking by declaration order, and deterministic `order`, `steps_by_id`, `ancestors`, and `descendants`.
- Add `tests/test_dag.py` covering `STORY-020` through `STORY-024`:
  - Diamond scheduling in topological order (including reverse-declared `workflow.json`), `ready_steps()` / `next_ready_step()`, and per-step state/attempt history persistence.
  - Selective retriggering: `reviewer` emits finding owned by `step_a` -> only `step_a` and `reviewer` rerun; `step_b` stays `passed` with call count `1`; `step_a`'s retry prompt contains only its own findings.
  - Intermediate self-check failure preservation: `step_a` retriggered with `[R1]` fails its own check with `[C1]` -> next prompt shows both `[R1]` and `[C1]` while self `last_failure` hashes only `[C1]`.
  - Multi-owner retrigger (`step_a` and `step_b` both receive findings), partial approval clearing `retrigger_failures` for the approved owner, and transitive chain retrigger (`reviewer` blames `roster` -> all dependents reset to `pending` with `last_failure` cleared).
  - Owner contract errors: unknown owner (`ghost`), sibling owner (`step_a` blaming `step_b`), and downstream owner (`roster` blaming `reviewer`) halt immediately with `stop_reason = 'check contract'` (and commit/log outcome `check-contract`) without burning a retry pass or retriggering any other step.
  - Tainted-pass guard (`paths` or invalid `blocked.json` violation on `reviewer` never retriggers upstream) vs clean mixed self + upstream findings from a check command.
  - Per-step repeated-failure stops for both self-check repeats and `reviewer` <-> `step_a` cross-step ping-pong repeats (verifying transition-before-stop routes `step_a -> needs_retry` before stopping, pass-level logging, and that changed findings continue normally).
  - Global `--limit`, `checks modified`, and `blocked.json` preserving per-step DAG state.
  - Cross-agent `--resume` mid-diamond, immediately after a retrigger, and after a `repeated` retrigger stop (verifying `step_a` runs directly without redoing `passed` steps), plus rejection of missing/corrupted/graph-inconsistent `steps` state.
  - `--dry-run` topological preview with `after:` lines (fresh vs `--resume` `[status]` headers) and `examples/diamond` + `examples/two-step` dry-run and check-contract verification.
  - Validate on every test run (via a shared harness assertion helper) that `git log --format=%s <base>..HEAD` on the `ralph/<run_id>` branch contains only `ralph <run_id> ...` runner commits matching the recorded pass count (zero non-runner commits).
- Confirm `tests/test_agents.py` verifies `skills/ralph-loop/SKILL.md` neutrality remains intact after `STORY-022`'s upstream-finding guidance update, and `tests/test_workflow.py` verifies `ralph/PROMPT.md` includes the upstream-finding guidance.
- Register `tests.test_dag` in `ralph/requirements.json`.
- Both `python3 -B -m unittest discover -v` and `python3 -B ralph/check.py` pass with zero errors and leave no `.ralph/` directory inside `jochi-loop`.

## Review case

Run `python3 -B -m unittest discover -v` and `python3 -B ralph/check.py` and confirm every suite (`test_workflow`, `test_agents`, `test_runner`, `test_dag`) passes cleanly.
