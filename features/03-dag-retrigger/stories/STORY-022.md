# STORY-022 · Enforce per-step repeated-failure rules, scoped prompts, and DAG-aware resume

**Implemented** · Depends on: [STORY-021](STORY-021.md) · [Feature 03](../FEATURE.md)

Enforce repeated-failure detection per step—including cross-step retrigger ping-pong loops—preserve retrigger context across intermediate self-check failures, align `PROMPT.md` and `SKILL.md` with cross-step upstream findings, and preserve all DAG progress across `--resume` and `--agent` switches.

## Acceptance criteria

- **Per-step self-check repeated failure:**
  - When active step `Y` fails with self-owned findings, compute `fid = failure_id(self_findings)` (excluding any carried-over `retrigger_findings` so self-check hashing stays exact).
  - If `fid == Y.last_failure`, mark repeated failure `repeated <fid>`; otherwise update `Y.last_failure = fid`.
  - Keep any active `Y.retrigger_findings` intact across intermediate self-check or `paths` failures until `Y` passes its own check so `Y` never loses the upstream review defect it was retriggered to fix.
- **Cross-step retrigger repeated failure (ping-pong guard):**
  - When active step `Y` routes valid findings to upstream step `X`, compute `fid = failure_id(findings_for_X)`.
  - Compare `fid` against `X.retrigger_failures.get(Y)`: if identical (even if `X` passed its own check between retriggers), mark repeated failure `repeated <fid>`; otherwise store `X.retrigger_failures[Y] = fid`.
  - When a downstream pass emits a *different* finding for `X` (under `failure_id()`, which hashes `(owner, check)` when `check` is present else `(owner, reason)`), update `X.retrigger_failures[Y]` and continue without stopping prematurely. (Note: checks/reviewers needing per-item distinction across retries should include item-level specificity in `check`/`id` or omit `check` so `reason` is hashed.)
  - If findings are routed to multiple owners in one pass, evaluate each owner in deterministic topological order and stop on the first owner that repeats identically.
- **Transition-before-stop order and pass-level logging:**
  - Always apply finding routing and per-step status transitions (`step_a -> needs_retry`, `reviewer -> pending`) and update `state['step_id'] = next_ready_step()` *before* setting `stop_reason = 'repeated <fid>'` so `--resume` immediately runs the retriggered owner rather than repeating the downstream step.
  - Record pass-level `failure = failure_id(all_pass_findings)` in `.ralph/progress.md`, git commit subject, and `attempt_history[i]['outcome']` (or `pass` / `blocked` / `checks-modified` / `check-contract`), while `stop_reason` names the specific repeating owner hash (`repeated <fid>`).
- **Global pass limit and guards:**
  - Global `--limit` bounds total passes across the entire DAG run.
  - Protected-file halt (`checks modified`) and `blocked.json` preserve per-step statuses without corrupting already-`passed` steps.
- **Scoped step prompts and upstream-finding guidance:**
  - `Runner.prompt()` renders only the active step's own active findings (`retrigger_findings` + `findings`) under `## Previous findings` so a retriggered step never sees another step's findings.
  - Update `ralph/PROMPT.md` and `skills/ralph-loop/SKILL.md` to instruct agents clearly: fix findings owned by `{step_id}`; if `{check}` exits non-zero solely with findings owned by an upstream step, leave them reported and stop so the runner retriggers that upstream step — never suppress upstream findings or write `blocked.json` for them (while keeping `skills/ralph-loop/SKILL.md` free of Goblin Return or vendor-specific references).
- **DAG-aware cross-agent `--resume`:**
  - Resuming a run stopped on `repeated ...` clears `last_failure` and `retrigger_failures` across all steps while preserving each step's active `findings` and `retrigger_findings` and keeping all `passed` steps untouched.
  - Resuming after `limit`, `blocked` (once `blocked.json` is removed), `checks modified`, `check contract`, or an incomplete run (`finished=False` with a clean working tree) continues from `next_ready_step()` on the chosen `--agent`, never redoing `passed` steps.

## Review case

Stub-agent tests verify: (1) self-check repeated failure stops on `step_a` while `roster` remains `passed`; (2) a `reviewer` -> `step_a` -> `reviewer` ping-pong with the same finding stops with `repeated <hash>` even though `step_a`'s own check passes; (3) `step_a` failing its own check once after being retriggered keeps its `retrigger_findings` in the next prompt; (4) distinct findings across retriggers continue to completion; (5) `PROMPT.md` and `SKILL.md` include the upstream-finding guidance and pass `tests/test_agents.py` neutrality checks; and (6) `--resume --agent B` mid-diamond, immediately after a retrigger, and after a `repeated` retrigger stop retries `step_a` directly without rerunning `passed` steps.
