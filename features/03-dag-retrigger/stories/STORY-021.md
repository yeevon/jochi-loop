# STORY-021 · Validate finding owners and route cross-step retriggering

**Implemented** · Depends on: [STORY-020](STORY-020.md) · [Feature 03](../FEATURE.md)

Allow a step's check command to return findings owned by an upstream dependency step, validate the owner contract explicitly, and retrigger only the owning upstream step(s) and their transitive downstream dependents without rerunning unaffected siblings.

## Acceptance criteria

- **Tainted-pass guard:** If `enforce_paths()` or `inspect_blocker()` recorded a `paths` or invalid-`blocked.json` finding for active step `Y`, skip upstream retriggering for that pass and record `Y`'s findings on `Y` only so a pass with path/blocker violations never spuriously retriggers upstream steps.
- **Finding `owner` contract validation (on clean passes):**
  - This intentionally tightens Features 01–02's check contract (which accepted any non-empty `owner` string): every finding from `run_check(Y)` is now valid iff `owner == Y` or `owner in workflow['ancestors'][Y]`.
  - If any finding names an unknown step ID, a sibling step, or a downstream step, do not retry or retrigger any step: halt the run immediately with `stop_reason = 'check contract'` (and commit/log outcome `check-contract`), recording the offending owner(s) and allowed targets (`Y` and its ancestors) in `Y.findings` and the progress/output log so broken check scripts never burn retry passes.
- **Cross-step finding routing and selective invalidation:**
  - Partition valid check findings by `owner` so every step receives only findings where `finding['owner'] == step_id`.
  - For each upstream step `X != Y` receiving findings:
    - Set `X.status = 'needs_retry'`, `X.retrigger_findings = findings_for_X`, and `X.findings = []`.
  - For every transitive downstream dependent `D` of any retriggered upstream `X` (`D in workflow['descendants'][X]`, including intermediate steps and `Y` itself):
    - If `D == Y` and `Y` also received self-owned findings from `run_check(Y)`, set `Y.status = 'needs_retry'` and `Y.findings = findings_for_Y` (waiting until `X` passes again).
    - Otherwise, reset `D.status = 'pending'`, `D.findings = []`, `D.retrigger_findings = []`, and `D.last_failure = None` so `D` re-verifies cleanly once `X` passes again.
  - Leave all unaffected sibling steps (not in `{X} | descendants[X]` for any retriggered `X`) unchanged at `status == 'passed'` so they are never rerun.
  - Support multiple upstream owners in a single pass (e.g., `reviewer` emitting findings for both `step_a` and `step_b` retriggers both with their own findings, and `reviewer` waits until both pass again).
- **Ancestor retrigger-memory clearing:**
  - On any clean (non-halted, non-blocked, non-contract-error) check of `Y`, clear `A.retrigger_failures.pop(Y, None)` for every ancestor `A` of `Y` that received **zero** findings from `Y` in this pass (covering both full passes and partial multi-owner fixes).
  - When `Y` passes with zero findings, set `Y.status = 'passed'`, `Y.findings = []`, `Y.retrigger_findings = []`, and `Y.last_failure = None`.

## Review case

Stub-agent tests on a diamond (`roster` -> `step_a`, `step_b` -> `reviewer`) and transitive chain (`roster` -> `step_a` -> `reviewer`) verify: (1) a `reviewer` finding owned by `step_a` retriggers only `step_a` and `reviewer` while `step_b` stays `passed` with call count `1`; (2) multi-owner findings retrigger both owners with separate findings and clear `retrigger_failures` for an owner once approved; (3) a finding owned by `roster` invalidates all transitive dependents and clears their `last_failure`; (4) unknown, sibling, and downstream `owner` values halt immediately with `stop_reason = 'check contract'` without burning a retry pass or retriggering any step; (5) a tainted `paths`/`blocked` pass never retriggers upstream steps; and (6) clean mixed self + upstream findings preserve both cleanly.
