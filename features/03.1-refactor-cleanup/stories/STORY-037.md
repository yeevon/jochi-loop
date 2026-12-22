# STORY-037 · Characterize resume guards and state-file validation

**Implemented** · Phase B · Depends on: [STORY-036](STORY-036.md) · [Feature 03.1](../FEATURE.md)

Pin every resume guard and state-file validation error before STORY-041 moves them into `ralph/state.py` and STORY-043 consolidates the duplicate guards.

## Acceptance criteria

- **Post-switch blocker guard:** resume from a scratch branch where `blocked.json` was deleted while the run branch still has it; assert the run refuses with `remove blocked.json` after switching, and no agent is invoked. (This guard never executes today.)
- **Pre-switch guards** (no branch switch, no agent call): `--resume` with no state (`No unfinished run to resume`); unreadable `state.json` (`Unreadable state file`); non-object root; already-complete run; pass limit already reached (current branch unchanged afterward).
- **Missing run branch:** resume when the `ralph/<run_id>` branch was deleted raises a `git failed` `Stop`.
- **State validation table** (one `subTest` per mutation, asserting the exact message) covering every `Stop` in `Runner._validate_steps_state()` and `Runner._validate_finding_list()` not already covered: `passes` negative/bool/non-int; blank `run_id`/`branch`; non-object step entry; `findings`/`retrigger_findings` not a list, item not an object, missing or wrong `owner`, missing `reason`, blank `check`; `attempt_history` not a list, item not an object, bad `pass`/`agent`/`exit_code`/`outcome`; missing or blank `last_failure`; `retrigger_failures` not an object or with a blank fid; all steps passed on an unfinished run; missing `workflow`/`params`.
- **Resume agent fallback:** a saved agent missing from the current `agents.json` falls back to `default_agent`; `agent=''` raises `Agent name must be a non-empty string`.
- If any case reveals a defect, record `BUG-NNN` and fix it on `main` with a regression test.

## Review case

Run `python3 -B dev/coverage.py` and confirm the post-switch blocker guard and every validation `raise Stop` in `_validate_steps_state` / `_validate_finding_list` / `_validate_resumable` / `load_state` execute. Confirm the corrupted-state fixtures are committed only inside temporary repos.
