# STORY-040 · Extract `ralph/checks.py` for check execution, finding parsing, and owner validation

**Implemented** · Phase C · Depends on: [STORY-038](STORY-038.md) · [Feature 03.1](../FEATURE.md)

Move the external check contract out of `Runner` so it can be tested directly and reused by Feature 04 per worktree.

## Acceptance criteria

- Add `ralph/checks.py` (imports only stdlib and `ralph.workflow`) with:
  - `failure_id(findings)`
  - `parse_check_findings(step_id, returncode, stdout, stderr)`
  - `run_check(workdir, step, *, timeout)` returning `(exit_code, findings)`
  - `invalid_owners(step_id, ancestors, findings)` returning `(bad_owners, allowed_owners)` in today's display order (`[step_id, *ancestors]`)
- `ralph/runner.py` imports `failure_id` from `ralph.checks` so `ralph.runner.failure_id` keeps working for tests; `Runner` calls `run_check` and `invalid_owners` directly; remove `Runner.run_check` and `Runner._parse_check_findings` (re-verify no test calls them).
- Zero change to timeout findings, `check-output` messages and snippet lengths, `check`/`id` normalization, owner-validation messages, or `failure_id()` output.
- Add `tests/test_checks.py` with table-driven unit tests for `parse_check_findings` (every Phase B contract case), `failure_id` order-insensitivity and reason fallback, and `invalid_owners` (unknown, sibling, downstream); register it in `ralph/requirements.json`.

## Review case

Run the full suite normally and under `-O`, and `dev/coverage.py --compare dev/coverage-baseline.json`. Confirm `ralph/checks.py` is independent of `Runner` and that every Phase B check-contract test passes unchanged.
