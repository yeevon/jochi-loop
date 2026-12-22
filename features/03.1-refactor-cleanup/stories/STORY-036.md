# STORY-036 · Characterize blocker validation and stop rules

**Implemented** · Phase B · Depends on: [STORY-033](STORY-033.md) · [Feature 03.1](../FEATURE.md)

Pin `Runner.inspect_blocker()` and the stop-rule branches of `Runner.one_pass()` that never execute today, before STORY-042 rewrites pass transitions into pure functions.

## Acceptance criteria

- **Blocker validation** (each reverted with a `blocked` finding and the run continuing): invalid JSON, non-object root, missing/blank `owner`, missing/blank `reason`, `evidence` containing a non-string or blank item.
- **Pre-existing blocker:** pin what happens when a valid `blocked.json` is already committed before a fresh run starts (today: one agent pass runs, then the run stops `blocked`). Decide in review whether this is pinned behavior or a `BUG-NNN`.
- **Repeated stops:**
  - two consecutive tainted passes with an identical self `failure_id` (for example the same stray path twice) stop with `repeated <fid>`;
  - a cross-step pass where the active step has its own findings plus upstream findings, and the self `failure_id` repeats, stops with the self fid when no upstream fid repeats.
- **Pass limit and completion:**
  - `Runner(limit=0)` raises `Stop('Pass limit must be at least 1')`;
  - calling `one_pass()` after the run completed returns without a pass, invoking no agent and creating no commit, leaving `stop_reason == 'complete'` (pin current behavior; it does not call `save()`).
- If any case reveals a defect, record `BUG-NNN` and fix it on `main` with a regression test.

## Review case

Run `python3 -B dev/coverage.py` and confirm the `inspect_blocker` reject branches, the tainted-pass `repeated` branch, the cross-step self-repeat branch, the `limit < 1` guard, and the `one_pass` early return all execute.
