# STORY-026 · Prove Feature 03 on a real diamond workflow run with selective retriggering

**Implemented** · Depends on: [STORY-025](STORY-025.md) · [Feature 03](../FEATURE.md)

Prove DAG scheduling and selective cross-step retriggering end to end on a real agent run using the 1 -> 2 -> 1 diamond workflow before starting Feature 04 (Design Rule 1).

## Acceptance criteria

- Copy `examples/diamond/` into a disposable target git repository and commit the initial files.
- Run `tools/ralph --param topic=lantern --dry-run` and confirm topological order (`roster`, `step_a`, `step_b`, `reviewer`) and `after:` dependencies render cleanly.
- Run `tools/ralph --param topic=lantern --limit 10` on a real configured agent:
  - `roster`, `step_a`, and `step_b` pass initially (passes 1–3).
  - On pass 4, `reviewer` detects that `out/lantern/part_a.json` lacks the matching `peer_tag` from `out/lantern/part_b.json`, records the `step_a`-owned finding in `review.json` without suppressing it or writing `blocked.json`, and `check_review.py` exits non-zero with that finding.
  - On pass 5, only `step_a` is retriggered with its `peer_tag` finding, updates `part_a.json`, and passes `check_part.py`.
  - On pass 6, `reviewer` re-verifies, clears the finding, and passes `check_review.py`.
- Confirm in the disposable target repository:
  - `.ralph/progress.md` and `git log` show `roster`, `step_a`, `step_b`, `reviewer` (retriggering `step_a`), `step_a` (retry), and `reviewer` (pass) on the same `ralph/run-001` branch.
  - Manual git-log audit on the run branch (`git log --format=%s <base>..HEAD`) confirms **every** commit since the branch base starts with `ralph run-001 ` (exact 1:1 match with recorded passes) and zero non-runner / agent-authored commits exist (which would indicate a silent path-enforcement bypass).
  - `step_b` was executed exactly once and never retriggered (`len(state['steps']['step_b']['attempt_history']) == 1`).
  - `.ralph/state.json` shows `stop_reason: "complete"`, `finished: true`, `step_id: null`, and all four steps with `status: "passed"`.
  - Every check script in `examples/diamond/checks/` exits `0`, and `jochi-loop` itself stays clean (no `.ralph/`).
- Update [Feature 03](../FEATURE.md) and [features/README.md](../../README.md) to mark Feature 03 `Implemented`.

## Review case

Inspect the disposable target repo's `git log` (confirming zero commits on `ralph/run-001` outside `ralph run-001 ...`), `.ralph/state.json`, `.ralph/progress.md`, `.ralph/runs/run-001/pass-*.md`, and generated `out/lantern/` outputs from the real diamond retrigger run.
